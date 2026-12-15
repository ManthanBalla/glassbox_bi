"""Numerically defensive, holdout-only forecast metrics."""
import numpy as np


def _number(value):
    return None if value is None or not np.isfinite(value) else float(value)


def calculate(actual, predicted, training=None, seasonal_period=1):
    a, p = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    if a.shape != p.shape:
        raise ValueError("Actual and predicted arrays must have identical shape")
    if np.any(np.isfinite(a) & ~np.isfinite(p)):
        raise ValueError("Nonfinite predictions for observed targets")
    mask = np.isfinite(a) & np.isfinite(p)
    a, p = a[mask], p[mask]
    if not len(a):
        return {key: None for key in ("mae", "mse", "rmse", "mape", "smape", "wape", "mase", "mean_error", "r2", "count")}
    error = a - p
    absolute = np.abs(error)
    mse = np.mean(error ** 2)
    nonzero = np.abs(a) > 0
    smape_denominator = np.abs(a) + np.abs(p)
    smape_valid = smape_denominator > 0
    scale = None
    if training is not None:
        train = np.asarray(training, dtype=float)
        lag = max(1, int(seasonal_period))
        if len(train) > lag:
            left, right = train[lag:], train[:-lag]
            valid = np.isfinite(left) & np.isfinite(right)
            if valid.any():
                scale = np.mean(np.abs(left[valid] - right[valid]))
    total = np.sum(np.abs(a))
    variance = np.sum((a - np.mean(a)) ** 2)
    return {
        "bias": _number(100 * np.sum(error) / total) if total > 0 else None,
        "mape_excluded_zero_actuals": int((~nonzero).sum()),
        "count": int(len(a)), "mae": _number(np.mean(absolute)), "mse": _number(mse),
        "rmse": _number(np.sqrt(mse)),
        "mape": _number(100 * np.mean(absolute[nonzero] / np.abs(a[nonzero]))) if nonzero.any() else None,
        "smape": _number(100 * np.mean(np.divide(2*absolute, smape_denominator, out=np.zeros_like(a), where=smape_valid))),
        "wape": _number(100 * np.sum(absolute) / total) if total > 0 else None,
        "mase": _number(np.mean(absolute) / scale) if scale is not None and scale > 0 else None,
        "mean_error": _number(np.mean(error)),
        "r2": _number(1 - np.sum(error ** 2) / variance) if len(a) >= 2 and variance > 0 else None,
    }


METRIC_INFO = {
    "mae": ("Average absolute error in target units", "lower", "Scale dependent"),
    "mse": ("Average squared error", "lower", "Squares target units; sensitive to outliers"),
    "rmse": ("Square root of average squared error", "lower", "Sensitive to large misses"),
    "mape": ("Average absolute percent error", "lower", "Zero actuals excluded; unavailable if all actuals are zero"),
    "smape": ("Symmetric percent error", "lower", "Zero/zero contributes zero"),
    "wape": ("Total absolute error divided by total absolute actual", "lower", "Unavailable when absolute actual total is zero"),
    "mase": ("Error scaled by training seasonal-naive error", "lower", "Unavailable when training scale is zero"),
    "mean_error": ("Average actual minus forecast", "closer to zero", "Positive means underprediction"),
    "r2": ("Fraction of holdout variation explained", "higher", "Unavailable for constant or single-observation holdout"),
}


def describe(values, baseline=None):
    result = {}
    for key, (description, direction, limitation) in METRIC_INFO.items():
        value = values.get(key)
        reference = baseline.get(key) if baseline else None
        improvement = None
        if value is not None and reference is not None and key not in ("mean_error", "r2") and abs(reference) > 0:
            improvement = 100 * (reference - value) / abs(reference)
        result[key] = {"value": value, "description": description, "prefer": direction,
                       "limitation": limitation, "baseline": reference,
                       "improvement_percent": improvement,
                       "interpretation": "Unavailable for these observations" if value is None else
                       ("Better than baseline" if improvement is not None and improvement > 0 else
                        "Worse than baseline" if improvement is not None and improvement < 0 else "Measured on observed holdout values")}
    return result
