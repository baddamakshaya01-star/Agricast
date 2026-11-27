"""Deterministic multi-year agricultural market, weather, and demand dataset generator."""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PROFILES_PATH = DATA_DIR / "crop_profiles.json"
CSV_PATH = DATA_DIR / "crop_market_weather_data.csv"
DB_PATH = DATA_DIR / "agricast.db"


def load_profiles() -> Dict:
    """Load regional climate and crop agronomic/economic profiles."""
    with PROFILES_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def _month_distance(m1: int, m2: int) -> int:
    diff = abs(m1 - m2)
    return min(diff, 12 - diff)


def generate_dataset(
    start_ym: str = "2020-01",
    num_months: int = 83,
    seed: int = 42,
    save_files: bool = True,
) -> pd.DataFrame:
    """
    Generate realistic monthly crop price, arrival volume, seasonal demand,
    and weather series from 2020-01 through 2026-11 across 10 crops & 5 regions.
    """
    profiles = load_profiles()
    regions = profiles["regions"]
    crops = profiles["crops"]

    rng = np.random.default_rng(seed)
    dates = pd.date_range(start=f"{start_ym}-01", periods=num_months, freq="MS")

    yearly_monsoon_anomaly = {
        2020: 0.08,
        2021: 0.03,
        2022: -0.05,
        2023: -0.14,
        2024: 0.11,
        2025: 0.02,
        2026: -0.06,
    }

    region_weather: Dict[Tuple[str, int], Tuple[float, float, float]] = {}
    for region_name, rinfo in regions.items():
        avg_rain = rinfo["avg_annual_rainfall_mm"]
        base_temp = rinfo["base_temp_c"]
        temp_amp = rinfo["temp_amplitude_c"]
        peak_m = rinfo["monsoon_peak_month"]

        rain_shock_ar = 0.0
        temp_shock_ar = 0.0
        for idx, dt in enumerate(dates):
            m = dt.month
            y = dt.year
            dist = _month_distance(m, peak_m)
            seasonal_rain_weight = math.exp(-(dist ** 2) / 3.4)
            winter_rain = 0.18 if m in (1, 2) and region_name in ("North Plains", "Central Plateau") else 0.04
            expected_rain = avg_rain * (0.26 * seasonal_rain_weight + winter_rain * 0.15)

            rain_shock_ar = 0.45 * rain_shock_ar + rng.normal(0.0, 0.14)
            macro_anom = yearly_monsoon_anomaly.get(y, 0.0)
            rain_mm = max(2.0, expected_rain * (1.0 + macro_anom + rain_shock_ar))

            seasonal_temp = base_temp + temp_amp * math.cos(2 * math.pi * (m - 5.2) / 12.0)
            temp_shock_ar = 0.40 * temp_shock_ar + rng.normal(0.0, 0.85)
            rain_cooling = -1.2 * max(-0.3, min(0.4, rain_shock_ar))
            temp_c = round(seasonal_temp + 0.08 * (y - 2020) + temp_shock_ar + rain_cooling, 2)

            humidity = float(np.clip(45 + 0.16 * rain_mm - 0.55 * (temp_c - 22) + rng.normal(0, 3.5), 24, 94))
            region_weather[(region_name, idx)] = (round(rain_mm, 1), temp_c, round(humidity, 1))

    rows: List[Dict] = []
    for region_name, rinfo in regions.items():
        reg_mult = rinfo["price_multiplier"]
        for crop in crops:
            cname = crop["name"]
            base_p = crop["base_price_inr_qtl"]
            msp = crop["msp_inr_qtl"]
            vol = crop["volatility_factor"]
            wsens = crop["weather_sensitivity"]
            trend_rate = crop["annual_trend_pct"] / 100.0
            harvest_months = crop["harvest_months"]
            demand_peaks = crop["demand_peak_months"]
            ideal_t = 0.5 * (crop["ideal_temp_min"] + crop["ideal_temp_max"])
            ideal_r = crop["ideal_rain_monthly_mm"]

            prev_price = base_p * reg_mult * 0.82
            ar_shock = 0.0

            for idx, dt in enumerate(dates):
                m = dt.month
                years_elapsed = idx / 12.0
                rain_mm, temp_c, humidity = region_weather[(region_name, idx)]

                trend_mult = (1.0 + trend_rate) ** (years_elapsed - 4.5)
                harvest_prox = max(math.exp(-(_month_distance(m, hm) ** 2) / 1.4) for hm in harvest_months)
                demand_prox = max(math.exp(-(_month_distance(m, dm) ** 2) / 1.8) for dm in demand_peaks)

                seasonal_price_factor = 1.0 - (0.11 + 0.10 * vol) * harvest_prox + (0.09 + 0.08 * vol) * demand_prox

                lag_idx = max(0, idx - 1)
                lag_rain, lag_temp, _ = region_weather[(region_name, lag_idx)]
                rain_dev = abs(lag_rain - ideal_r) / max(ideal_r, 30.0)
                temp_dev = max(0.0, abs(lag_temp - ideal_t) - 4.0) / 8.0
                weather_stress = min(0.55, 0.35 * rain_dev + 0.45 * temp_dev)
                weather_price_lift = 1.0 + wsens * 0.24 * (weather_stress - 0.18)

                demand_index = float(
                    np.clip(
                        64.0 + 18.0 * demand_prox - 8.0 * harvest_prox + 1.1 * years_elapsed + rng.normal(0, 3.2),
                        35.0,
                        99.0,
                    )
                )

                base_arrivals = 1800.0 if crop["category"] != "Horticulture" else 3400.0
                arrivals_tonnes = max(
                    180.0,
                    base_arrivals
                    * (0.65 + 1.25 * harvest_prox)
                    * max(0.55, 1.08 - 0.38 * weather_stress)
                    * (1.0 + rng.normal(0, 0.09)),
                )

                supply_ratio = base_arrivals / arrivals_tonnes
                demand_supply_factor = 1.0 + 0.14 * ((demand_index - 65.0) / 35.0) + 0.11 * (supply_ratio - 1.0)

                ar_shock = 0.52 * ar_shock + rng.normal(0.0, vol * 0.26)
                fundamental_price = (
                    base_p
                    * reg_mult
                    * trend_mult
                    * seasonal_price_factor
                    * weather_price_lift
                    * demand_supply_factor
                )

                modal_price = 0.35 * prev_price + 0.65 * fundamental_price * (1.0 + ar_shock)
                if msp > 0:
                    modal_price = max(modal_price, msp * 0.91 * (1.0 + 0.02 * years_elapsed - 0.08))
                modal_price = max(450.0, round(modal_price, 2))
                prev_price = modal_price

                spread = max(0.04, 0.06 + 0.18 * vol)
                min_price = round(modal_price * (1.0 - spread * rng.uniform(0.7, 1.1)), 2)
                max_price = round(modal_price * (1.0 + spread * rng.uniform(0.8, 1.25)), 2)
                input_cost_index = round(100.0 * (1.038 ** years_elapsed) + rng.normal(0, 1.0), 2)

                rows.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "year": int(dt.year),
                        "month": int(m),
                        "region": region_name,
                        "market_hub": rinfo["market_hub"],
                        "crop": cname,
                        "category": crop["category"],
                        "modal_price": modal_price,
                        "min_price": min_price,
                        "max_price": max_price,
                        "arrivals_tonnes": round(arrivals_tonnes, 1),
                        "demand_index": round(demand_index, 1),
                        "rainfall_mm": rain_mm,
                        "temp_c": temp_c,
                        "humidity_pct": humidity,
                        "input_cost_index": input_cost_index,
                    }
                )

    df = pd.DataFrame(rows)
    if save_files:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        df.to_csv(CSV_PATH, index=False)
        with sqlite3.connect(DB_PATH) as conn:
            df.to_sql("market_weather", conn, if_exists="replace", index=False)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_crop_region_date ON market_weather(crop, region, date)")
    return df


def load_market_data() -> pd.DataFrame:
    """Load the persisted market & weather dataset, generating it if missing."""
    if CSV_PATH.exists():
        return pd.read_csv(CSV_PATH)
    return generate_dataset(save_files=True)


if __name__ == "__main__":
    dataframe = generate_dataset()
    print(f"Generated {len(dataframe)} records -> {CSV_PATH} & {DB_PATH}")
