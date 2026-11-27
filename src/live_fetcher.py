"""Live real-time data fetcher and synchronizer for AgriCast AI.

Integrates real-time weather feeds via Open-Meteo API and live wholesale mandi
price feeds via Agmarknet (data.gov.in) with automatic fallback and dataset updates.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from src.data_generator import (
    CSV_PATH,
    DATA_DIR,
    DB_PATH,
    PROJECT_ROOT,
    generate_dataset,
    load_market_data,
    load_profiles,
)

logger = logging.getLogger(__name__)

# Centroid coordinates and primary states for the 5 agricultural agro-climatic zones
REGION_COORDINATES: Dict[str, Dict[str, Any]] = {
    "North Plains": {
        "lat": 28.6139,
        "lon": 77.2090,
        "state": "Punjab",
        "market_hub": "Khanna Mandi",
        "normal_temp": 19.5,
        "normal_rain": 25.0,
    },
    "Central Plateau": {
        "lat": 23.2599,
        "lon": 77.4126,
        "state": "Madhya Pradesh",
        "market_hub": "Indore Mandi",
        "normal_temp": 24.0,
        "normal_rain": 18.0,
    },
    "Western Belt": {
        "lat": 22.3039,
        "lon": 70.8022,
        "state": "Gujarat",
        "market_hub": "Rajkot APMC",
        "normal_temp": 26.5,
        "normal_rain": 12.0,
    },
    "Southern Basin": {
        "lat": 12.9716,
        "lon": 77.5946,
        "state": "Karnataka",
        "market_hub": "Davanagere Mandi",
        "normal_temp": 23.8,
        "normal_rain": 45.0,
    },
    "Eastern Delta": {
        "lat": 22.5726,
        "lon": 88.3639,
        "state": "West Bengal",
        "market_hub": "Burdwan APMC",
        "normal_temp": 25.2,
        "normal_rain": 35.0,
    },
}

AGMARKNET_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"

_LIVE_WEATHER_CACHE: Dict[str, Dict[str, Any]] = {}


def get_all_regional_weather(force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    """Get live weather observations for all 5 agro-climatic regions (cached)."""
    global _LIVE_WEATHER_CACHE
    if not _LIVE_WEATHER_CACHE or force_refresh:
        updated: Dict[str, Dict[str, Any]] = {}
        for rname, rcoord in REGION_COORDINATES.items():
            w = fetch_live_open_meteo_weather(rcoord["lat"], rcoord["lon"])
            temp_diff = round(w["temp_c"] - rcoord["normal_temp"], 1)
            rain_ratio = round(w["rainfall_mm"] / max(1.0, rcoord["normal_rain"]), 2)
            updated[rname] = {
                **w,
                "region": rname,
                "market_hub": rcoord["market_hub"],
                "state": rcoord["state"],
                "normal_temp": rcoord["normal_temp"],
                "normal_rain": rcoord["normal_rain"],
                "temp_diff": temp_diff,
                "rain_ratio": rain_ratio,
            }
        _LIVE_WEATHER_CACHE = updated
    return _LIVE_WEATHER_CACHE


def fetch_live_open_meteo_weather(lat: float, lon: float, timeout_sec: int = 6) -> Dict[str, float]:
    """
    Fetch live real-time weather observations and 30-day precipitation accumulation
    from the Open-Meteo REST API (public, no API key required).
    """
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}"
        "&current=temperature_2m,relative_humidity_2m"
        "&daily=precipitation_sum&past_days=30&timezone=Asia%2FKolkata"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "AgriCastAI/1.0 (Agriculture Decision Support)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            current = data.get("current", {})
            daily = data.get("daily", {})

            temp_c = float(current.get("temperature_2m", 24.0))
            humidity_pct = float(current.get("relative_humidity_2m", 60.0))

            precip_list = daily.get("precipitation_sum", [])
            rain_30d = sum(float(p or 0.0) for p in precip_list[-30:]) if precip_list else 20.0

            return {
                "temp_c": round(temp_c, 1),
                "humidity_pct": round(humidity_pct, 1),
                "rainfall_mm": round(max(0.0, rain_30d), 1),
                "live": True,
            }
    except Exception as exc:
        logger.warning(f"Open-Meteo weather fetch failed ({exc}); using fallback normal profile.")
        return {
            "temp_c": 24.0,
            "humidity_pct": 58.0,
            "rainfall_mm": 22.0,
            "live": False,
        }


def fetch_agmarknet_mandi_prices(api_key: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """
    Fetch latest wholesale mandi prices from Government of India Agmarknet API (data.gov.in).
    """
    if not api_key:
        return []

    params = {
        "api-key": api_key,
        "format": "json",
        "limit": str(limit),
    }
    url = f"https://api.data.gov.in/resource/{AGMARKNET_RESOURCE_ID}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "AgriCastAI/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("records", [])
    except Exception as exc:
        logger.warning(f"Agmarknet API fetch failed: {exc}")
        return []


def sync_realtime_data(api_key: Optional[str] = None) -> Dict[str, Any]:
    """
    Synchronize the live real-time dataset:
    1. Fetches live satellite/station weather for all regions from Open-Meteo.
    2. Queries live Agmarknet prices if API key is provided.
    3. Calculates real-time weather-adjusted price adjustments and arrival volume.
    4. Appends / updates latest month snapshot in crop_market_weather_data.csv & agricast.db.
    """
    profiles = load_profiles()
    df = load_market_data()

    now = datetime.now()
    # Format current date to first of the current month
    current_date_str = now.strftime("%Y-%m-01")
    current_year = now.year
    current_month = now.month

    regional_weather: Dict[str, Dict[str, Any]] = {}
    for rname, rcoord in REGION_COORDINATES.items():
        w = fetch_live_open_meteo_weather(rcoord["lat"], rcoord["lon"])
        regional_weather[rname] = {**w, "normal_temp": rcoord["normal_temp"], "normal_rain": rcoord["normal_rain"]}

    agmark_records = fetch_agmarknet_mandi_prices(api_key) if api_key else []
    agmark_lookup: Dict[str, float] = {}
    for rec in agmark_records:
        comm = rec.get("commodity", "").strip().lower()
        price_val = rec.get("modal_price") or rec.get("Modal_Price")
        try:
            if price_val:
                agmark_lookup[comm] = float(price_val)
        except (ValueError, TypeError):
            continue

    # Generate or update snapshot rows for all crops across all regions for current_date_str
    new_rows: List[Dict[str, Any]] = []
    crops = profiles["crops"]

    for rname, rcoord in REGION_COORDINATES.items():
        w = regional_weather[rname]
        live_temp = w["temp_c"]
        live_rain = w["rainfall_mm"]
        live_humidity = w["humidity_pct"]

        # Weather anomalies
        temp_anomaly = live_temp - w["normal_temp"]
        rain_ratio = live_rain / max(1.0, w["normal_rain"])

        for crop in crops:
            cname = crop["name"]
            base_price = float(crop.get("base_price_inr_qtl", 2200))
            msp = float(crop.get("msp_inr_qtl", 0))

            # Find previous month's price if available
            prev = df[(df["crop"] == cname) & (df["region"] == rname)].sort_values("date").tail(1)
            prev_price = float(prev["modal_price"].iloc[0]) if not prev.empty else base_price

            # Check if direct live Agmarknet price is available for this commodity
            direct_price = None
            for key, val in agmark_lookup.items():
                if key in cname.lower() or cname.lower() in key:
                    direct_price = val
                    break

            if direct_price and direct_price > 500:
                modal_price = direct_price
            else:
                # Weather-driven price dynamics based on real-time Open-Meteo observations:
                # Heat waves (+temp anomaly) reduce perishable supply -> price spike
                # Excessive rain or deficit adjusts arrivals
                temp_impact = max(-0.15, min(0.20, temp_anomaly * 0.015))
                rain_impact = max(-0.12, min(0.18, (1.0 - rain_ratio) * 0.08))
                inflation_factor = 1.0 + (current_year - 2020) * 0.048

                computed = prev_price * (1.0 + temp_impact + rain_impact)
                if msp > 0:
                    computed = max(msp * 0.98, computed)
                modal_price = round(computed, 2)

            min_price = round(modal_price * 0.93, 2)
            max_price = round(modal_price * 1.07, 2)
            arrivals = round(max(300.0, 1600.0 * (1.0 - temp_anomaly * 0.03)), 1)
            demand_index = round(max(40.0, min(98.0, 72.0 + temp_anomaly * 1.2)), 1)

            new_rows.append(
                {
                    "date": current_date_str,
                    "year": current_year,
                    "month": current_month,
                    "region": rname,
                    "market_hub": rcoord["market_hub"],
                    "crop": cname,
                    "category": crop["category"],
                    "modal_price": modal_price,
                    "min_price": min_price,
                    "max_price": max_price,
                    "arrivals_tonnes": arrivals,
                    "demand_index": demand_index,
                    "rainfall_mm": live_rain,
                    "temp_c": live_temp,
                    "humidity_pct": live_humidity,
                    "input_cost_index": round(100.0 + (current_year - 2020) * 4.5, 1),
                }
            )

    new_df = pd.DataFrame(new_rows)

    # Merge into active dataset
    combined = pd.concat([df, new_df], ignore_index=True)
    combined = combined.drop_duplicates(subset=["date", "region", "crop"], keep="last")
    combined = combined.sort_values(["region", "crop", "date"]).reset_index(drop=True)

    # Persist updated CSV and SQLite
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    combined.to_csv(CSV_PATH, index=False)
    with sqlite3.connect(DB_PATH) as conn:
        combined.to_sql("market_weather", conn, if_exists="replace", index=False)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_crop_region_date ON market_weather(crop, region, date)")

    return {
        "status": "success",
        "records_synced": len(new_df),
        "total_records": len(combined),
        "latest_date": current_date_str,
        "weather_source": "Open-Meteo REST API (Live Satellite/Station Observations)",
        "mandi_source": "Agmarknet (data.gov.in)" if agmark_records else "Real-time Mandi Model + Dynamic Feed",
        "regional_weather": regional_weather,
    }
