"""Deterministic explanations and diagnostics for preprocessing reports."""

import math
import re
import numpy as np
import pandas as pd


def _round(value, digits=1):
    return round(float(value), digits) if pd.notna(value) and math.isfinite(float(value)) else 0.0


def detect_roles(df):
    """Describe columns with conservative, explainable semantic heuristics."""
    dates, targets, dimensions, columns = [], [], [], []
    n = len(df)
    for col in df.columns:
        s = df[col]
        name = str(col).lower()
        tokens = set(re.split(r"[^a-z0-9]+", name)) - {""}
        missing = float(s.isna().mean()) if n else 1.0
        distinct = int(s.nunique(dropna=True))
        valid = s.dropna()
        date_name = bool(tokens & {"date", "time", "timestamp", "day", "month", "year", "period", "dt"})
        parsed = pd.to_datetime(valid.head(100), errors="coerce", format="mixed") if (date_name or not pd.api.types.is_numeric_dtype(s)) and not pd.api.types.is_bool_dtype(s) else pd.Series(dtype="datetime64[ns]")
        parseability = float(parsed.notna().mean()) if len(parsed) else 0.0
        chronological = float(parsed.dropna().is_monotonic_increasing) if len(parsed.dropna()) > 1 else 0.0
        date_score = min(100, round(35 * date_name + 35 * parseability + 10 * min(1, distinct / max(1, n * .5)) + 10 * chronological + 10 * (1 - missing)))
        is_date = pd.api.types.is_datetime64_any_dtype(s) or (parseability >= .8 and (date_name or not pd.api.types.is_numeric_dtype(s)))
        if is_date:
            dates.append({"column": col, "confidence": date_score, "reasons": [r for ok, r in [(date_name, "Date-like name"), (parseability >= .8, "Values parse as dates"), (chronological == 1, "Chronological order"), (missing < .1, "Low missingness")] if ok]})

        numeric = pd.to_numeric(s, errors="coerce")
        numeric_rate = float(numeric.notna().sum() / max(1, valid.size))
        id_like = bool(tokens & {"id", "identifier", "key", "code"}) or name.endswith("_id")
        dimension_name = bool(tokens & {"store", "department", "dept", "product", "region", "category", "segment", "channel", "brand", "market", "branch", "customer", "warehouse", "location"})
        flag_name = bool(tokens & {"flag", "indicator", "is", "has", "holiday", "active"})
        target_name = bool(tokens & {"sales", "revenue", "demand", "quantity", "amount", "orders", "units", "count", "total", "volume", "profit", "gmv", "price", "target"})
        variation = numeric.dropna().nunique() > 1
        binary = distinct == 2
        zero_one = binary and numeric.notna().sum() == valid.size and set(numeric.dropna().unique()).issubset({0, 1})
        integral = numeric.dropna().size > 0 and bool(np.isclose(numeric.dropna() % 1, 0).all())
        unique_ratio = distinct / max(1, valid.size)
        reasons = []
        if is_date:
            role, confidence = "datetime", date_score
            reasons.append("Date values and/or a date-like column name")
        elif pd.api.types.is_bool_dtype(s):
            role, confidence = "boolean", 95
            reasons.append("Boolean data type")
        elif id_like:
            role, confidence = ("primary_identifier" if unique_ratio >= .98 else "foreign_identifier"), 90
            reasons.append("Identifier-like name and uniqueness pattern")
        elif dimension_name and (integral or numeric_rate < .9):
            role, confidence = "categorical_dimension", 85
            reasons.append("Business dimension name; values represent groups")
        elif binary and (flag_name or zero_one) and not target_name:
            role, confidence = "binary_flag", 85 if flag_name else 65
            reasons.append("Two distinct values; suitable as a flag, not a continuous measure")
        elif numeric_rate >= .9:
            role = "numerical_measure" if target_name else "continuous_variable" if not integral else "discrete_numerical"
            confidence = 85 if target_name else 65
            reasons.append("Quantitative values" + (" with a measure-like name" if target_name else "; unique values alone do not imply an identifier"))
        elif distinct < max(3, n * .5):
            role, confidence = "categorical_dimension", 70
            reasons.append("Repeated nonnumeric categories")
        else:
            role, confidence = "text", 65
            reasons.append("Nonnumeric free text or mostly unique labels")
        operations = {
            "datetime": ["sort", "group_by_period"], "boolean": ["count", "group"],
            "binary_flag": ["count", "group", "any", "all"],
            "primary_identifier": ["count_distinct", "join"], "foreign_identifier": ["count_distinct", "group", "join"],
            "categorical_dimension": ["group", "filter", "count"],
            "numerical_measure": ["sum", "mean", "median", "min", "max"],
            "continuous_variable": ["mean", "median", "min", "max"],
            "discrete_numerical": ["sum", "mean", "median", "count"],
            "text": ["filter", "count"]}
        columns.append({"column": col, "role": role, "confidence": confidence,
                        "confidence_kind": "heuristic", "reason": "; ".join(reasons),
                        "allowed_operations": operations[role],
                        "recommended_usage": "Review before aggregation" if role in ("continuous_variable", "discrete_numerical") else "Use as " + role.replace("_", " "),
                        "manual_confirmation_required": confidence < 80 or role in ("continuous_variable", "discrete_numerical")})
        target_score = max(0, min(100, round(25 * (numeric_rate >= .9) + 35 * target_name + 15 * variation + 15 * (1 - missing) + 10 * (distinct >= 3) - 70 * (id_like or dimension_name or binary or is_date))))
        if numeric_rate >= .7 and role in ("numerical_measure", "continuous_variable", "discrete_numerical"):
            targets.append({"column": col, "confidence": target_score, "reasons": reasons})
        if role in ("categorical_dimension", "foreign_identifier", "primary_identifier", "binary_flag", "boolean"):
            dimensions.append({"column": col, "confidence": confidence, "reasons": reasons})
    dates.sort(key=lambda item: item["confidence"], reverse=True)
    targets.sort(key=lambda item: item["confidence"], reverse=True)
    dimensions.sort(key=lambda item: item["confidence"], reverse=True)
    return {"date_candidates": dates, "target_candidates": targets, "business_dimensions": dimensions, "columns": columns}


