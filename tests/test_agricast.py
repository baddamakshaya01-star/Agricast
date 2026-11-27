"""Unit and integration tests for AgriCast AI forecasting, recommendation, and HTTP API."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.request

from src.data_generator import generate_dataset
from src.forecaster import forecast_crop_price
from src.recommender import recommend_crops
from src.server import run_server


class TestAgriCastSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.df = generate_dataset(save_files=False)

    def test_dataset_shape_and_columns(self) -> None:
        expected_cols = {
            "date",
            "year",
            "month",
            "region",
            "crop",
            "modal_price",
            "arrivals_tonnes",
            "demand_index",
            "rainfall_mm",
            "temp_c",
            "humidity_pct",
        }
        self.assertTrue(expected_cols.issubset(set(self.df.columns)))
        self.assertEqual(self.df["crop"].nunique(), 10)
        self.assertEqual(self.df["region"].nunique(), 5)
        self.assertEqual(len(self.df), 83 * 10 * 5)
        self.assertTrue((self.df["modal_price"] > 0).all())

    def test_ensemble_forecast_accuracy_and_intervals(self) -> None:
        res = forecast_crop_price(self.df, crop="Wheat", region="North Plains", horizon=6, msp_inr_qtl=2425)
        self.assertEqual(len(res["forecast"]), 6)
        ens_metrics = res["metrics"]["ensemble"]
        # Should achieve reasonable MAPE (< 15%) on staple cereal time series
        self.assertLess(ens_metrics["mape_pct"], 15.0)
        for pt in res["forecast"]:
            self.assertLessEqual(pt["ci95_low"], pt["ci80_low"])
            self.assertLessEqual(pt["ci80_low"], pt["ensemble"])
            self.assertLessEqual(pt["ensemble"], pt["ci80_high"])
            self.assertLessEqual(pt["ci80_high"], pt["ci95_high"])
        imp_sum = sum(g["importance_pct"] for g in res["feature_importance"])
        self.assertAlmostEqual(imp_sum, 100.0, delta=0.5)

    def test_weather_and_demand_shock_sensitivity(self) -> None:
        base = forecast_crop_price(self.df, crop="Tomato", region="Southern Basin", horizon=6)
        surge = forecast_crop_price(
            self.df,
            crop="Tomato",
            region="Southern Basin",
            horizon=6,
            rain_shift_pct=-35.0,
            temp_shift_c=2.5,
            demand_shift_pct=25.0,
            weather_sensitivity=0.88,
        )
        self.assertGreater(surge["avg_forecast_price"], base["avg_forecast_price"])

    def test_crop_recommender_seasonal_and_portfolio_logic(self) -> None:
        rabi = recommend_crops(
            self.df,
            region="North Plains",
            sowing_month=11,
            soil_type="Alluvial",
            water_availability="Medium",
            land_acres=5.0,
            risk_tolerance="Balanced",
        )
        self.assertEqual(len(rabi["recommendations"]), 10)
        top_rabi = rabi["top_recommendation"]
        self.assertTrue(top_rabi["in_season"])
        self.assertEqual(len(rabi["portfolio"]["allocations"]), 2)
        total_acres = sum(a["acres"] for a in rabi["portfolio"]["allocations"])
        self.assertAlmostEqual(total_acres, 5.0, places=2)

        kharif = recommend_crops(
            self.df,
            region="Central Plateau",
            sowing_month=6,
            soil_type="Black Cotton",
            water_availability="Medium",
            land_acres=4.0,
            risk_tolerance="Conservative",
        )
        self.assertTrue(kharif["top_recommendation"]["in_season"])
        self.assertIn("Kharif", kharif["top_recommendation"]["seasons"])

    def test_http_server_endpoints(self) -> None:
        server = run_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")
                self.assertGreaterEqual(health["records"], 4150)

            with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                html = resp.read().decode("utf-8")
                self.assertIn("AgriCast AI", html)
                self.assertIn("lang-select", html)
                self.assertIn("profit-compare-svg", html)
                self.assertIn("hero-slideshow", html)
                self.assertIn("mandi-ticker-track", html)
                self.assertIn("landing-screen", html)
                self.assertIn("app-shell", html)
                self.assertIn("app-sidebar", html)
                self.assertIn("topbar-landing-btn", html)
                self.assertIn("about-section", html)
                self.assertIn("landing-crops-chips", html)
                self.assertIn("view-soil", html)
                self.assertIn("view-reports", html)
                self.assertIn("view-alerts", html)

            for img in ("slide-grains.jpg", "slide-fields.jpg", "slide-mandi.jpg", "slide-smartfarm.jpg"):
                with urllib.request.urlopen(f"{base_url}/static/images/{img}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertGreater(len(resp.read()), 5000)

            with urllib.request.urlopen(f"{base_url}/static/i18n.js", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                i18n_js = resp.read().decode("utf-8")
                self.assertIn("AGRICAST_I18N", i18n_js)
                self.assertIn("हिन्दी", i18n_js)

            with urllib.request.urlopen(f"{base_url}/static/app.js", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                app_js = resp.read().decode("utf-8")
                self.assertIn("drawProfitComparisonSVG", app_js)

            req = urllib.request.Request(
                f"{base_url}/api/forecast",
                data=json.dumps({"crop": "Wheat", "region": "North Plains", "horizon": 4}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                fc = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(fc["forecast"]), 4)

            rec_req = urllib.request.Request(
                f"{base_url}/api/recommend",
                data=json.dumps({"region": "North Plains", "sowing_month": 11, "soil_type": "Alluvial"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(rec_req, timeout=15) as resp:
                self.assertEqual(resp.status, 200)
                rec = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(rec["recommendations"]), 10)

            with urllib.request.urlopen(f"{base_url}/api/live-status", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                live_info = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(live_info.get("live_synced"))
                self.assertIn("Open-Meteo", live_info.get("weather_provider", ""))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
