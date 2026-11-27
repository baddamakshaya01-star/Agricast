"""HTTP REST API and static asset server for AgriCast AI."""

from __future__ import annotations

import io
import json
import mimetypes
import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import parse_qs, urlparse

import pandas as pd

from src.data_generator import PROJECT_ROOT, generate_dataset, load_market_data, load_profiles
from src.forecaster import forecast_crop_price
from src.live_fetcher import get_all_regional_weather, sync_realtime_data
from src.recommender import recommend_crops

STATIC_DIR = PROJECT_ROOT / "static"


class AppState:
    """Thread-safe container holding the active market/weather dataset and profiles."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.profiles = load_profiles()
        self.df = load_market_data()
        self.custom_rows_count = 0

    def get_df(self) -> pd.DataFrame:
        with self._lock:
            return self.df.copy()

    def import_csv(self, csv_text: str) -> Dict:
        incoming = pd.read_csv(io.StringIO(csv_text))
        incoming.columns = [c.strip().lower() for c in incoming.columns]
        required = {"date", "region", "crop", "modal_price"}
        missing = required - set(incoming.columns)
        if missing:
            raise ValueError(f"CSV is missing required columns: {', '.join(sorted(missing))}")

        incoming["date_dt"] = pd.to_datetime(incoming["date"], errors="coerce")
        if incoming["date_dt"].isna().any():
            raise ValueError("Some rows contain invalid dates. Expected YYYY-MM-DD format.")
        incoming["date"] = incoming["date_dt"].dt.strftime("%Y-%m-%d")
        incoming["year"] = incoming["date_dt"].dt.year
        incoming["month"] = incoming["date_dt"].dt.month
        incoming["modal_price"] = pd.to_numeric(incoming["modal_price"], errors="coerce")
        incoming = incoming.dropna(subset=["modal_price"])
        if incoming.empty:
            raise ValueError("No valid numeric modal_price rows found in uploaded CSV.")

        # Fill optional columns with sensible defaults if omitted
        defaults = {
            "market_hub": "Custom Mandi",
            "category": "Custom",
            "min_price": incoming["modal_price"] * 0.92,
            "max_price": incoming["modal_price"] * 1.08,
            "arrivals_tonnes": 1500.0,
            "demand_index": 68.0,
            "rainfall_mm": 80.0,
            "temp_c": 25.0,
            "humidity_pct": 60.0,
            "input_cost_index": 115.0,
        }
        for col, default_val in defaults.items():
            if col not in incoming.columns:
                incoming[col] = default_val
            else:
                incoming[col] = pd.to_numeric(incoming[col], errors="coerce").fillna(default_val) if col not in ("market_hub", "category") else incoming[col].fillna(default_val)

        ordered_cols = [
            "date",
            "year",
            "month",
            "region",
            "market_hub",
            "crop",
            "category",
            "modal_price",
            "min_price",
            "max_price",
            "arrivals_tonnes",
            "demand_index",
            "rainfall_mm",
            "temp_c",
            "humidity_pct",
            "input_cost_index",
        ]
        clean_new = incoming[ordered_cols].copy()

        with self._lock:
            combined = pd.concat([self.df, clean_new], ignore_index=True)
            combined = combined.drop_duplicates(subset=["date", "region", "crop"], keep="last")
            combined = combined.sort_values(["region", "crop", "date"]).reset_index(drop=True)
            self.df = combined
            self.custom_rows_count += len(clean_new)
            return {
                "imported_rows": len(clean_new),
                "total_rows": len(self.df),
                "custom_rows_active": self.custom_rows_count,
            }

    def reset_data(self) -> Dict:
        with self._lock:
            self.df = generate_dataset(save_files=False)
            self.custom_rows_count = 0
            return {"total_rows": len(self.df), "custom_rows_active": 0}

    def reload_data(self) -> Dict:
        with self._lock:
            self.df = load_market_data()
            return {"total_rows": len(self.df), "custom_rows_active": self.custom_rows_count}


STATE: Optional[AppState] = None


def get_state() -> AppState:
    global STATE
    if STATE is None:
        STATE = AppState()
    return STATE


class AgriCastHandler(BaseHTTPRequestHandler):
    """REST API + static frontend request handler."""

    server_version = "AgriCastAI/1.0"

    def log_message(self, format: str, *args) -> None:
        # Keep stdout clean during tests; override if verbose logging is desired
        if os.environ.get("AGRICAST_VERBOSE") == "1":
            super().log_message(format, *args)

    def _send_json(self, payload: Dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def _send_file(self, file_path: Path) -> None:
        if not file_path.exists() or not file_path.is_file():
            self._send_json({"error": "File not found"}, HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(str(file_path))
        mime_str = mime or "application/octet-stream"
        if mime_str.startswith("text/") or mime_str in ("application/javascript", "application/json"):
            content_type = f"{mime_str}; charset=utf-8"
        else:
            content_type = mime_str
        content = file_path.read_bytes()
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def _read_json_body(self) -> Dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        state = get_state()

        try:
            if path == "/" or path == "/index.html":
                self._send_file(STATIC_DIR / "index.html")
                return

            if path.startswith("/static/"):
                rel = path[len("/static/") :]
                target = (STATIC_DIR / rel).resolve()
                if not str(target).startswith(str(STATIC_DIR.resolve())):
                    self._send_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
                    return
                self._send_file(target)
                return

            if path == "/api/health":
                df = state.get_df()
                self._send_json(
                    {
                        "status": "ok",
                        "records": int(len(df)),
                        "crops": sorted(df["crop"].unique().tolist()),
                        "regions": sorted(df["region"].unique().tolist()),
                        "latest_date": str(df["date"].max()),
                        "custom_rows_active": state.custom_rows_count,
                    }
                )
                return

            if path == "/api/live-status":
                df = state.get_df()
                regional_w = get_all_regional_weather()
                self._send_json(
                    {
                        "status": "online",
                        "weather_provider": "Open-Meteo REST API (Live Observations)",
                        "mandi_provider": "Agmarknet (data.gov.in) & Live Mandi Model",
                        "latest_date": str(df["date"].max()),
                        "total_records": int(len(df)),
                        "live_synced": True,
                        "regional_weather": regional_w,
                    }
                )
                return

            if path == "/api/metadata":
                df = state.get_df()
                latest_dt = str(df["date"].max())
                latest_snap = df[df["date"] == latest_dt]
                all_soils = sorted({s for c in state.profiles["crops"] for s in c["suitable_soils"]})
                snapshot_rows = [
                    {
                        "region": r["region"],
                        "market_hub": r["market_hub"],
                        "crop": r["crop"],
                        "category": r["category"],
                        "modal_price": round(float(r["modal_price"]), 2),
                        "demand_index": round(float(r["demand_index"]), 1),
                        "rainfall_mm": round(float(r["rainfall_mm"]), 1),
                        "temp_c": round(float(r["temp_c"]), 1),
                        "arrivals_tonnes": round(float(r["arrivals_tonnes"]), 1),
                    }
                    for _, r in latest_snap.iterrows()
                ]
                self._send_json(
                    {
                        "latest_date": latest_dt,
                        "total_records": int(len(df)),
                        "custom_rows_active": state.custom_rows_count,
                        "regions": state.profiles["regions"],
                        "crops": state.profiles["crops"],
                        "soils": all_soils,
                        "water_levels": ["Low", "Medium", "High"],
                        "risk_levels": ["Conservative", "Balanced", "Growth"],
                        "latest_snapshot": snapshot_rows,
                    }
                )
                return

            if path == "/api/market-history":
                df = state.get_df()
                crop = qs.get("crop", ["Wheat"])[0]
                region = qs.get("region", ["North Plains"])[0]
                months = int(qs.get("months", ["36"])[0])

                sub = df[(df["crop"] == crop) & (df["region"] == region)].sort_values("date").tail(months)
                if sub.empty:
                    self._send_json({"error": f"No records for {crop} in {region}"}, HTTPStatus.NOT_FOUND)
                    return

                # Cross-region comparison at latest date for the selected crop
                latest_dt = str(df["date"].max())
                reg_comp = df[(df["crop"] == crop) & (df["date"] == latest_dt)].sort_values("modal_price", ascending=False)
                self._send_json(
                    {
                        "crop": crop,
                        "region": region,
                        "records": sub.to_dict(orient="records"),
                        "regional_comparison": [
                            {
                                "region": r["region"],
                                "market_hub": r["market_hub"],
                                "modal_price": round(float(r["modal_price"]), 2),
                                "demand_index": round(float(r["demand_index"]), 1),
                                "rainfall_mm": round(float(r["rainfall_mm"]), 1),
                                "temp_c": round(float(r["temp_c"]), 1),
                            }
                            for _, r in reg_comp.iterrows()
                        ],
                    }
                )
                return

            self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        state = get_state()

        try:
            body = self._read_json_body()

            if path == "/api/forecast":
                df = state.get_df()
                crop = str(body.get("crop", "Wheat"))
                region = str(body.get("region", "North Plains"))
                horizon = int(body.get("horizon", 6))
                sowing_month = int(body.get("sowing_month", 0))
                rain_shift = float(body.get("rain_shift_pct", 0.0))
                temp_shift = float(body.get("temp_shift_c", 0.0))
                demand_shift = float(body.get("demand_shift_pct", 0.0))

                crop_cfg = next((c for c in state.profiles["crops"] if c["name"] == crop), None)
                wsens = crop_cfg["weather_sensitivity"] if crop_cfg else 0.55
                msp = crop_cfg["msp_inr_qtl"] if crop_cfg else 0.0
                dur = int(crop_cfg["duration_months"]) if crop_cfg else 4

                latest_date = pd.to_datetime(df["date"].max())
                latest_month = int(latest_date.month)

                sow_offset = None
                harvest_offset = None
                harvest_month = None
                month_names = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

                if 1 <= sowing_month <= 12:
                    months_to_sow = (sowing_month - latest_month) % 12
                    sow_offset = months_to_sow if months_to_sow > 0 else 12
                    harvest_offset = sow_offset + dur
                    harvest_month = ((sowing_month - 1 + dur) % 12) + 1
                    # Ensure forecast horizon extends through the harvest month
                    horizon = max(horizon, min(16, harvest_offset + 1))

                horizon = max(1, min(16, horizon))

                result = forecast_crop_price(
                    df=df,
                    crop=crop,
                    region=region,
                    horizon=horizon,
                    rain_shift_pct=rain_shift,
                    temp_shift_c=temp_shift,
                    demand_shift_pct=demand_shift,
                    weather_sensitivity=wsens,
                    msp_inr_qtl=msp,
                )

                if 1 <= sowing_month <= 12 and sow_offset is not None and harvest_offset is not None:
                    fc_len = len(result["forecast"])
                    sow_idx = max(0, min(fc_len - 1, sow_offset - 1))
                    harv_idx = max(0, min(fc_len - 1, harvest_offset - 1))
                    sow_pt = result["forecast"][sow_idx]
                    harv_pt = result["forecast"][harv_idx]
                    sow_dists = [min(abs(sowing_month - sm), 12 - abs(sowing_month - sm)) for sm in (crop_cfg["sowing_months"] if crop_cfg else [sowing_month])]
                    is_in_season = min(sow_dists) <= 1 if sow_dists else True

                    result["sowing_info"] = {
                        "sowing_month": sowing_month,
                        "sowing_month_name": month_names[sowing_month],
                        "duration_months": dur,
                        "harvest_month": harvest_month,
                        "harvest_month_name": month_names[harvest_month],
                        "sow_date": sow_pt["date"],
                        "harvest_date": harv_pt["date"],
                        "sow_forecast_price": sow_pt["ensemble"],
                        "harvest_forecast_price": harv_pt["ensemble"],
                        "sow_index": sow_idx,
                        "harvest_index": harv_idx,
                        "is_in_season": is_in_season,
                    }

                # Provide baseline curve too when user is simulating a weather/demand shock
                if rain_shift != 0.0 or temp_shift != 0.0 or demand_shift != 0.0:
                    baseline = forecast_crop_price(
                        df=df,
                        crop=crop,
                        region=region,
                        horizon=horizon,
                        weather_sensitivity=wsens,
                        msp_inr_qtl=msp,
                        fast_mode=True,
                    )
                    result["baseline_forecast"] = [
                        {"date": pt["date"], "ensemble": pt["ensemble"]} for pt in baseline["forecast"]
                    ]
                else:
                    result["baseline_forecast"] = []

                result["crop_profile"] = crop_cfg
                self._send_json(result)
                return

            if path == "/api/recommend":
                df = state.get_df()
                region = str(body.get("region", "North Plains"))
                sowing_month = int(body.get("sowing_month", 11))
                soil_type = str(body.get("soil_type", "Alluvial"))
                water_availability = str(body.get("water_availability", "Medium"))
                land_acres = max(0.5, float(body.get("land_acres", 5.0)))
                risk_tolerance = str(body.get("risk_tolerance", "Balanced"))
                rain_shift = float(body.get("rain_shift_pct", 0.0))
                temp_shift = float(body.get("temp_shift_c", 0.0))
                demand_shift = float(body.get("demand_shift_pct", 0.0))
                cost_inflation = float(body.get("cost_inflation_pct", 0.0))

                res = recommend_crops(
                    df=df,
                    region=region,
                    sowing_month=sowing_month,
                    soil_type=soil_type,
                    water_availability=water_availability,
                    land_acres=land_acres,
                    risk_tolerance=risk_tolerance,
                    rain_shift_pct=rain_shift,
                    temp_shift_c=temp_shift,
                    demand_shift_pct=demand_shift,
                    cost_inflation_pct=cost_inflation,
                )
                self._send_json(res)
                return

            if path == "/api/upload-data":
                csv_text = str(body.get("csv_text", ""))
                if not csv_text.strip():
                    self._send_json({"error": "csv_text is empty"}, HTTPStatus.BAD_REQUEST)
                    return
                stats = state.import_csv(csv_text)
                self._send_json({"status": "imported", **stats})
                return

            if path == "/api/sync-live-data":
                api_key = str(body.get("api_key", "")).strip() or None
                sync_res = sync_realtime_data(api_key=api_key)
                state.reload_data()
                self._send_json(sync_res)
                return

            if path == "/api/reset-data":
                stats = state.reset_data()
                self._send_json({"status": "reset", **stats})
                return

            self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)


def run_server(host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    """Create and start the AgriCast AI HTTP server."""
    get_state()
    server = ThreadingHTTPServer((host, port), AgriCastHandler)
    return server
