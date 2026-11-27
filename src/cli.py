"""Command-line interface for quick crop price forecasting and crop selection advisory."""

from __future__ import annotations

import argparse

from src.data_generator import load_market_data, load_profiles
from src.forecaster import forecast_crop_price
from src.recommender import recommend_crops


def main() -> None:
    parser = argparse.ArgumentParser(description="AgriCast AI CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    fc_p = sub.add_parser("forecast", help="Forecast crop prices for a region")
    fc_p.add_argument("--crop", default="Wheat")
    fc_p.add_argument("--region", default="North Plains")
    fc_p.add_argument("--horizon", type=int, default=6)
    fc_p.add_argument("--rain-shift", type=float, default=0.0)
    fc_p.add_argument("--temp-shift", type=float, default=0.0)
    fc_p.add_argument("--demand-shift", type=float, default=0.0)

    rec_p = sub.add_parser("recommend", help="Recommend best crops for a farmer's field")
    rec_p.add_argument("--region", default="North Plains")
    rec_p.add_argument("--month", type=int, default=11)
    rec_p.add_argument("--soil", default="Alluvial")
    rec_p.add_argument("--water", default="Medium", choices=["Low", "Medium", "High"])
    rec_p.add_argument("--acres", type=float, default=5.0)
    rec_p.add_argument("--risk", default="Balanced", choices=["Conservative", "Balanced", "Growth"])

    args = parser.parse_args()
    df = load_market_data()

    if args.command == "forecast":
        profiles = load_profiles()
        cfg = next((c for c in profiles["crops"] if c["name"] == args.crop), {})
        res = forecast_crop_price(
            df,
            crop=args.crop,
            region=args.region,
            horizon=args.horizon,
            rain_shift_pct=args.rain_shift,
            temp_shift_c=args.temp_shift,
            demand_shift_pct=args.demand_shift,
            weather_sensitivity=cfg.get("weather_sensitivity", 0.55),
            msp_inr_qtl=cfg.get("msp_inr_qtl", 0.0),
        )
        m = res["metrics"]["ensemble"]
        print(f"\n=== {res['crop']} ({res['region']}) Price Forecast ===")
        print(f"Latest ({res['latest_date']}): INR {res['latest_price']:,.2f}/qtl | Ensemble MAPE: {m['mape_pct']}% | R2: {m['r2']}")
        for pt in res["forecast"]:
            print(
                f"  {pt['date']}: INR {pt['ensemble']:,.2f}/qtl "
                f"[80% CI: {pt['ci80_low']:,.0f} - {pt['ci80_high']:,.0f}] "
                f"(Rain {pt['expected_rain_mm']}mm, Temp {pt['expected_temp_c']}C)"
            )

    elif args.command == "recommend":
        res = recommend_crops(
            df,
            region=args.region,
            sowing_month=args.month,
            soil_type=args.soil,
            water_availability=args.water,
            land_acres=args.acres,
            risk_tolerance=args.risk,
        )
        print(f"\n=== Crop Selection Recommendations ({args.region}, Sowing Month {args.month}, {args.soil}, {args.acres} acres) ===")
        for item in res["recommendations"][:5]:
            print(
                f"#{item['rank']} {item['crop']:16s} | Score: {item['decision_score']:5.1f} | "
                f"Harvest Price: INR {item['forecast_harvest_price']:,.0f}/qtl | "
                f"Net Profit/acre: INR {item['net_profit_acre']:,.0f} (ROI {item['roi_pct']}%) | Risk: {item['risk_level']}"
            )
        p = res["portfolio"]
        print(f"\nPortfolio Strategy: {p['strategy']} -> Blended Profit: INR {p['total_expected_profit']:,.0f} (ROI {p['blended_roi_pct']}%)")


if __name__ == "__main__":
    main()
