"""Multi-model crop price prediction & forecasting engine (Holt-Winters, Ridge, GBDT Ensemble)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


FEATURE_NAMES = [
    "lag_1",
    "lag_2",
    "lag_3",
    "lag_6",
    "lag_12",
    "roll_mean_3",
    "roll_mean_6",
    "roll_std_3",
    "momentum_3",
    "sin_m1",
    "cos_m1",
    "sin_m2",
    "cos_m2",
    "rainfall_mm",
    "temp_c",
    "humidity_pct",
    "demand_index",
    "arrivals_tonnes",
    "demand_supply_ratio",
    "rain_anomaly",
    "temp_anomaly",
    "time_idx",
]

FEATURE_GROUPS = {
    "Historical Price & Momentum": [
        "lag_1",
        "lag_2",
        "lag_3",
        "lag_6",
        "lag_12",
        "roll_mean_3",
        "roll_mean_6",
        "roll_std_3",
        "momentum_3",
        "time_idx",
    ],
    "Seasonal Cycle": ["sin_m1", "cos_m1", "sin_m2", "cos_m2"],
    "Market Demand & Supply": ["demand_index", "arrivals_tonnes", "demand_supply_ratio"],
    "Rainfall & Humidity": ["rainfall_mm", "humidity_pct", "rain_anomaly"],
    "Temperature Pattern": ["temp_c", "temp_anomaly"],
}


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    """Compute MAE, RMSE, MAPE (%), and R2 score."""
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    err = y_true - y_pred
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    denom = np.where(np.abs(y_true) < 1e-6, 1.0, np.abs(y_true))
    mape = float(np.mean(np.abs(err) / denom) * 100.0)
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 1e-9 else 0.0
    return {
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "mape_pct": round(mape, 2),
        "r2": round(max(-1.0, min(1.0, r2)), 3),
    }


@dataclass
class _TreeNode:
    feature_idx: int = -1
    threshold: float = 0.0
    value: float = 0.0
    left: Optional["_TreeNode"] = None
    right: Optional["_TreeNode"] = None


class _CARTRegressor:
    """Compact vectorized CART decision tree regressor in pure NumPy."""

    def __init__(self, max_depth: int = 3, min_samples_leaf: int = 4) -> None:
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.root: Optional[_TreeNode] = None
        self.feature_gains: Optional[np.ndarray] = None

    def fit(self, X: np.ndarray, y: np.ndarray) -> "_CARTRegressor":
        self.feature_gains = np.zeros(X.shape[1], dtype=float)
        self.root = self._build(X, y, depth=0)
        return self

    def _build(self, X: np.ndarray, y: np.ndarray, depth: int) -> _TreeNode:
        n_samples, n_features = X.shape
        node_val = float(np.mean(y))
        if depth >= self.max_depth or n_samples < 2 * self.min_samples_leaf or np.std(y) < 1e-8:
            return _TreeNode(value=node_val)

        total_sum = float(np.sum(y))
        total_sq = float(np.sum(y * y))
        parent_sse = total_sq - (total_sum * total_sum) / n_samples

        best_gain = 0.0
        best_feat = -1
        best_thresh = 0.0
        best_left_mask = None

        for j in range(n_features):
            col = X[:, j]
            order = np.argsort(col)
            col_sorted = col[order]
            y_sorted = y[order]

            if col_sorted[-1] - col_sorted[0] < 1e-9:
                continue

            # Evaluate candidate split points efficiently with prefix sums
            y_cumsum = np.cumsum(y_sorted)
            y2_cumsum = np.cumsum(y_sorted * y_sorted)

            # Valid split indices respecting min_samples_leaf and distinct adjacent values
            lo = self.min_samples_leaf - 1
            hi = n_samples - self.min_samples_leaf - 1
            if hi < lo:
                continue

            valid = np.where(col_sorted[lo : hi + 1] < col_sorted[lo + 1 : hi + 2])[0] + lo
            if valid.size == 0:
                continue

            # Sample up to 16 split quantiles for speed when many unique values exist
            if valid.size > 16:
                valid = valid[np.linspace(0, valid.size - 1, 16, dtype=int)]

            n_left = valid + 1
            n_right = n_samples - n_left
            sum_left = y_cumsum[valid]
            sum_right = total_sum - sum_left
            sq_left = y2_cumsum[valid]
            sq_right = total_sq - sq_left

            sse_split = (sq_left - (sum_left ** 2) / n_left) + (sq_right - (sum_right ** 2) / n_right)
            gains = parent_sse - sse_split
            idx_max = int(np.argmax(gains))
            if gains[idx_max] > best_gain:
                split_i = int(valid[idx_max])
                best_gain = float(gains[idx_max])
                best_feat = j
                best_thresh = 0.5 * float(col_sorted[split_i] + col_sorted[split_i + 1])

        if best_feat == -1 or best_gain <= 1e-8:
            return _TreeNode(value=node_val)

        if self.feature_gains is not None:
            self.feature_gains[best_feat] += best_gain

        best_left_mask = X[:, best_feat] <= best_thresh
        left_node = self._build(X[best_left_mask], y[best_left_mask], depth + 1)
        right_node = self._build(X[~best_left_mask], y[~best_left_mask], depth + 1)
        return _TreeNode(feature_idx=best_feat, threshold=best_thresh, value=node_val, left=left_node, right=right_node)

    def predict(self, X: np.ndarray) -> np.ndarray:
        assert self.root is not None
        out = np.empty(X.shape[0], dtype=float)
        for i in range(X.shape[0]):
            node = self.root
            row = X[i]
            while node.left is not None and node.right is not None:
                node = node.left if row[node.feature_idx] <= node.threshold else node.right
            out[i] = node.value
        return out


class NumPyGBDTRegressor:
    """Gradient Boosted Decision Trees regressor implemented in pure NumPy."""

    def __init__(
        self,
        n_estimators: int = 40,
        learning_rate: float = 0.09,
        max_depth: int = 3,
        min_samples_leaf: int = 4,
        subsample: float = 0.85,
        seed: int = 42,
    ) -> None:
        self.n_estimators = n_estimators
        self.learning_rate = learning_rate
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.subsample = subsample
        self.seed = seed
        self.init_pred: float = 0.0
        self.trees: List[_CARTRegressor] = []
        self.feature_importances_: Optional[np.ndarray] = None

    def fit(self, X: np.ndarray, y: np.ndarray) -> "NumPyGBDTRegressor":
        rng = np.random.default_rng(self.seed)
        self.init_pred = float(np.mean(y))
        pred = np.full(y.shape[0], self.init_pred, dtype=float)
        self.trees = []
        total_gains = np.zeros(X.shape[1], dtype=float)
        n = X.shape[0]
        sub_n = max(min(n, int(n * self.subsample)), min(n, 8))

        for _ in range(self.n_estimators):
            residuals = y - pred
            idx = rng.choice(n, size=sub_n, replace=False) if sub_n < n else np.arange(n)
            tree = _CARTRegressor(max_depth=self.max_depth, min_samples_leaf=self.min_samples_leaf)
            tree.fit(X[idx], residuals[idx])
            pred += self.learning_rate * tree.predict(X)
            self.trees.append(tree)
            if tree.feature_gains is not None:
                total_gains += tree.feature_gains

        gain_sum = float(np.sum(total_gains))
        self.feature_importances_ = total_gains / gain_sum if gain_sum > 0 else np.ones(X.shape[1]) / X.shape[1]
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        pred = np.full(X.shape[0], self.init_pred, dtype=float)
        for tree in self.trees:
            pred += self.learning_rate * tree.predict(X)
        return pred


class RidgeModel:
    """L2-regularized linear regression with feature standardization."""

    def __init__(self, alpha: float = 3.0) -> None:
        self.alpha = alpha
        self.mean_: Optional[np.ndarray] = None
        self.std_: Optional[np.ndarray] = None
        self.weights_: Optional[np.ndarray] = None
        self.bias_: float = 0.0

    def fit(self, X: np.ndarray, y: np.ndarray) -> "RidgeModel":
        self.mean_ = np.mean(X, axis=0)
        self.std_ = np.std(X, axis=0)
        self.std_ = np.where(self.std_ < 1e-8, 1.0, self.std_)
        Xs = (X - self.mean_) / self.std_
        self.bias_ = float(np.mean(y))
        yc = y - self.bias_
        n_features = Xs.shape[1]
        A = Xs.T @ Xs + self.alpha * np.eye(n_features)
        b = Xs.T @ yc
        self.weights_ = np.linalg.solve(A, b)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        assert self.mean_ is not None and self.std_ is not None and self.weights_ is not None
        Xs = (X - self.mean_) / self.std_
        return self.bias_ + Xs @ self.weights_


class HoltWintersModel:
    """Additive Triple Exponential Smoothing (Level + Trend + 12-Month Seasonality)."""

    def __init__(self, season_len: int = 12) -> None:
        self.season_len = season_len
        self.alpha = 0.4
        self.beta = 0.1
        self.gamma = 0.25
        self.level = 0.0
        self.trend = 0.0
        self.seasonals: np.ndarray = np.zeros(season_len)
        self.n_train = 0

    def _run_filter(
        self, y: np.ndarray, alpha: float, beta: float, gamma: float
    ) -> Tuple[np.ndarray, float, float, np.ndarray]:
        m = self.season_len
        n = len(y)
        if n < m + 2:
            mean_val = float(np.mean(y))
            return np.full(n, mean_val), mean_val, 0.0, np.zeros(m)

        season_avgs = [float(np.mean(y[:m]))]
        seasonals = np.array([float(y[i] - season_avgs[0]) for i in range(m)], dtype=float)
        level = float(y[0] - seasonals[0])
        trend = float((np.mean(y[m : min(2 * m, n)]) - np.mean(y[:m])) / m) if n >= 2 * m else 0.0

        fitted = np.empty(n, dtype=float)
        for i in range(n):
            s_idx = i % m
            val = float(y[i])
            fitted[i] = level + trend + seasonals[s_idx]
            last_level = level
            level = alpha * (val - seasonals[s_idx]) + (1.0 - alpha) * (level + trend)
            trend = beta * (level - last_level) + (1.0 - beta) * trend
            seasonals[s_idx] = gamma * (val - level) + (1.0 - gamma) * seasonals[s_idx]
        return fitted, level, trend, seasonals

    def fit(self, y: np.ndarray) -> "HoltWintersModel":
        y = np.asarray(y, dtype=float)
        self.n_train = len(y)
        best_rmse = float("inf")
        best_params = (0.4, 0.08, 0.25)
        best_state = None

        for a in (0.25, 0.45, 0.65):
            for b in (0.03, 0.10, 0.20):
                for g in (0.15, 0.30, 0.45):
                    fitted, lvl, tr, seas = self._run_filter(y, a, b, g)
                    start = min(self.season_len, len(y) - 1)
                    rmse = float(np.sqrt(np.mean((y[start:] - fitted[start:]) ** 2)))
                    if rmse < best_rmse:
                        best_rmse = rmse
                        best_params = (a, b, g)
                        best_state = (lvl, tr, seas)

        self.alpha, self.beta, self.gamma = best_params
        assert best_state is not None
        self.level, self.trend, self.seasonals = best_state
        return self

    def predict(self, steps: int) -> np.ndarray:
        preds = np.empty(steps, dtype=float)
        m = self.season_len
        for h in range(1, steps + 1):
            s_idx = (self.n_train + h - 1) % m
            preds[h - 1] = max(250.0, self.level + h * self.trend + self.seasonals[s_idx])
        return preds


def _prepare_series(df: pd.DataFrame, crop: str, region: str) -> pd.DataFrame:
    sub = df[(df["crop"] == crop) & (df["region"] == region)].copy()
    if sub.empty:
        raise ValueError(f"No historical data found for crop='{crop}' in region='{region}'.")
    sub["date_dt"] = pd.to_datetime(sub["date"])
    sub = sub.sort_values("date_dt").reset_index(drop=True)
    return sub


def _build_supervised_matrix(sub: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, Dict[int, Dict[str, float]]]:
    prices = sub["modal_price"].to_numpy(dtype=float)
    months = sub["month"].to_numpy(dtype=int)
    rain = sub["rainfall_mm"].to_numpy(dtype=float)
    temp = sub["temp_c"].to_numpy(dtype=float)
    hum = sub["humidity_pct"].to_numpy(dtype=float)
    demand = sub["demand_index"].to_numpy(dtype=float)
    arrivals = sub["arrivals_tonnes"].to_numpy(dtype=float)

    # Monthly climatology averages for anomaly & future scenario projection
    climatology: Dict[int, Dict[str, float]] = {}
    for m in range(1, 13):
        mask = months == m
        if np.any(mask):
            climatology[m] = {
                "rain": float(np.mean(rain[mask])),
                "temp": float(np.mean(temp[mask])),
                "hum": float(np.mean(hum[mask])),
                "demand": float(np.mean(demand[mask])),
                "arrivals": float(np.mean(arrivals[mask])),
            }
        else:
            climatology[m] = {
                "rain": float(np.mean(rain)),
                "temp": float(np.mean(temp)),
                "hum": float(np.mean(hum)),
                "demand": float(np.mean(demand)),
                "arrivals": float(np.mean(arrivals)),
            }

    n = len(sub)
    X_rows = []
    y_rows = []
    start_idx = 12 if n > 24 else 3

    for i in range(start_idx, n):
        p_1 = prices[i - 1]
        p_2 = prices[i - 2] if i >= 2 else p_1
        p_3 = prices[i - 3] if i >= 3 else p_2
        p_6 = prices[i - 6] if i >= 6 else float(np.mean(prices[:i]))
        p_12 = prices[i - 12] if i >= 12 else float(np.mean(prices[:i]))
        r_m3 = float(np.mean(prices[max(0, i - 3) : i]))
        r_m6 = float(np.mean(prices[max(0, i - 6) : i]))
        r_s3 = float(np.std(prices[max(0, i - 3) : i]))
        mom_3 = (p_1 - p_3) / max(p_3, 1.0)

        m = int(months[i])
        ang1 = 2.0 * math.pi * m / 12.0
        ang2 = 4.0 * math.pi * m / 12.0
        clim = climatology[m]
        rain_anom = (rain[i] - clim["rain"]) / max(clim["rain"], 20.0)
        temp_anom = temp[i] - clim["temp"]
        ds_ratio = demand[i] / max(arrivals[i] / 1000.0, 0.2)

        X_rows.append(
            [
                p_1,
                p_2,
                p_3,
                p_6,
                p_12,
                r_m3,
                r_m6,
                r_s3,
                mom_3,
                math.sin(ang1),
                math.cos(ang1),
                math.sin(ang2),
                math.cos(ang2),
                rain[i],
                temp[i],
                hum[i],
                demand[i],
                arrivals[i],
                ds_ratio,
                rain_anom,
                temp_anom,
                float(i),
            ]
        )
        y_rows.append(prices[i])

    return np.array(X_rows, dtype=float), np.array(y_rows, dtype=float), climatology


def _build_step_vector(
    history_prices: List[float],
    month: int,
    time_idx: int,
    rain: float,
    temp: float,
    hum: float,
    demand: float,
    arrivals: float,
    clim_month: Dict[str, float],
) -> np.ndarray:
    p_1 = history_prices[-1]
    p_2 = history_prices[-2] if len(history_prices) >= 2 else p_1
    p_3 = history_prices[-3] if len(history_prices) >= 3 else p_2
    p_6 = history_prices[-6] if len(history_prices) >= 6 else float(np.mean(history_prices))
    p_12 = history_prices[-12] if len(history_prices) >= 12 else float(np.mean(history_prices))
    r_m3 = float(np.mean(history_prices[-3:]))
    r_m6 = float(np.mean(history_prices[-6:]))
    r_s3 = float(np.std(history_prices[-3:]))
    mom_3 = (p_1 - p_3) / max(p_3, 1.0)

    ang1 = 2.0 * math.pi * month / 12.0
    ang2 = 4.0 * math.pi * month / 12.0
    rain_anom = (rain - clim_month["rain"]) / max(clim_month["rain"], 20.0)
    temp_anom = temp - clim_month["temp"]
    ds_ratio = demand / max(arrivals / 1000.0, 0.2)

    return np.array(
        [
            p_1,
            p_2,
            p_3,
            p_6,
            p_12,
            r_m3,
            r_m6,
            r_s3,
            mom_3,
            math.sin(ang1),
            math.cos(ang1),
            math.sin(ang2),
            math.cos(ang2),
            rain,
            temp,
            hum,
            demand,
            arrivals,
            ds_ratio,
            rain_anom,
            temp_anom,
            float(time_idx),
        ],
        dtype=float,
    ).reshape(1, -1)


def _iterative_ml_forecast(
    model,
    base_prices: List[float],
    last_date: pd.Timestamp,
    last_time_idx: int,
    horizon: int,
    climatology: Dict[int, Dict[str, float]],
    rain_shift_pct: float = 0.0,
    temp_shift_c: float = 0.0,
    demand_shift_pct: float = 0.0,
    weather_sensitivity: float = 0.55,
) -> Tuple[np.ndarray, List[Dict]]:
    hist = list(base_prices)
    preds = []
    future_meta = []

    for h in range(1, horizon + 1):
        fdate = last_date + pd.DateOffset(months=h)
        m = int(fdate.month)
        clim = climatology[m]

        rain = max(1.0, clim["rain"] * (1.0 + rain_shift_pct / 100.0))
        temp = clim["temp"] + temp_shift_c
        hum = float(np.clip(clim["hum"] + 0.18 * rain_shift_pct - 0.6 * temp_shift_c, 20.0, 96.0))
        demand = float(np.clip(clim["demand"] * (1.0 + demand_shift_pct / 100.0), 30.0, 100.0))

        # Extreme weather shock also tightens expected market arrivals slightly
        weather_shock_mag = abs(rain_shift_pct) / 100.0 * 0.45 + max(0.0, abs(temp_shift_c) - 1.0) * 0.05
        arrivals = max(150.0, clim["arrivals"] * max(0.65, 1.0 - weather_sensitivity * weather_shock_mag))

        x_step = _build_step_vector(
            history_prices=hist,
            month=m,
            time_idx=last_time_idx + h,
            rain=rain,
            temp=temp,
            hum=hum,
            demand=demand,
            arrivals=arrivals,
            clim_month=clim,
        )
        p_hat = max(250.0, float(model.predict(x_step)[0]))
        hist.append(p_hat)
        preds.append(p_hat)
        future_meta.append(
            {
                "date": fdate.strftime("%Y-%m-%d"),
                "month": m,
                "expected_rain_mm": round(rain, 1),
                "expected_temp_c": round(temp, 1),
                "expected_demand_index": round(demand, 1),
            }
        )
    return np.array(preds, dtype=float), future_meta


_FORECAST_CACHE: Dict[Tuple, Dict] = {}


def clear_forecast_cache() -> None:
    """Clear memory cache of trained forecasts."""
    global _FORECAST_CACHE
    _FORECAST_CACHE.clear()


def forecast_crop_price(
    df: pd.DataFrame,
    crop: str,
    region: str,
    horizon: int = 6,
    rain_shift_pct: float = 0.0,
    temp_shift_c: float = 0.0,
    demand_shift_pct: float = 0.0,
    weather_sensitivity: float = 0.55,
    msp_inr_qtl: float = 0.0,
    fast_mode: bool = False,
) -> Dict:
    """
    Train Holt-Winters, Ridge Regression, and GBDT models on historical data,
    evaluate on holdout window, compute ensemble weights & prediction intervals,
    and generate multi-month ahead forecasts with optional what-if shocks.
    """
    cache_key = (
        len(df),
        str(df["date"].iloc[-1]) if not df.empty else "",
        crop,
        region,
        horizon,
        round(rain_shift_pct, 1),
        round(temp_shift_c, 1),
        round(demand_shift_pct, 1),
        round(weather_sensitivity, 2),
        round(msp_inr_qtl, 1),
        fast_mode,
    )
    if cache_key in _FORECAST_CACHE:
        return _FORECAST_CACHE[cache_key].copy()
    sub = _prepare_series(df, crop, region)
    prices = sub["modal_price"].to_numpy(dtype=float)
    dates = sub["date"].tolist()
    last_date = pd.to_datetime(dates[-1])

    X_all, y_all, climatology = _build_supervised_matrix(sub)
    n_sup = len(y_all)
    val_size = min(10, max(4, n_sup // 5))
    split_sup = n_sup - val_size
    split_raw = len(prices) - val_size

    # 1. Validation split evaluation
    hw_val = HoltWintersModel().fit(prices[:split_raw])
    hw_val_preds = hw_val.predict(val_size)

    ridge_val = RidgeModel(alpha=4.0).fit(X_all[:split_sup], y_all[:split_sup])
    ridge_val_preds = ridge_val.predict(X_all[split_sup:])

    gbdt_val = NumPyGBDTRegressor(n_estimators=28 if fast_mode else 42, max_depth=3, seed=42).fit(
        X_all[:split_sup], y_all[:split_sup]
    )
    gbdt_val_preds = gbdt_val.predict(X_all[split_sup:])

    y_val = y_all[split_sup:]
    m_hw = compute_metrics(y_val, hw_val_preds)
    m_ridge = compute_metrics(y_val, ridge_val_preds)
    m_gbdt = compute_metrics(y_val, gbdt_val_preds)

    # Inverse-RMSE ensemble weights
    rmses = np.array([max(m_hw["rmse"], 1.0), max(m_ridge["rmse"], 1.0), max(m_gbdt["rmse"], 1.0)])
    inv_err = 1.0 / (rmses ** 1.35)
    weights = inv_err / np.sum(inv_err)
    w_hw, w_ridge, w_gbdt = float(weights[0]), float(weights[1]), float(weights[2])

    ens_val_preds = w_hw * hw_val_preds + w_ridge * ridge_val_preds + w_gbdt * gbdt_val_preds
    m_ens = compute_metrics(y_val, ens_val_preds)

    # 2. Refit on full series for future forecasting
    hw_full = HoltWintersModel().fit(prices)
    ridge_full = RidgeModel(alpha=4.0).fit(X_all, y_all)
    gbdt_full = NumPyGBDTRegressor(n_estimators=32 if fast_mode else 48, max_depth=3, seed=42).fit(X_all, y_all)

    hw_fut = hw_full.predict(horizon)
    # Apply mild weather/demand adjustment to Holt-Winters for extreme scenario shocks
    shock_adj = 1.0 + 0.0018 * demand_shift_pct + weather_sensitivity * (
        0.0014 * abs(rain_shift_pct) + 0.012 * max(0.0, abs(temp_shift_c) - 0.8)
    )
    hw_fut_adj = hw_fut * shock_adj

    ridge_fut, fut_meta = _iterative_ml_forecast(
        ridge_full,
        prices.tolist(),
        last_date,
        len(prices) - 1,
        horizon,
        climatology,
        rain_shift_pct=rain_shift_pct,
        temp_shift_c=temp_shift_c,
        demand_shift_pct=demand_shift_pct,
        weather_sensitivity=weather_sensitivity,
    )
    gbdt_fut, _ = _iterative_ml_forecast(
        gbdt_full,
        prices.tolist(),
        last_date,
        len(prices) - 1,
        horizon,
        climatology,
        rain_shift_pct=rain_shift_pct,
        temp_shift_c=temp_shift_c,
        demand_shift_pct=demand_shift_pct,
        weather_sensitivity=weather_sensitivity,
    )

    ens_fut = w_hw * hw_fut_adj + w_ridge * ridge_fut + w_gbdt * gbdt_fut

    # Residual standard deviation for prediction intervals
    val_sigma = max(float(np.std(y_val - ens_val_preds)), float(np.mean(prices) * 0.03))
    forecast_points = []
    for h in range(horizon):
        p = float(ens_fut[h])
        if msp_inr_qtl > 0:
            # Soft MSP floor expectation
            p = max(p, msp_inr_qtl * 0.90)
        step_sigma = val_sigma * math.sqrt(1.0 + 0.14 * h)
        ci80_lo = max(250.0, p - 1.28 * step_sigma)
        ci80_hi = p + 1.28 * step_sigma
        ci95_lo = max(200.0, p - 1.96 * step_sigma)
        ci95_hi = p + 1.96 * step_sigma

        meta = fut_meta[h]
        forecast_points.append(
            {
                "date": meta["date"],
                "month": meta["month"],
                "ensemble": round(p, 2),
                "holt_winters": round(float(hw_fut_adj[h]), 2),
                "ridge": round(float(ridge_fut[h]), 2),
                "gbdt": round(float(gbdt_fut[h]), 2),
                "ci80_low": round(ci80_lo, 2),
                "ci80_high": round(ci80_hi, 2),
                "ci95_low": round(ci95_lo, 2),
                "ci95_high": round(ci95_hi, 2),
                "expected_rain_mm": meta["expected_rain_mm"],
                "expected_temp_c": meta["expected_temp_c"],
                "expected_demand_index": meta["expected_demand_index"],
            }
        )

    # 3. Seasonal index (month 1..12 relative to annual average)
    overall_mean = float(np.mean(prices[-36:] if len(prices) >= 36 else prices))
    seasonal_index = []
    recent_sub = sub.tail(36) if len(sub) >= 36 else sub
    for m in range(1, 13):
        m_vals = recent_sub[recent_sub["month"] == m]["modal_price"]
        idx_val = (float(m_vals.mean()) / overall_mean * 100.0) if not m_vals.empty else 100.0
        seasonal_index.append({"month": m, "index": round(idx_val, 1)})

    # 4. Feature group importance from GBDT
    raw_imp = gbdt_full.feature_importances_ if gbdt_full.feature_importances_ is not None else np.zeros(len(FEATURE_NAMES))
    group_importances = []
    for grp_name, cols in FEATURE_GROUPS.items():
        grp_val = sum(float(raw_imp[FEATURE_NAMES.index(c)]) for c in cols)
        group_importances.append({"group": grp_name, "importance_pct": round(grp_val * 100.0, 1)})
    group_importances.sort(key=lambda d: d["importance_pct"], reverse=True)

    # Historical recent slice + validation backtest series for charting
    hist_tail = sub.tail(24).copy()
    history_records = [
        {
            "date": r["date"],
            "modal_price": round(float(r["modal_price"]), 2),
            "min_price": round(float(r["min_price"]), 2),
            "max_price": round(float(r["max_price"]), 2),
            "rainfall_mm": round(float(r["rainfall_mm"]), 1),
            "temp_c": round(float(r["temp_c"]), 1),
            "demand_index": round(float(r["demand_index"]), 1),
            "arrivals_tonnes": round(float(r["arrivals_tonnes"]), 1),
        }
        for _, r in hist_tail.iterrows()
    ]

    val_dates = dates[-val_size:]
    backtest_series = [
        {
            "date": val_dates[i],
            "actual": round(float(y_val[i]), 2),
            "predicted": round(float(ens_val_preds[i]), 2),
        }
        for i in range(val_size)
    ]

    latest_price = float(prices[-1])
    avg_forecast = float(np.mean([pt["ensemble"] for pt in forecast_points]))
    price_change_pct = ((avg_forecast - latest_price) / latest_price) * 100.0

    res = {
        "crop": crop,
        "region": region,
        "latest_date": dates[-1],
        "latest_price": round(latest_price, 2),
        "avg_forecast_price": round(avg_forecast, 2),
        "expected_change_pct": round(price_change_pct, 2),
        "historical_cv_pct": round(float(np.std(prices[-24:]) / np.mean(prices[-24:]) * 100.0), 2),
        "model_weights": {
            "holt_winters": round(w_hw, 3),
            "ridge": round(w_ridge, 3),
            "gbdt": round(w_gbdt, 3),
        },
        "metrics": {
            "ensemble": m_ens,
            "holt_winters": m_hw,
            "ridge": m_ridge,
            "gbdt": m_gbdt,
        },
        "history": history_records,
        "backtest": backtest_series,
        "forecast": forecast_points,
        "seasonal_index": seasonal_index,
        "feature_importance": group_importances,
    }
    _FORECAST_CACHE[cache_key] = res
    return res
