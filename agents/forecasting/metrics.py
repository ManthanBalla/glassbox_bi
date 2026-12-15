"""Forecast error measures. Residuals are actual minus predicted."""

from typing import Any, Dict, Optional
import numpy as np


METRIC_DEFINITIONS = {
    "mae": {"formula": "mean(abs(actual - predicted))", "direction": "lower", "units": "target"},
    "mse": {"formula": "mean((actual - predicted)^2)", "direction": "lower", "units": "target^2"},
    "rmse": {"formula": "sqrt(MSE)", "direction": "lower", "units": "target"},
    "mape": {"formula": "100 * mean(abs(actual - predicted) / abs(actual)) over nonzero actuals", "direction": "lower", "units": "%"},
    "smape": {"formula": "100 * mean(2 * abs(actual - predicted) / (abs(actual) + abs(predicted))); zero/zero contributes 0", "direction": "lower", "units": "%"},
    "wape": {"formula": "100 * sum(abs(actual - predicted)) / sum(abs(actual))", "direction": "lower", "units": "%"},
    "mase": {"formula": "holdout MAE / mean(abs(training[t] - training[t-m]))", "direction": "lower", "units": "ratio"},
    "r2": {"formula": "1 - sum((actual - predicted)^2) / sum((actual - mean(actual))^2)", "direction": "higher", "units": "ratio"},
    "bias": {"formula": "100 * sum(actual - predicted) / sum(abs(actual)); positive means underforecast", "direction": "target-dependent", "units": "%"},
}


def _arrays(actual, predicted):
    a, p = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    if a.shape != p.shape or a.ndim != 1 or not len(a) or not np.isfinite(a).all() or not np.isfinite(p).all():
        raise ValueError("Metrics require equal-length, nonempty, finite one-dimensional arrays.")
    return a, p


def calculate_mae(actual: np.ndarray, predicted: np.ndarray) -> float:
    a, p = _arrays(actual, predicted)
    return float(np.mean(np.abs(a - p)))


def calculate_rmse(actual: np.ndarray, predicted: np.ndarray) -> float:
    a, p = _arrays(actual, predicted)
    return float(np.sqrt(np.mean(np.square(a - p))))


def calculate_mape(actual: np.ndarray, predicted: np.ndarray) -> Optional[float]:
    a, p = _arrays(actual, predicted)
    eligible = a != 0
    return float(100 * np.mean(np.abs((a[eligible] - p[eligible]) / a[eligible]))) if eligible.any() else None


def calculate_smape(actual: np.ndarray, predicted: np.ndarray) -> float:
    a, p = _arrays(actual, predicted)
    denominator = np.abs(a) + np.abs(p)
    terms = np.divide(2 * np.abs(a - p), denominator, out=np.zeros_like(a), where=denominator != 0)
    return float(100 * np.mean(terms))


def calculate_mase(actual_holdout: np.ndarray, predicted_holdout: np.ndarray,
                   train_series: np.ndarray, seasonal_period: int = 1) -> Optional[float]:
    mae = calculate_mae(actual_holdout, predicted_holdout)
    train = np.asarray(train_series, dtype=float)
    lag = max(1, int(seasonal_period))
    if len(train) <= lag or not np.isfinite(train).all():
        return None
    scale = float(np.mean(np.abs(train[lag:] - train[:-lag])))
    return float(mae / scale) if scale > 0 and np.isfinite(scale) else None


def evaluate_forecast(actual: np.ndarray, predicted: np.ndarray,
                      train_series: np.ndarray, seasonal_period: int = 1) -> Dict[str, Any]:
    a, p = _arrays(actual, predicted)
    residual = a - p
    mae = float(np.mean(np.abs(residual)))
    mse = float(np.mean(np.square(residual)))
    abs_actual_sum = float(np.abs(a).sum())
    zero_actuals = int((a == 0).sum())
    total_variation = float(np.square(a - a.mean()).sum())
    mase = calculate_mase(a, p, train_series, seasonal_period)
    values = {
        "mae": mae, "mse": mse, "rmse": float(np.sqrt(mse)),
        "mape": calculate_mape(a, p), "smape": calculate_smape(a, p),
        "wape": float(100 * np.abs(residual).sum() / abs_actual_sum) if abs_actual_sum > 0 else None,
        "mase": mase, "r2": float(1 - np.square(residual).sum() / total_variation) if total_variation > 0 else None,
        "bias": float(100 * residual.sum() / abs_actual_sum) if abs_actual_sum > 0 else None,
    }
    result = {name: round(value, 4) if value is not None else None for name, value in values.items()}
    result.update({"beats_baseline": None, "mase_below_one": mase < 1 if mase is not None else None,
                   "evaluated_observations": len(a), "excluded_observations": 0,
                   "mape_evaluated_observations": len(a) - zero_actuals,
                   "mape_excluded_zero_actuals": zero_actuals,
                   "metric_definitions": METRIC_DEFINITIONS})
    return result
