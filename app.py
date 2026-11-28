"""Entry point for running the AgriCast AI Web Application."""

from __future__ import annotations

import argparse
import os

from src.data_generator import load_market_data
from src.server import run_server


def main() -> None:
    parser = argparse.ArgumentParser(description="AgriCast AI - Intelligent Crop Price Prediction & Selection Server")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"), help="Bind host (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")), help="Bind port (default 8080)")
    args = parser.parse_args()

    df = load_market_data()
    # Pre-warm ML forecast cache for default crop & region so first load is instant
    try:
        from src.forecaster import generate_price_forecast
        generate_price_forecast(df, "Wheat", "North Plains", horizon=6, sowing_month=11)
        generate_price_forecast(df, "Wheat", "North Plains", horizon=12, sowing_month=11)
    except Exception as _e:
        pass

    server = run_server(host=args.host, port=args.port)
    print(f"AgriCast AI ready with {len(df)} historical records.")
    print(f"Open dashboard in browser: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down AgriCast AI server...")
        server.server_close()


if __name__ == "__main__":
    main()
