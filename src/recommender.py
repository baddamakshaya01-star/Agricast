"""Intelligent crop selection, profitability, risk scoring & portfolio decision-support engine."""

from __future__ import annotations

from typing import Dict, List

import numpy as np
import pandas as pd

from src.data_generator import load_profiles
from src.forecaster import forecast_crop_price


MONTH_NAMES = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _month_distance(m1: int, m2: int) -> int:
    diff = abs(m1 - m2)
    return min(diff, 12 - diff)


def _growing_months(sowing_month: int, duration_months: int) -> List[int]:
    return [((sowing_month - 1 + offset) % 12) + 1 for offset in range(duration_months + 1)]


def _score_water(crop_need: str, farmer_water: str) -> tuple[float, str]:
    levels = {"Low": 1, "Medium": 2, "High": 3}
    c_lvl = levels.get(crop_need, 2)
    f_lvl = levels.get(farmer_water, 2)
    if f_lvl >= c_lvl:
        return 100.0, "Adequate irrigation/water match"
    if f_lvl == c_lvl - 1:
        return 58.0, "Moderate water deficit risk (supplemental irrigation needed)"
    return 20.0, "Severe water shortage mismatch for high-water crop"


def recommend_crops(
    df: pd.DataFrame,
    region: str,
    sowing_month: int,
    soil_type: str,
    water_availability: str = "Medium",
    land_acres: float = 5.0,
    risk_tolerance: str = "Balanced",
    rain_shift_pct: float = 0.0,
    temp_shift_c: float = 0.0,
    demand_shift_pct: float = 0.0,
    cost_inflation_pct: float = 0.0,
) -> Dict:
    """
    Evaluate all crops for a farmer's field & sowing calendar, combining
    ML price forecasts at expected harvest time with agronomic suitability,
    profitability, downside risk, and diversification guidance.
    """
    profiles = load_profiles()
    if region not in profiles["regions"]:
        raise ValueError(f"Unknown region '{region}'.")

    crops_cfg = profiles["crops"]
    latest_date = pd.to_datetime(df["date"].max())
    latest_month = int(latest_date.month)

    # Calculate months from latest dataset date until sowing_month
    months_to_sow = (sowing_month - latest_month) % 12
    max_duration = max(c["duration_months"] for c in crops_cfg)
    horizon_needed = max(8, months_to_sow + max_duration + 2)

    candidates: List[Dict] = []
    for crop in crops_cfg:
        cname = crop["name"]
        dur = int(crop["duration_months"])
        harvest_month = ((sowing_month - 1 + dur) % 12) + 1
        harvest_offset = months_to_sow + dur  # 1-indexed forecast step corresponding to harvest
        fc = forecast_crop_price(
            df=df,
            crop=cname,
            region=region,
            horizon=horizon_needed,
            rain_shift_pct=rain_shift_pct,
            temp_shift_c=temp_shift_c,
            demand_shift_pct=demand_shift_pct,
            weather_sensitivity=crop["weather_sensitivity"],
            msp_inr_qtl=crop["msp_inr_qtl"],
            fast_mode=True,
        )

        # Harvest step index (clamp inside forecast length)
        h_idx = min(len(fc["forecast"]) - 1, max(0, harvest_offset - 1))
        harvest_pt = fc["forecast"][h_idx]
        harvest_price = float(harvest_pt["ensemble"])

        # Post-harvest storage opportunity (1-2 months later for low-perishability crops)
        best_sell_price = harvest_price
        best_sell_month = harvest_month
        if crop["perishability"] == "Low" and h_idx + 2 < len(fc["forecast"]):
            for extra in (1, 2):
                cand_pt = fc["forecast"][h_idx + extra]
                if cand_pt["ensemble"] > best_sell_price * 1.03:
                    best_sell_price = float(cand_pt["ensemble"])
                    best_sell_month = int(cand_pt["month"])

        # 1. Agronomic & Weather Suitability (0..100)
        sow_dists = [_month_distance(sowing_month, sm) for sm in crop["sowing_months"]]
        min_sow_dist = min(sow_dists)
        if min_sow_dist == 0:
            season_score = 100.0
            season_status = "Optimal sowing window"
        elif min_sow_dist == 1:
            season_score = 72.0
            season_status = "Near-window sowing (mild timing shift)"
        else:
            season_score = max(12.0, 42.0 - 10.0 * (min_sow_dist - 2))
            season_status = f"Off-season (recommended sowing: {', '.join(MONTH_NAMES[m] for m in crop['sowing_months'])})"

        soil_match = soil_type in crop["suitable_soils"]
        soil_score = 100.0 if soil_match else 45.0

        water_score, water_note = _score_water(crop["water_need"], water_availability)
        region_score = 100.0 if region in crop["preferred_regions"] else 70.0

        # Evaluate expected growing-season weather vs crop thermal/rainfall optima
        grow_months = _growing_months(sowing_month, dur)
        grow_sub = df[(df["crop"] == cname) & (df["region"] == region) & (df["month"].isin(grow_months))]
        avg_grow_temp = float(grow_sub["temp_c"].mean()) + temp_shift_c
        avg_grow_rain = float(grow_sub["rainfall_mm"].mean()) * (1.0 + rain_shift_pct / 100.0)

        t_min, t_max = crop["ideal_temp_min"], crop["ideal_temp_max"]
        if t_min <= avg_grow_temp <= t_max:
            temp_fit = 100.0
        else:
            t_gap = min(abs(avg_grow_temp - t_min), abs(avg_grow_temp - t_max))
            temp_fit = max(25.0, 100.0 - 11.0 * t_gap)

        ideal_r = crop["ideal_rain_monthly_mm"]
        rain_ratio = avg_grow_rain / max(ideal_r, 20.0)
        if 0.65 <= rain_ratio <= 1.45:
            rain_fit = 100.0
        else:
            r_gap = max(0.65 - rain_ratio, rain_ratio - 1.45)
            rain_fit = max(30.0, 100.0 - 65.0 * r_gap)
        # Irrigated high/medium water availability buffers low rainfall
        if water_availability == "High" and rain_ratio < 0.65:
            rain_fit = min(100.0, rain_fit + 32.0)
        elif water_availability == "Medium" and rain_ratio < 0.65:
            rain_fit = min(100.0, rain_fit + 16.0)

        weather_fit = 0.55 * temp_fit + 0.45 * rain_fit
        agronomic_score = (
            0.34 * season_score
            + 0.22 * soil_score
            + 0.18 * water_score
            + 0.16 * weather_fit
            + 0.10 * region_score
        )

        # 2. Weather-adjusted yield & financial return
        yield_mult = 0.62 + 0.42 * (agronomic_score / 100.0)
        expected_yield = round(crop["avg_yield_qtl_acre"] * yield_mult, 2)
        cost_acre = round(crop["cultivation_cost_inr_acre"] * (1.0 + cost_inflation_pct / 100.0), 2)
        gross_rev_acre = round(harvest_price * expected_yield, 2)
        net_profit_acre = round(gross_rev_acre - cost_acre, 2)
        roi_pct = round((net_profit_acre / max(cost_acre, 1.0)) * 100.0, 1)
        breakeven_price = round(cost_acre / max(expected_yield, 0.1), 2)

        # 3. Price stability & downside risk score (higher = safer/more stable)
        ci_width_pct = ((harvest_pt["ci80_high"] - harvest_pt["ci80_low"]) / max(harvest_price, 1.0)) * 100.0
        perish_penalty = {"Low": 0.0, "Medium": 12.0, "High": 25.0}[crop["perishability"]]
        msp_bonus = 10.0 if crop["msp_inr_qtl"] > 0 else 0.0
        stability_score = float(
            np.clip(100.0 - 1.45 * fc["historical_cv_pct"] - 0.85 * ci_width_pct - perish_penalty + msp_bonus, 15.0, 98.0)
        )

        # 4. Demand & price momentum score
        demand_score = float(np.clip(harvest_pt["expected_demand_index"], 35.0, 99.0))
        momentum_bonus = float(np.clip(fc["expected_change_pct"] * 1.4, -12.0, 15.0))
        market_momentum_score = float(np.clip(demand_score + momentum_bonus, 25.0, 99.0))

        # Normalize profit score across realistic range (-10k to +140k/acre)
        profit_score = float(np.clip((net_profit_acre + 10000.0) / 1100.0, 0.0, 100.0))
        roi_score = float(np.clip(roi_pct / 1.8, 0.0, 100.0))
        return_score = 0.58 * profit_score + 0.42 * roi_score

        if risk_tolerance == "Conservative":
            weights = (0.28, 0.36, 0.26, 0.10)
        elif risk_tolerance == "Growth":
            weights = (0.48, 0.28, 0.10, 0.14)
        else:  # Balanced
            weights = (0.38, 0.32, 0.18, 0.12)

        composite = (
            weights[0] * return_score
            + weights[1] * agronomic_score
            + weights[2] * stability_score
            + weights[3] * market_momentum_score
        )
        # Cap strongly off-season crops so viable seasonal choices lead clearly
        if min_sow_dist >= 2:
            composite *= 0.62

        # Build concise explanation bullets
        reasons = [season_status]
        if soil_match:
            reasons.append(f"Well-suited for {soil_type} soil")
        else:
            reasons.append(f"Suboptimal soil ({soil_type}); prefers {', '.join(crop['suitable_soils'][:2])}")
        reasons.append(water_note)
        if crop["msp_inr_qtl"] > 0:
            reasons.append(f"MSP safety floor ₹{crop['msp_inr_qtl']:,.0f}/qtl reduces downside")
        else:
            reasons.append(f"No MSP floor; {crop['perishability'].lower()} perishability & {fc['historical_cv_pct']:.1f}% price volatility")
        if best_sell_month != harvest_month:
            reasons.append(
                f"Storing until {MONTH_NAMES[best_sell_month]} could lift price to ₹{best_sell_price:,.0f}/qtl"
            )

        risk_label = "Low" if stability_score >= 70 else ("Moderate" if stability_score >= 48 else "High")

        candidates.append(
            {
                "crop": cname,
                "category": crop["category"],
                "seasons": crop["seasons"],
                "duration_months": dur,
                "sowing_month_name": MONTH_NAMES[sowing_month],
                "harvest_month": harvest_month,
                "harvest_month_name": MONTH_NAMES[harvest_month],
                "best_sell_month_name": MONTH_NAMES[best_sell_month],
                "best_sell_price": round(best_sell_price, 2),
                "current_price": fc["latest_price"],
                "forecast_harvest_price": round(harvest_price, 2),
                "forecast_ci80": [harvest_pt["ci80_low"], harvest_pt["ci80_high"]],
                "msp_inr_qtl": crop["msp_inr_qtl"],
                "expected_yield_qtl_acre": expected_yield,
                "cultivation_cost_acre": cost_acre,
                "gross_revenue_acre": gross_rev_acre,
                "net_profit_acre": net_profit_acre,
                "total_net_profit": round(net_profit_acre * land_acres, 2),
                "total_investment": round(cost_acre * land_acres, 2),
                "roi_pct": roi_pct,
                "breakeven_price": breakeven_price,
                "suitability_score": round(agronomic_score, 1),
                "stability_score": round(stability_score, 1),
                "market_momentum_score": round(market_momentum_score, 1),
                "decision_score": round(composite, 1),
                "risk_level": risk_label,
                "perishability": crop["perishability"],
                "in_season": min_sow_dist <= 1,
                "forecast_mape_pct": fc["metrics"]["ensemble"]["mape_pct"],
                "expected_grow_temp_c": round(avg_grow_temp, 1),
                "expected_grow_rain_mm": round(avg_grow_rain, 1),
                "reasons": reasons,
            }
        )

    candidates.sort(key=lambda c: c["decision_score"], reverse=True)
    for rank, item in enumerate(candidates, start=1):
        item["rank"] = rank

    # Construct optimal 2-crop diversification portfolio
    in_season_top = [c for c in candidates if c["in_season"] and c["net_profit_acre"] > 0]
    pool = in_season_top if len(in_season_top) >= 2 else candidates
    primary = pool[0]
    # Pick a secondary crop that provides either strong stability or category diversification
    hedge_candidates = [c for c in pool[1:5] if c["crop"] != primary["crop"]]
    secondary = max(
        hedge_candidates,
        key=lambda c: c["stability_score"] * 0.6 + c["decision_score"] * 0.4 + (10.0 if c["category"] != primary["category"] else 0.0),
    ) if hedge_candidates else primary

    if land_acres >= 2.0 and secondary["crop"] != primary["crop"]:
        p_share = 0.65 if risk_tolerance == "Growth" else (0.55 if risk_tolerance == "Conservative" else 0.60)
        s_share = round(1.0 - p_share, 2)
        p_acres = round(land_acres * p_share, 2)
        s_acres = round(land_acres - p_acres, 2)
        blended_profit = round(primary["net_profit_acre"] * p_acres + secondary["net_profit_acre"] * s_acres, 2)
        blended_cost = round(primary["cultivation_cost_acre"] * p_acres + secondary["cultivation_cost_acre"] * s_acres, 2)
        portfolio = {
            "strategy": "Diversified Dual-Crop Allocation",
            "allocations": [
                {
                    "crop": primary["crop"],
                    "role": "Primary Profit Driver",
                    "share_pct": int(round(p_share * 100)),
                    "acres": p_acres,
                    "expected_profit": round(primary["net_profit_acre"] * p_acres, 2),
                },
                {
                    "crop": secondary["crop"],
                    "role": "Income Stability Hedge",
                    "share_pct": int(round(s_share * 100)),
                    "acres": s_acres,
                    "expected_profit": round(secondary["net_profit_acre"] * s_acres, 2),
                },
            ],
            "total_expected_profit": blended_profit,
            "total_investment": blended_cost,
            "blended_roi_pct": round((blended_profit / max(blended_cost, 1.0)) * 100.0, 1),
        }
    else:
        portfolio = {
            "strategy": "Focused Single-Crop Allocation",
            "allocations": [
                {
                    "crop": primary["crop"],
                    "role": "Primary Recommended Crop",
                    "share_pct": 100,
                    "acres": land_acres,
                    "expected_profit": primary["total_net_profit"],
                }
            ],
            "total_expected_profit": primary["total_net_profit"],
            "total_investment": primary["total_investment"],
            "blended_roi_pct": primary["roi_pct"],
        }

    return {
        "inputs": {
            "region": region,
            "market_hub": profiles["regions"][region]["market_hub"],
            "sowing_month": sowing_month,
            "sowing_month_name": MONTH_NAMES[sowing_month],
            "soil_type": soil_type,
            "water_availability": water_availability,
            "land_acres": land_acres,
            "risk_tolerance": risk_tolerance,
            "rain_shift_pct": rain_shift_pct,
            "temp_shift_c": temp_shift_c,
            "demand_shift_pct": demand_shift_pct,
            "cost_inflation_pct": cost_inflation_pct,
        },
        "top_recommendation": candidates[0],
        "portfolio": portfolio,
        "recommendations": candidates,
    }
