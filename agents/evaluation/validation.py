"""Dataset profiling and chronological validation planning without industry assumptions."""
import numpy as np
import pandas as pd
import warnings
from statsmodels.tsa.stattools import adfuller


def candidate_period(frequency):
    prefix = str(frequency or "").upper()[:1]
    return {"H": 24, "D": 7, "W": 52, "M": 12, "Q": 4}.get(prefix, 1)


def profile(data, date_column, target_column, frequency, include_stationarity=True):
    if date_column not in data or target_column not in data:
        return {"status": "unsupported", "reasons": ["Date or target column is missing"]}
    dates = pd.to_datetime(data[date_column], errors="coerce")
    target = pd.to_numeric(data[target_column], errors="coerce").to_numpy(dtype=float)
    finite = target[np.isfinite(target)]
    reasons = []
    if dates.isna().any():
        reasons.append("Invalid timestamps are present")
    if dates.duplicated().any():
        reasons.append("Duplicate timestamps are present")
    if not dates.is_monotonic_increasing:
        reasons.append("Timestamps are not sorted chronologically")
    regular = None
    if len(dates) >= 3 and not dates.isna().any():
        try:
            normalized_frequency = "h" if str(frequency).upper() in ("H", "HOURLY") else frequency
            expected = pd.date_range(dates.iloc[0], dates.iloc[-1], freq=normalized_frequency)
            regular = len(expected) == len(dates) and np.array_equal(expected.values, dates.values)
            if not regular:
                reasons.append("Historical timestamps are irregular for the declared frequency")
        except (ValueError, TypeError):
            reasons.append("Declared frequency cannot be validated")
    if len(finite) < 3:
        reasons.append("Fewer than three observed target values")
    if len(finite) and np.nanstd(finite) <= 1e-12 * max(np.nanmax(np.abs(finite)), np.finfo(float).tiny):
        reasons.append("Target is effectively constant; scaled diagnostics are undefined")
    scale = float(np.mean(np.abs(finite))) if len(finite) else None
    volatility = float(np.std(finite) / scale) if scale and scale > 0 else None
    trend = None
    outlier_count = None
    if len(finite) >= 8 and len(finite) == len(target):
        axis = np.arange(len(finite))
        slope = float(np.polyfit(axis, finite, 1)[0])
        trend = slope / scale if scale and scale > 0 else None
        detrended = finite - np.polyval(np.polyfit(axis, finite, 1), axis)
        center = float(np.median(detrended))
        mad = float(np.median(np.abs(detrended-center)))
        outlier_count = int(np.sum(np.abs(detrended-center) > 3.5*1.4826*mad)) if mad > 0 else None
    stationarity = {"status": "unavailable", "reason": "At least 24 complete observations are needed"}
    if include_stationarity and len(finite) >= 24 and len(finite) == len(target) and np.std(finite) > 0:
        try:
            with warnings.catch_warnings(record=True) as captured:
                warnings.simplefilter("always")
                try:
                    result = adfuller(finite[-512:], autolag="AIC", result_object=False)
                except TypeError:
                    result = adfuller(finite[-512:], autolag="AIC")
            if any("rank-deficient" in str(item.message) for item in captured):
                raise ValueError("ADF regression is rank-deficient")
            p_value = float(result[1])
            stationarity = {"status": "available", "p_value": p_value,
                            "assessment": "stationary evidence" if p_value < .05 else "nonstationary or inconclusive",
                            "note": "ADF is a limited statistical check, not a definitive classification"}
        except (ValueError, np.linalg.LinAlgError):
            stationarity = {"status": "unavailable", "reason": "ADF assumptions were not met"}
    candidate = candidate_period(frequency)
    detected = 1
    correlation = None
    if candidate > 1 and len(finite) >= 3*candidate and len(finite) == len(target):
        # Remove a fitted straight line before checking cycle correlation.
        axis = np.arange(len(finite))
        detrended = finite - np.polyval(np.polyfit(axis, finite, 1), axis)
        if np.std(detrended) > 0:
            correlation = float(np.corrcoef(detrended[candidate:], detrended[:-candidate])[0, 1])
            if np.isfinite(correlation) and correlation >= .45:
                detected = candidate
    break_strength = None
    if len(finite) >= 24:
        half = len(finite)//2
        left, right = finite[:half], finite[half:]
        pooled = float(np.std(finite))
        break_strength = float(abs(np.mean(left)-np.mean(right))/pooled) if pooled > 0 else None
    return {"status": "supported" if not reasons else "limited", "reasons": reasons,
            "observations": int(len(data)), "observed_targets": int(len(finite)),
            "missing_targets": int(len(target)-len(finite)), "zero_fraction": float(np.mean(finite == 0)) if len(finite) else None,
            "negative_fraction": float(np.mean(finite < 0)) if len(finite) else None,
            "mean_absolute_target": scale, "volatility": volatility, "regular_frequency": regular,
            "normalized_trend_per_period": trend, "outlier_count": outlier_count, "stationarity": stationarity,
            "candidate_seasonal_period": candidate, "detected_seasonal_period": detected,
            "seasonal_correlation": correlation, "structural_change_strength": break_strength,
            "intermittent": bool(len(finite) and np.mean(finite == 0) >= .3)}


def validation_plan(data_length, forecast_horizon, model_minimum, detected_period, config, expensive=False):
    minimum = max(int(model_minimum), 2*int(detected_period) if detected_period > 1 else 0)
    available = data_length-minimum
    if forecast_horizon is not None and int(forecast_horizon)<1:
        return {"status":"unavailable","reason":"Forecast horizon must be positive"}
    if available < 2:
        return {"status": "unavailable", "reason": f"Need at least {minimum + 2} training observations for two validation folds"}
    requested_horizon = config.get("validation_horizon")
    if requested_horizon is None:
        horizon = min(max(1, int(forecast_horizon or 1)), max(1, available//2))
    else:
        horizon = int(requested_horizon)
        if horizon<1: return {"status":"unavailable","reason":"Validation horizon must be positive"}
    possible = available//horizon
    if possible < 2:
        return {"status": "unavailable", "reason": "Requested validation horizon leaves fewer than two chronological folds"}
    requested_folds = config.get("folds")
    resource_limit = int(config.get("max_model_fits") or (2 if expensive else 4))
    if requested_folds is not None and (int(requested_folds) > possible or int(requested_folds) > resource_limit):
        return {"status": "unavailable", "reason": "Manual fold request exceeds feasible history or fit budget", "maximum_feasible_folds": min(possible, resource_limit), "requested_folds": requested_folds}
    count = min(possible, resource_limit, int(requested_folds) if requested_folds is not None else possible)
    if count < 2:
        return {"status": "unavailable", "reason": "Configured model fit budget permits fewer than two folds"}
    return {"status": "available", "horizon": horizon, "folds": count, "minimum_train": minimum,
            "requested_forecast_horizon": int(forecast_horizon or horizon),
            "horizon_reduced": requested_horizon is None and horizon < int(forecast_horizon or horizon),
            "training_history":data_length,"minimum_for_two_full_folds":minimum+2*int(forecast_horizon or horizon),
            "full_horizon_reason":f"After {minimum} training dates, {available} dates remain for nonoverlapping validation.",
            "model_fit_budget": resource_limit}
