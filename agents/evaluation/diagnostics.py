"""Diagnostics that never substitute future forecasts for observed holdout values."""
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.diagnostic import acorr_ljungbox, het_breuschpagan
from statsmodels.tsa.stattools import acf


def residuals(actual, predicted, dates, seasonal_period=1):
    a, p = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    mask = np.isfinite(a) & np.isfinite(p)
    a, p = a[mask], p[mask]
    e = a - p
    if not len(e):
        return {"status": "unavailable", "reason": "No observed holdout pairs"}
    std = float(np.std(e, ddof=1)) if len(e) > 1 else None
    acf_values = acf(e, nlags=min(20, len(e) - 2), fft=False).tolist() if len(e) >= 4 and np.std(e) > 0 else None
    lb = None
    if len(e) >= 10 and np.std(e) > 0:
        try:
            lag = min(10, max(1, len(e) // 5))
            test = acorr_ljungbox(e, lags=[lag], return_df=True)
            lb = {"lag": lag, "p_value": float(test.lb_pvalue.iloc[0]), "pattern_warning": bool(test.lb_pvalue.iloc[0] < .05)}
        except ValueError:
            pass
    normality = None
    if len(e) >= 8 and np.std(e) > 0:
        test = stats.normaltest(e)
        normality = {"p_value": float(test.pvalue), "note": "Normality is useful for some interval assumptions, but is not required for a useful forecast."}
    slope = None
    if len(e) >= 5:
        slope = float(stats.linregress(np.arange(len(e)), e).slope)
    heteroscedasticity = {"status": "unavailable", "reason": "At least 12 residuals are needed"}
    if len(e) >= 12 and np.std(e) > 0:
        try:
            design = np.column_stack((np.ones(len(e)), np.arange(len(e))))
            _, p_value, _, _ = het_breuschpagan(e, design)
            heteroscedasticity = {"status": "available", "p_value": float(p_value),
                                   "warning": bool(p_value < .05),
                                   "interpretation": "Residual spread changes over time" if p_value < .05 else "No strong change in residual spread detected"}
        except ValueError:
            pass
    seasonality = None
    if acf_values and seasonal_period > 1 and len(acf_values) > seasonal_period:
        seasonality = {"lag": seasonal_period, "correlation": float(acf_values[seasonal_period]),
                       "warning": bool(abs(acf_values[seasonal_period]) > 1.96/np.sqrt(len(e)))}
    outliers = [int(i) for i, value in enumerate(e) if std and abs(value - np.mean(e)) > 2 * std]
    hist, edges = np.histogram(e, bins=min(10, max(3, int(np.sqrt(len(e))))))
    return {"status": "available", "count": int(len(e)), "mean": float(np.mean(e)), "std": std,
            "points": [{"date": str(dates[i]), "actual": float(x), "predicted": float(y), "residual": float(x-y)}
                       for i, (x, y) in enumerate(zip(a, p))],
            "histogram": {"counts": hist.tolist(), "edges": edges.tolist()}, "acf": acf_values,
            "ljung_box": lb, "normality": normality, "trend_slope": slope, "remaining_seasonality": seasonality,
            "large_residual_indices": outliers,
            "interpretation": "Residual autocorrelation suggests a remaining pattern." if lb and lb["pattern_warning"] else
                              "No significant autocorrelation detected by available checks." if lb else
                              "Too few residuals to assess autocorrelation reliably.",
            "heteroscedasticity": heteroscedasticity}


def bias(actual, predicted):
    e = np.asarray(actual, dtype=float) - np.asarray(predicted, dtype=float)
    e = e[np.isfinite(e)]
    if not len(e):
        return {"status": "unavailable"}
    mean = float(np.mean(e))
    scale = float(np.mean(np.abs(actual)))
    pct = 100 * mean / scale if scale > 0 else None
    direction = "underpredicts" if pct is not None and pct > 5 else "overpredicts" if pct is not None and pct < -5 else "approximately unbiased"
    return {"status": "available", "mean_error": mean, "percentage_bias": pct,
            "cumulative_error": float(np.sum(e)), "overpredictions": int(np.sum(e < 0)),
            "underpredictions": int(np.sum(e > 0)), "exact": int(np.sum(e == 0)), "direction": direction,
            "business_impact": "Underprediction may cause plans to allocate too few resources for the measured outcome." if direction == "underpredicts" else
                               "Overprediction may cause plans to allocate too many resources for the measured outcome." if direction == "overpredicts" else
                               "No large directional planning bias detected in this holdout."}


def intervals(frame):
    result = {}
    for level in (80, 95):
        lower, upper = f"lower_{level}", f"upper_{level}"
        if not {"actual", lower, upper}.issubset(frame.columns):
            result[str(level)] = {"status": "unavailable", "reason": "Historical holdout intervals were not stored"}
            continue
        rows = frame[["actual", lower, upper]].dropna()
        if rows.empty:
            result[str(level)] = {"status": "unavailable", "reason": "No observed holdout interval pairs"}
            continue
        actual, lo, hi = (rows[col].to_numpy(dtype=float) for col in ("actual", lower, upper))
        valid = np.isfinite(actual) & np.isfinite(lo) & np.isfinite(hi) & (lo <= hi)
        if not valid.any():
            result[str(level)] = {"status": "unavailable", "reason": "Invalid interval bounds"}
            continue
        actual, lo, hi = actual[valid], lo[valid], hi[valid]
        inside = (actual >= lo) & (actual <= hi)
        alpha = 1 - level / 100
        score = (hi-lo) + 2/alpha * (lo-actual) * (actual < lo) + 2/alpha * (actual-hi) * (actual > hi)
        coverage = 100 * float(np.mean(inside))
        result[str(level)] = {"status": "available", "count": len(actual), "expected_coverage": level,
                              "coverage": coverage, "average_width": float(np.mean(hi-lo)),
                              "median_width": float(np.median(hi-lo)), "missing_intervals": int(len(frame)-len(rows)),
                              "invalid_intervals": int((~valid).sum()),
                              "below_lower": int((actual<lo).sum()), "above_upper": int((actual>hi).sum()),
                              "interval_score": float(np.mean(score)), "outside": int(np.sum(~inside)),
                              "warning": "undercoverage" if coverage < level - 10 else "overcoverage" if coverage > level + 10 else None}
    return result


def leakage(report, holdout, source_available, original=None):
    findings = []
    split = report.get("split_info") or {}
    if split.get("train_end") and split.get("holdout_start"):
        if split["train_end"] >= split["holdout_start"]:
            findings.append({"severity": "critical", "message": "Training period overlaps the holdout period."})
    else:
        findings.append({"severity": "unknown", "message": "Training boundary metadata is missing."})
    if "date" in holdout and holdout["date"].duplicated().any():
        findings.append({"severity": "critical", "message": "Duplicate holdout dates found."})
    if "date" in holdout and not holdout["date"].astype(str).is_monotonic_increasing:
        findings.append({"severity": "critical", "message": "Holdout dates are not chronological."})
    if original is not None and {"date", "actual"}.issubset(holdout.columns):
        stored = holdout[["date", "actual"]].copy()
        stored["date"] = pd.to_datetime(stored["date"], errors="coerce")
        source = original[["date", "actual"]].copy()
        source["date"] = pd.to_datetime(source["date"], errors="coerce")
        comparison = stored.merge(source, on="date", how="left", suffixes=("_stored", "_original"))
        available = comparison["actual_original"].notna() & comparison["actual_stored"].notna()
        matching_missing = comparison["actual_original"].isna() & comparison["actual_stored"].isna()
        if not (available | matching_missing).all():
            findings.append({"severity": "critical", "message": "Some stored holdout dates or targets do not match original observations."})
        magnitude = float(np.max(np.abs(comparison.loc[available, "actual_original"]))) if available.any() else 0
        tolerance = max(magnitude*1e-8, np.finfo(float).tiny)
        if available.any() and not np.allclose(comparison.loc[available, "actual_stored"], comparison.loc[available, "actual_original"], rtol=1e-5, atol=tolerance):
            findings.append({"severity": "critical", "message": "Stored holdout actuals differ from original observed targets."})
    note = report.get("evaluation_preprocessing", "")
    if source_available and "training dates only" in note:
        findings.append({"severity": "passed", "message": "Forecast report records training-only preprocessing for holdout scoring."})
    else:
        findings.append({"severity": "risk", "message": "Training-only preprocessing cannot be verified for this historical run."})
    findings.append({"severity": "unknown", "message": "Stored artifacts cannot prove all feature generation and fitted model operations were leakage-free."})
    status = "Confirmed leakage" if any(f["severity"] == "critical" for f in findings) else "Potential leakage risk" if any(f["severity"] == "risk" for f in findings) else "Insufficient evidence" if any(f["severity"] == "unknown" for f in findings) and not source_available else "Passed available checks"
    return {"status": status, "findings": findings}