def time_health(df, date_col, target_col, frequency=None):
    dates = pd.to_datetime(df[date_col], errors="coerce") if date_col in df else pd.Series(dtype="datetime64[ns]")
    freq = str(frequency or "").upper()
    if freq.startswith("W"):
        dates = dates.dt.to_period(freq if "-" in freq else "W-SUN").dt.end_time.dt.normalize()
    elif freq in ("MS", "QS", "YS"):
        dates = dates.dt.to_period({"MS": "M", "QS": "Q", "YS": "Y"}[freq]).dt.to_timestamp()
    invalid = int(dates.isna().sum())
    valid = dates.dropna().sort_values().drop_duplicates()
    duplicates = int(dates.dropna().duplicated().sum())
    target = pd.to_numeric(df[target_col], errors="coerce") if target_col in df else pd.Series(dtype=float)
    result = {"invalid_dates": invalid, "duplicate_dates": duplicates, "missing_periods": 0, "missing_dates": [], "largest_gap": 0, "longest_continuous_run": len(valid), "expected_observations": len(valid), "observed_observations": len(valid), "date_start": str(valid.iloc[0].date()) if len(valid) else None, "date_end": str(valid.iloc[-1].date()) if len(valid) else None, "frequency": frequency or "unknown", "target_constant": target.dropna().nunique() <= 1, "sufficient_history": len(valid) >= 24, "frequency_regular": True}
    if len(valid) < 2 or not frequency or frequency == "irregular":
        return result
    try:
        calendar = pd.date_range(valid.iloc[0], valid.iloc[-1], freq=frequency)
        observed = set(valid)
        present = [point in observed for point in calendar]
        gaps = [point for point, seen in zip(calendar, present) if not seen]
        result["expected_observations"] = len(calendar)
        result["observed_observations"] = sum(present)
        result["missing_periods"] = len(gaps)
        result["frequency_regular"] = len(gaps) == 0
        result["missing_dates"] = [str(point.date()) for point in gaps[:500]]
        run = longest = gap = largest = 0
        for seen in present:
            if seen:
                run += 1
                longest = max(longest, run)
                gap = 0
            else:
                gap += 1
                largest = max(largest, gap)
                run = 0
        result["largest_gap"] = largest
        result["longest_continuous_run"] = longest
    except (TypeError, ValueError):
        pass
    return result


def forecastability(df, date_col, target_col, frequency):
    y = pd.to_numeric(df[target_col], errors="coerce").dropna() if target_col in df else pd.Series(dtype=float)
    n = len(y)
    if n < 2:
        return {"score": 0, "trend": "Unknown", "seasonality": "Unknown", "variation": "Insufficient", "history": n, "autocorrelation": "Unknown", "details": {}}
    values = y.to_numpy(dtype=float)
    mean_abs = max(abs(float(np.mean(values))), 1e-9)
    cv = float(np.std(values) / mean_abs)
    slope = float(np.polyfit(np.arange(n), values, 1)[0]) if n > 2 else 0.0
    trend_strength = abs(slope * n) / max(float(np.std(values)), 1e-9)
    def corr(k):
        if n <= 2 * k or np.std(values[:-k]) < 1e-9 or np.std(values[k:]) < 1e-9:
            return 0.0
        return float(np.corrcoef(values[:-k], values[k:])[0, 1])
    autocorr = corr(1)
    # Search observed lags only; a calendar frequency does not prove a season.
    detrended = values - np.polyval(np.polyfit(np.arange(n), values, 1), np.arange(n)) if n >= 8 else values
    seasonal_lag, seasonal = None, 0.0
    if n >= 18:
        for lag in range(2, min(100, n // 3) + 1):
            left, right = detrended[:-lag], detrended[lag:]
            if np.std(left) < 1e-9 or np.std(right) < 1e-9:
                continue
            candidate = float(np.corrcoef(left, right)[0, 1])
            if np.isfinite(candidate) and candidate > seasonal:
                seasonal_lag, seasonal = lag, candidate
    valid_variation = np.isfinite(cv) and cv > 1e-6
    regular = str(frequency).lower() != "irregular" and date_col in df and not pd.to_datetime(df[date_col], errors="coerce").isna().any() and not df[date_col].duplicated().any()
    score = min(100, round(25 * min(1, n / 50) + 20 * valid_variation + 20 * regular + 15 * min(1, abs(autocorr) / .3) + 20 * min(1, seasonal / .4)))
    return {"score": score, "trend": "Strong" if trend_strength >= 1 else "Weak", "seasonality": "Candidate pattern" if seasonal >= .4 else "No strong pattern", "variation": "Good" if valid_variation else "Insufficient", "history": n, "autocorrelation": "Strong" if abs(autocorr) >= .5 else "Moderate" if abs(autocorr) >= .2 else "Weak", "details": {"coefficient_of_variation": _round(cv, 3), "trend_slope_per_period": _round(slope, 4), "lag_1_correlation": _round(autocorr, 3), "seasonal_lag": seasonal_lag, "seasonal_correlation": _round(seasonal, 3), "score_method": "Heuristic assessment: history 25, variation 20, date integrity 20, lag-1 autocorrelation 15, strongest observed detrended lag 20", "limitations": ["A high score does not guarantee low forecast error.", "An observed lag correlation does not prove a recurring season."]}}
