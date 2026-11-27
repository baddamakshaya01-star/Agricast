# AgriCast AI — Intelligent Crop Price Prediction & Forecasting for Crop Selection

**AgriCast AI** is a full-stack machine learning and decision-support system built to help farmers and agricultural planners select optimal crops using multi-model price forecasting, weather pattern analysis, seasonal trend decomposition, and profitability/risk modeling.

## Key Capabilities

1. **Multi-Model Price Forecasting Engine (`src/forecaster.py`)**
   - Combines **Seasonal Holt-Winters**, **Exogenous Ridge Regression**, and a **NumPy Gradient Boosted Decision Tree (GBDT)** regressor into an inverse-RMSE weighted Ensemble.
   - Incorporates lag prices, rolling volatility & momentum, Fourier seasonal harmonics, rainfall anomalies, temperature deviations, and demand-to-supply ratios.
   - Outputs 1–12 month forecasts with **80% and 95% prediction intervals**, out-of-sample backtest metrics (**MAE, RMSE, MAPE, R²**), seasonal price indices, and feature importance breakdowns.

2. **Intelligent Crop Selection & Portfolio Advisor (`src/recommender.py`)**
   - Matches farmer field conditions (**Region, Sowing Month, Soil Type, Water Availability, Land Size, Risk Tolerance**) against crop agronomic profiles and forecasted harvest-month prices.
   - Computes weather-adjusted expected yield, cultivation cost, net profit/acre, ROI %, breakeven price, and downside risk score.
   - Recommends a **2-Crop Diversification Portfolio** to balance high returns with income stability.

3. **Weather & Market Shock Simulator**
   - Interactive "What-If" scenario testing for rainfall anomalies (`-40%` to `+40%`), temperature shifts (`-3°C` to `+4°C`), demand surges/drops, and input cost inflation.

4. **Market Intelligence & Custom CSV Upload (`src/server.py`)**
   - Built-in 83-month (2020–2026) multi-region agricultural market & weather dataset (`data/crop_market_weather_data.csv` + SQLite `data/agricast.db`).
   - Supports uploading custom mandi price CSV files via API or web UI.

## Running the Project

```bash
# Start the web dashboard (default http://127.0.0.1:8080)
python app.py

# Or run CLI forecast / crop recommendation
python -m src.cli forecast --crop Wheat --region "North Plains" --horizon 6
python -m src.cli recommend --region "North Plains" --month 11 --soil Alluvial --acres 5

# Run automated test suite
python -m unittest discover -s tests -v
```
