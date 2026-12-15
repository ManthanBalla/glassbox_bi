"""Versioned evaluation of an owned forecast handoff. No future actuals are inferred."""
import hashlib
import csv
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from metrics import calculate, describe
from diagnostics import residuals, bias, intervals, leakage
from model_registry import MODELS, SeasonalNaiveWrapper
from validation import profile, validation_plan, candidate_period
from policy import resolve as resolve_policy

VERSION = "evaluation-3.0"
WEIGHTS = {"accuracy": 25, "cross_validation": 20, "stability": 15, "residuals": 10,
           "intervals": 10, "baseline": 10, "bias": 5, "integrity": 5}


def safe(value):
    return None if value is None or not np.isfinite(value) else float(value)


def seasonal_period(frequency):
    return candidate_period(frequency)


def make_folds(size, horizon, count, mode, minimum=16):
    horizon = max(1, int(horizon))
    count = min(int(count), max(0, (size-minimum)//horizon))
    if count < 2:
        return []
    first = size - count*horizon
    width = first
    return [(0 if mode == "expanding" else max(0, first+i*horizon-width),
             first+i*horizon, first+(i+1)*horizon) for i in range(count)]


def cross_validate(source_path, date_column, target_column, model_name, frequency, config, recipe, training_end=None, forecast_horizon=None, model_configuration=None, regressors=None, progress=None):
    frequency = "h" if str(frequency).upper() in ("H", "HOURLY") else frequency
    if not source_path or not os.path.isfile(source_path):
        return {"status": "unavailable", "reason": "Original evaluation source is unavailable; cleaned values may contain future-fitted transformations"}
    spec = MODELS.get(model_name)
    if spec is None:
        return {"status": "unavailable", "reason": "No retraining adapter is registered for this model"}
    data = pd.read_csv(source_path)
    if date_column not in data or target_column not in data:
        return {"status": "unavailable", "reason": "Original source lacks the required date or target column"}
    data[date_column] = pd.to_datetime(data[date_column], errors="coerce")
    data[target_column] = pd.to_numeric(data[target_column], errors="coerce")
    if data[date_column].isna().any():
        return {"status": "unavailable", "reason": "Original source has invalid timestamps"}
    if training_end:
        try:
            boundary = pd.to_datetime(training_end)
        except (ValueError, TypeError):
            return {"status": "unavailable", "reason": "Forecast training boundary is invalid"}
        data = data[data[date_column] <= boundary]
    characteristics = profile(data, date_column, target_column, frequency)
    if any('timestamp' in reason.lower() or 'frequency' in reason.lower() for reason in characteristics.get('reasons', [])):
        return {"status": "unavailable", "reason": "Irregular or invalid date series needs a training-only alignment strategy", "characteristics": characteristics}
    if any('constant' in reason.lower() for reason in characteristics.get('reasons', [])):
        return {"status": "unavailable", "reason": "A constant training target does not support scaled model comparison", "characteristics": characteristics}
    fixed=model_configuration or {}
    minimum=spec.minimum_train
    if model_name=="LightGBM":
        minimum=max(50, int(fixed.get("seasonal_period",1))+12)
    if model_name=="LSTM":
        minimum=max(minimum,int(fixed.get("lookback",24))+12)
    plan = validation_plan(len(data), forecast_horizon, minimum,
                           (model_configuration or {}).get("seasonal_period", characteristics.get("detected_seasonal_period", 1)), config, spec.expensive)
    if plan["status"] != "available":
        return {**plan, "characteristics": characteristics}
    horizon = plan["horizon"]
    folds = make_folds(len(data), horizon, plan["folds"], config.get("window", "expanding"), plan["minimum_train"])
    if not folds:
        return {"status": "unavailable", "reason": "At least two chronological folds are required", "characteristics": characteristics}
    output = []
    for index, (start, split, end) in enumerate(folds, 1):
        if progress:
            progress.mkdir(parents=True,exist_ok=True)
            if (progress/".cancelled").exists():
                raise RuntimeError("Run cancelled")
            (progress/"progress.json").write_text(json.dumps({"stage":f"Fold {index} of {len(folds)}"}))
        train = data.iloc[start:split].copy()
        valid = data.iloc[split:end].copy()
        target = train[target_column].copy()
        if target.notna().sum() < minimum:
            output.append(dict(fold=index,status="failed",reason="Insufficient observed training values"))
            continue
        method = recipe.get("imputation_strategy")
        target = (target.ffill() if method == "forward_fill" else target.interpolate(method="linear")).ffill().bfill()
        if recipe.get("outlier_action") == "cap" and len(target) >= 10:
            if recipe.get("outlier_method") in ("modified_zscore","mad"):
                center=target.median()
                spread=(target-center).abs().median()
                lower,upper=center-3.5*spread/.6745,center+3.5*spread/.6745
            elif recipe.get("outlier_method") == "zscore":
                center, spread = target.mean(), target.std()
                lower, upper = center - 3*spread, center + 3*spread
            else:
                q1, q3 = target.quantile(.25), target.quantile(.75)
                lower, upper = q1 - 1.5*(q3-q1), q3 + 1.5*(q3-q1)
            if pd.notna(lower) and pd.notna(upper) and lower < upper:
                target = target.clip(lower, upper)
        if float(np.mean(np.abs(target))) == 0:
            output.append({"fold": index, "status": "failed", "reason": "Training target is all zero; scaled comparison is undefined"})
            continue
        actual = valid[target_column].to_numpy(dtype=float)
        if not np.isfinite(actual).any():
            output.append(dict(fold=index,status="failed",reason="No observed validation targets"))
            continue
        try:
            train[date_column] = pd.to_datetime(train[date_column])
            train[target_column] = target.to_numpy()
            fold_characteristics = profile(train, date_column, target_column, frequency, include_stationarity=False)
            m = int((model_configuration or {}).get("seasonal_period", fold_characteristics.get("detected_seasonal_period", 1)))
            selected = spec.factory()
            if model_name=="LSTM" and len(fixed)>1:
                if any(fixed.get(k)!=v for k,v in dict(framework="PyTorch",layers=1,optimizer="Adam",loss="MSE",scaling="training_series_standardization",device="cpu").items()):
                    raise ValueError("Unsupported saved network specification")
                selected=spec.factory(**{k:fixed[k] for k in ("lookback","hidden_size","epochs","batch_size","learning_rate")})
            if model_name=="LightGBM":
                if len(fixed)>1 and not fixed.get("features_engineered"):
                    raise ValueError("Missing saved feature order")
                if regressors is not None:
                    selected.external=regressors.loc[data[date_column].iloc[start:end]]
            baseline = SeasonalNaiveWrapper()
            if model_configuration and len(model_configuration) > 1:
                selected.fixed_configuration = model_configuration
            if model_configuration and len(model_configuration) > 1 and model_name not in ("LightGBM","LSTM","ETS (Exponential Smoothing)", "Seasonal Naive", "Theta", "Prophet", "ARIMA / SARIMA"):
                raise ValueError("Fixed configuration adapter not yet verified for this model; refusing automatic retuning")
            selected.fit(target, train[date_column], frequency, m)
            if model_name in ("LSTM","LightGBM"):
                for key,val in fixed.items():
                    if key!="seasonal_period" and selected.hyperparameters.get(key)!=val:
                        raise ValueError("Model configuration mismatch: "+key)
            baseline.fit(target, train[date_column], frequency, m)
            if model_configuration and selected.hyperparameters.get("seasonal_period", selected.hyperparameters.get("period", m)) != m:
                raise ValueError("Model configuration mismatch after fitting")
            pred = np.asarray(selected.predict(len(valid)), dtype=float)
            base_pred = np.asarray(baseline.predict(len(valid)), dtype=float)
            metrics = calculate(actual, pred, target, m)
            base_metrics = calculate(actual, base_pred, target, m)
            interval_result = {}
            for level in (.80, .95):
                try:
                    lo, hi = selected.predict_interval(len(valid), level)
                    interval_result[f"lower_{int(level*100)}"] = np.asarray(lo, dtype=float)
                    interval_result[f"upper_{int(level*100)}"] = np.asarray(hi, dtype=float)
                except (ValueError, RuntimeError, AttributeError):
                    pass
            output.append({"fold": index, "train_start": train[date_column].iloc[0].isoformat(),
                           "train_end": train[date_column].iloc[-1].isoformat(),
                           "validation_start": valid[date_column].iloc[0].isoformat(),
                           "validation_end": valid[date_column].iloc[-1].isoformat(),
                           "status": "ok", "train_observations": len(train), "validation_horizon": len(valid),
                           "model_configuration": selected.hyperparameters,
                           "observed_validation_targets": int(np.isfinite(actual).sum()),
                           "missing_validation_targets": int((~np.isfinite(actual)).sum()),
                           "metrics": metrics, "baseline_metrics": base_metrics,
                           "seasonal_period": m,
                           "normalized_rmse": safe(metrics["rmse"] / float(np.mean(np.abs(target)))) if metrics["rmse"] is not None and float(np.mean(np.abs(target))) > 0 else None,
                           "baseline_normalized_rmse": safe(base_metrics["rmse"] / float(np.mean(np.abs(target)))) if base_metrics["rmse"] is not None and float(np.mean(np.abs(target))) > 0 else None,
                           "interval_rows": [{"date": valid[date_column].iloc[i].isoformat(),
                                              "actual": safe(actual[i]), "predicted": safe(pred[i]), "baseline": safe(base_pred[i]), "lead": i+1,
                                              **{key: safe(values[i]) for key, values in interval_result.items()}}
                                             for i in range(len(valid)) if np.isfinite(actual[i])]})
        except (ValueError, RuntimeError, ImportError, TypeError,KeyError) as exc:
            output.append({"fold": index, "status": "failed", "reason": str(exc)[:200]})
    good = [fold for fold in output if fold.get("metrics", {}).get("rmse") is not None]
    if len(good) < 2:
        return {"status": "unavailable", "reason": "Fewer than two folds could be retrained successfully", "folds": output,
                "characteristics": characteristics, "plan": plan}
    values = np.array([fold["metrics"]["rmse"] for fold in good])
    maes = np.array([fold["metrics"]["mae"] for fold in good])
    baseline_values = np.array([fold["baseline_metrics"]["rmse"] for fold in good])
    normalized_values = np.array([fold["normalized_rmse"] for fold in good])
    baseline_normalized = np.array([fold["baseline_normalized_rmse"] for fold in good])
    pooled_rows = [row for fold in good for row in fold["interval_rows"]]
    pooled = calculate([r["actual"] for r in pooled_rows], [r["predicted"] for r in pooled_rows])
    pooled_base = calculate([r["actual"] for r in pooled_rows], [r["baseline"] for r in pooled_rows])
    horizon_metrics = {str(lead): calculate([r["actual"] for r in pooled_rows if r["lead"] == lead], [r["predicted"] for r in pooled_rows if r["lead"] == lead]) for lead in range(1, horizon+1)}
    return {"horizon_metrics": horizon_metrics, "pooled_metrics": pooled, "pooled_baseline_metrics": pooled_base,
            "evidence_limitation": "Historical validation reuses model-selection training history; not an untouched final test",
            "status": "available", "mode": config.get("window", "expanding"), "horizon": horizon,
            "plan": plan, "characteristics": characteristics,
            "folds": output, "mean_rmse": float(values.mean()), "std_rmse": float(values.std()),
            "mean_mae": float(maes.mean()), "std_mae": float(maes.std()),
            "mean_baseline_rmse": float(baseline_values.mean()),
            "mean_normalized_rmse": float(normalized_values.mean()),
            "std_normalized_rmse": float(normalized_values.std()),
            "mean_baseline_normalized_rmse": float(baseline_normalized.mean()),
            "std_baseline_normalized_rmse": float(baseline_normalized.std()),
            "best_fold": good[int(values.argmin())]["fold"], "worst_fold": good[int(values.argmax())]["fold"]}


def score(metrics, baseline, cv, residual, interval, forecast_bias, integrity, count, config):
    policy = resolve_policy(config)
    weights = config.get("weights") or WEIGHTS
    thresholds = config.get("thresholds") or {"high": 85, "good": 70, "moderate": 50}
    if set(weights) != set(WEIGHTS) or any(not isinstance(v, (int, float)) or v < 0 for v in weights.values()) or abs(sum(weights.values())-100) > .001:
        raise ValueError("Scoring weights must include all dimensions and total 100")
    base_rmse, rmse = baseline.get("rmse"), metrics.get("rmse")
    relative = rmse/base_rmse if rmse is not None and base_rmse is not None and base_rmse > 0 else (0 if rmse == 0 and base_rmse == 0 else float('inf') if rmse is not None and base_rmse == 0 else None)
    fold_baseline = cv.get("mean_baseline_rmse")
    cv_ratio = cv["mean_rmse"]/fold_baseline if cv.get("status") == "available" and fold_baseline and fold_baseline > 0 else (0 if cv.get("mean_rmse") == 0 and fold_baseline == 0 else float('inf') if cv.get("mean_rmse") is not None and fold_baseline == 0 else None)
    variation = cv.get("std_normalized_rmse")/cv["mean_normalized_rmse"] if cv.get("status") == "available" and cv.get("mean_normalized_rmse") else None
    baseline_variation = cv.get("std_baseline_normalized_rmse")/cv["mean_baseline_normalized_rmse"] if cv.get("status") == "available" and cv.get("mean_baseline_normalized_rmse") else None
    interval_level = "80" if interval.get("80", {}).get("status") == "available" else "95" if interval.get("95", {}).get("status") == "available" else None
    coverage = interval.get(interval_level, {}).get("coverage") if interval_level else None
    coverage_count = interval.get(interval_level, {}).get("count", 0) if interval_level else 0
    wape = metrics.get("wape")
    components = {
        "accuracy": max(0, min(100, 100*(1-wape/(2*policy["acceptable_error_percent"])))) if wape is not None and policy["acceptable_error_percent"] > 0 else
                    max(0, min(100, 100*(1-relative/2))) if relative is not None else None,
        "cross_validation": max(0, min(100, 100*(1-cv_ratio/2))) if cv_ratio is not None else None,
        "stability": max(0, 100*(1-max(0, variation-(baseline_variation or 0)))) if variation is not None else None,
        "residuals": (40 if residual["ljung_box"]["pattern_warning"] else 80) if residual.get("ljung_box") else None,
        "intervals": max(0, 100-2*abs(coverage-int(interval_level))) if coverage is not None and coverage_count >= 10 else None,
        "baseline": max(0, min(100, 50+50*(1-relative))) if relative is not None else None,
        "bias": max(0, 100-50*abs(forecast_bias["percentage_bias"])/policy["maximum_bias_percent"]) if forecast_bias.get("percentage_bias") is not None and policy["maximum_bias_percent"] > 0 else None,
        "integrity": 0 if integrity["status"] == "Confirmed leakage" else 40 if integrity["status"] == "Potential leakage risk" else 80 if integrity["status"] == "Passed available checks" else None,
    }
    completeness = sum(weights[key] for key, value in components.items() if value is not None)
    explanations = {
        "accuracy": "100 × (1 − holdout WAPE / (2 × policy acceptable error)); baseline-relative RMSE fallback",
        "cross_validation": "100 × (1 − mean fold RMSE / (2 × mean baseline RMSE on identical folds))",
        "stability": "100 × (1 − excess normalized fold variation over baseline variation)",
        "residuals": "80 if Ljung-Box detects no pattern; 40 if it detects autocorrelation",
        "intervals": "100 − 2 × coverage gap; requires at least 10 historical interval observations",
        "baseline": "50 + 50 × (1 − selected RMSE / baseline RMSE), clipped to 0–100",
        "bias": "100 − 50 × absolute percentage bias / policy maximum bias",
        "integrity": "80 for passed available checks; 50 for potential risk; 0 for confirmed leakage",
    }
    breakdown = {key: {"weight": weights[key], "score": safe(value),
                       "contribution": safe(value*weights[key]/100) if value is not None else 0,
                       "reason": "Evidence unavailable" if value is None else explanations[key]}
                 for key, value in components.items()}
    # Missing dimensions contribute zero, never a normalized uplift.
    total = round(sum(item["contribution"] for item in breakdown.values()), 1)
    minimum = policy["minimum_evidence"]
    justified = count >= 3 and completeness >= minimum and metrics.get("rmse") is not None
    return {"methodology": VERSION, "score": total if justified else None,
            "category": ("High reliability" if total >= thresholds["high"] else "Good reliability" if total >= thresholds["good"] else
                         "Moderate reliability" if total >= thresholds["moderate"] else "Low reliability") if justified else "Insufficient evidence",
            "evidence_completeness": completeness, "minimum_evidence": minimum,
            "policy": policy,
            "category_thresholds": thresholds,
            "components": breakdown, "missing": [key for key, value in components.items() if value is None],
            "quality_gates": {"confirmed_leakage": integrity["status"] == "Confirmed leakage",
                              "minimum_observations": count >= 3, "minimum_completeness": completeness >= minimum},
            "note": "Engineering quality index, not a statistical probability or confidence level."}


def assess_stability(cv, policy):
    if cv.get("status") != "available":
        return {"status": "Insufficient evidence", "reason": "At least two successful chronological folds are required"}
    mean = cv.get("mean_rmse", cv.get("mean_normalized_rmse"))
    std = cv.get("std_rmse", cv.get("std_normalized_rmse"))
    variation = std/mean if mean else 0.0
    base_mean = cv.get("mean_baseline_normalized_rmse")
    baseline_variation = cv["std_baseline_normalized_rmse"]/base_mean if base_mean else 0.0
    folds = [fold for fold in cv["folds"] if fold.get("normalized_rmse") is not None]
    worst = max(fold["normalized_rmse"] for fold in folds)
    trend = float(np.polyfit(np.arange(len(folds)), [fold["normalized_rmse"] for fold in folds], 1)[0])
    characteristics = cv.get("characteristics") or {}
    difficult = baseline_variation >= variation * .8 or (characteristics.get("volatility") or 0) >= 1 or (characteristics.get("structural_change_strength") or 0) >= 1.5
    limit = policy["maximum_stability_variation"]
    if variation <= limit and worst <= max(2*mean, 1e-12):
        status = "Stable"
    elif variation > 2*limit and not difficult:
        status = "Unstable"
    else:
        status = "Moderately stable"
    reason = "Variability is also present in the baseline or source series; retraining alone may not remove it" if difficult and variation > limit else "Normalized fold errors and worst-case error support this classification"
    return {"status": status, "reason": reason, "normalized_error_variation": variation,
            "variation_formula": "population standard deviation of fold RMSE / mean fold RMSE",
            "mean_fold_error": mean, "std_fold_error": std, "threshold": policy["maximum_stability_variation"],
            "threshold_passed": variation <= policy["maximum_stability_variation"],
            "baseline_normalized_variation": baseline_variation, "worst_normalized_rmse": worst,
            "normalized_rmse_trend_slope": trend, "dataset_difficulty": difficult,
            "volatility": characteristics.get("volatility"),
            "structural_change_strength": characteristics.get("structural_change_strength"),
            "successful_folds": len(folds), "folds_beating_baseline": sum(
                fold["metrics"]["rmse"] < fold["baseline_metrics"]["rmse"] for fold in folds),
            "ranking_consistency": "unavailable: other candidate models were not retrained in every fold"}


def decide(scoring, metrics, baseline, cv, bias_result, integrity, residual,
           stability=None, interval=None, characteristics=None, config=None, model_name=None):
    policy = resolve_policy(config or {})
    stability = stability or {"status": "Insufficient evidence"}
    interval = interval or {}
    characteristics = characteristics or {}
    reasons, strengths, weaknesses, recommendations = [], [], [], []
    def recommend(action, reason, evidence, purpose):
        recommendations.append({"action": action, "reason": reason, "evidence": evidence, "expected_purpose": purpose})
    holdout_improvement = (100*(baseline["rmse"]-metrics["rmse"])/baseline["rmse"]
                           if baseline.get("rmse") and metrics.get("rmse") is not None else None)
    fold_improvement = (100*(cv["mean_baseline_rmse"]-cv["mean_rmse"])/cv["mean_baseline_rmse"]
                        if cv.get("status") == "available" and cv.get("mean_baseline_rmse") else None)
    critical = [finding["message"] for finding in integrity.get("findings", []) if finding["severity"] == "critical"]
    if integrity["status"] == "Confirmed leakage":
        status = "REJECT"
        reasons.append("A critical validation integrity check failed")
        recommend("Rebuild the forecast with verified chronological splitting and training-only transformations",
                  "Confirmed data integrity failure", critical, "Remove invalid validation evidence")
    elif scoring["score"] is None or cv.get("status") != "available":
        status = "INSUFFICIENT EVIDENCE"
        reasons.append("The available observations or chronological validation do not justify a reliability decision")
        recommend("Obtain more observed history or a leakage-safe original evaluation source",
                  "Cross-validation or required evidence is unavailable", cv.get("reason") or scoring.get("missing"),
                  "Enable reproducible validation before downstream use")
    else:
        correctable = False
        caution = False
        if model_name != "Seasonal Naive" and holdout_improvement is not None and fold_improvement is not None and \
                holdout_improvement < policy["minimum_baseline_improvement_percent"] and fold_improvement < policy["minimum_baseline_improvement_percent"]:
            correctable = True
            weaknesses.append("Selected model underperforms the same-period baseline on holdout and validation folds")
            recommend("Compare alternative models and tune the selected model", "Consistent baseline underperformance",
                      {"holdout_improvement_percent": holdout_improvement, "fold_improvement_percent": fold_improvement},
                      "Reduce error without assuming extra complexity helps")
        elif holdout_improvement is not None and holdout_improvement > 0:
            strengths.append("Selected model improves on the holdout baseline")
        percent_bias = bias_result.get("percentage_bias")
        if percent_bias is not None and abs(percent_bias) > policy["maximum_bias_percent"]:
            correctable = True
            weaknesses.append("Directional bias exceeds the configured limit")
            recommend("Investigate bias correction and recent target changes", "Observed forecast bias",
                      {"percentage_bias": percent_bias, "limit": policy["maximum_bias_percent"]},
                      "Reduce systematic overprediction or underprediction")
        if stability["status"] == "Unstable":
            correctable = True
            weaknesses.append("Selected model varies more than the baseline across validation periods")
            recommend("Inspect regime changes, training windows, and model settings", "Model-specific instability",
                      {"normalized_variation": stability.get("normalized_error_variation"),
                       "baseline_variation": stability.get("baseline_normalized_variation")},
                      "Improve consistency across validation periods")
        elif stability["status"] == "Moderately stable":
            caution = True
            weaknesses.append("Forecast error varies across validation periods")
            if stability.get("dataset_difficulty"):
                recommend("Investigate structural changes or add representative history", "Variation also affects the baseline or source series",
                          {"baseline_variation": stability.get("baseline_normalized_variation"),
                           "structural_change_strength": stability.get("structural_change_strength")},
                          "Understand changing conditions before choosing a model change")
        wape = metrics.get("wape")
        if wape is not None and wape > policy["acceptable_error_percent"]:
            caution = True
            weaknesses.append("Holdout error exceeds the configured acceptable error")
            recommend("Review the error tolerance and validation periods", "Holdout WAPE exceeds policy",
                      {"wape": wape, "limit": policy["acceptable_error_percent"]},
                      "Determine whether forecasts are fit for the intended decision")
        for level in (80, 95):
            item = interval.get(str(level), {})
            minimum = policy[f"minimum_coverage_{level}"]
            if item.get("status") == "available" and item.get("count", 0) >= 10 and item["coverage"] < minimum:
                caution = True
                weaknesses.append(f"{level}% interval undercovers observed validation values")
                recommend("Recalibrate historical prediction intervals", "Coverage below policy",
                          {"level": level, "coverage": item["coverage"], "minimum": minimum},
                          "Improve uncertainty communication")
        if characteristics.get("intermittent"):
            caution = True
            reasons.append("Zero-heavy outcomes make percentage errors and intervals harder to interpret")
        if integrity["status"] != "Passed available checks":
            caution = True
            reasons.append("Some leakage checks remain unverified")
        if residual.get("ljung_box") and residual["ljung_box"].get("pattern_warning"):
            caution = True
            recommend("Inspect remaining temporal patterns or seasonality", "Residual autocorrelation detected",
                      residual["ljung_box"], "Find structure the current model misses")
        threshold = (scoring["category_thresholds"]["high"] if policy["risk_tolerance"] == "conservative" else
                     scoring["category_thresholds"]["moderate"] if policy["risk_tolerance"] == "flexible" else
                     scoring["category_thresholds"]["good"])
        if correctable:
            status = "RETRAIN"
        elif caution or scoring["score"] < threshold:
            status = "ACCEPT WITH CAUTION"
        else:
            status = "ACCEPT"
            strengths.append("Chronological validation and available integrity checks meet the configured policy")
        reasons.extend(weaknesses)
        if status == "ACCEPT WITH CAUTION" and not reasons:
            reasons.append("Available evidence supports limited use under the configured risk tolerance")
        if status == "ACCEPT":
            reasons.append("The forecast meets the configured quality requirements")
    actions = [item["action"] for item in recommendations]
    return {"status": status, "reasons": reasons, "strengths": strengths, "weaknesses": weaknesses,
            "actions": actions, "recommendations": recommendations,
            "downstream_suitable": status in ("ACCEPT", "ACCEPT WITH CAUTION"),
            "supporting_metrics": {"holdout_rmse": metrics.get("rmse"), "baseline_rmse": baseline.get("rmse"),
                                   "holdout_wape": metrics.get("wape"), "baseline_improvement_percent": holdout_improvement,
                                   "cross_validation_mean_rmse": cv.get("mean_rmse"),
                                   "fold_improvement_percent": fold_improvement,
                                   "percentage_bias": bias_result.get("percentage_bias")},
            "critical_warnings": critical,
            "usage_limitations": [] if status == "ACCEPT" else ["Review the reported limits before consequential decisions"]}


def evaluate(request, *, child=False):
    forecast_dir = Path(request["forecast_dir"])
    output_dir = Path(request["output_dir"])
    report_path, holdout_path = forecast_dir/"report.json", forecast_dir/"holdout_predictions.csv"
    if not report_path.is_file() or not holdout_path.is_file():
        raise ValueError("Forecast report or holdout predictions are unavailable")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("job_id") and str(report["job_id"]) != str(request["forecast_run_id"]):
        raise ValueError("Forecast artifact identity mismatch")
    from agents.lineage import verify,sha
    source=request.get("evaluation_source_path")
    verify(report,forecast_dir,processed=Path(source).parent if source else None)
    holdout = pd.read_csv(holdout_path)
    winner = report.get("winner_model") or request.get("winner_model")
    model_spec = MODELS.get(winner)
    column = model_spec.column if model_spec else None
    if not column or column not in holdout or "actual" not in holdout:
        raise ValueError("Winning model predictions or observed holdout values are missing")
    config = request.get("config") or {}
    source = request.get("evaluation_source_path")
    source_available = bool(source and os.path.isfile(source))
    m = int(report.get("seasonal_period") or seasonal_period(report.get("frequency")))
    train = None
    if source_available:
        original = pd.read_csv(source)
        target = report.get("target_column")
        if target in original:
            train_count = int(report.get("train_observations") or 0)
            if train_count:
                train = pd.to_numeric(original[target], errors="coerce").iloc[:train_count].to_numpy()
    actual = pd.to_numeric(holdout["actual"], errors="coerce").to_numpy(dtype=float)
    predicted = pd.to_numeric(holdout[column], errors="coerce").to_numpy(dtype=float)
    metrics = calculate(actual, predicted, train, m)
    base_pred = pd.to_numeric(holdout["seasonal_naive"], errors="coerce").to_numpy(dtype=float) if "seasonal_naive" in holdout else None
    baseline = calculate(actual, base_pred, train, m) if base_pred is not None else {}
    regressors=None
    if winner=="LightGBM" and report.get("external_features",{}).get("used_columns"):
        regressors=pd.read_csv(forecast_dir/"regressors.csv",index_col=0,parse_dates=True)
    cv = cross_validate(source, report.get("date_column"), report.get("target_column"), winner,
                        report.get("frequency"), config, request.get("preprocessing_recipe") or {},
                        (report.get("split_info") or {}).get("train_end"), report.get("horizon"),
                        {**(report.get("forecast_configuration", {}).get("model_metadata", {}).get("hyperparameters") or {}), "seasonal_period": m},regressors,output_dir)
    matched = np.isfinite(actual) & np.isfinite(predicted)
    dates = holdout["date"].astype(str).to_numpy()[matched] if "date" in holdout else np.arange(len(actual))[matched]
    residual = residuals(actual[matched], predicted[matched], dates, m)
    bias_result = bias(actual[matched], predicted[matched])
    interval_rows = [row for fold in cv.get("folds", []) for row in fold.get("interval_rows", [])]
    interval_result = intervals(pd.DataFrame(interval_rows))
    interval_result["historical_points"] = interval_rows
    original_holdout = None
    if source_available:
        original_frame = pd.read_csv(source)
        if {report.get("date_column"), report.get("target_column")}.issubset(original_frame.columns):
            original_holdout = original_frame[[report["date_column"], report["target_column"]]].rename(
                columns={report["date_column"]: "date", report["target_column"]: "actual"})
            original_holdout["date"] = pd.to_datetime(original_holdout["date"], errors="coerce")
            original_holdout["actual"] = pd.to_numeric(original_holdout["actual"], errors="coerce")
    integrity = leakage(report, holdout, source_available, original_holdout)
    if not report.get("forecast_configuration", {}).get("model_metadata", {}).get("hyperparameters"):
        integrity["findings"].append({"severity": "unknown", "message": "Legacy artifact lacks complete fixed model specification; reconstruction is provisional"})
        if integrity["status"] != "Confirmed leakage":
            integrity["status"] = "Potential leakage risk"
    stability = assess_stability(cv, resolve_policy(config))
    fit = {"status": "Insufficient evidence", "reason": "Comparable training error is not stored"}
    scoring = score(metrics, baseline, cv, residual, interval_result, bias_result, integrity, metrics.get("count") or 0, config)
    characteristics = cv.get("characteristics") or {"status": "unavailable", "reasons": ["Original training source unavailable"]}
    decision = decide(scoring, metrics, baseline, cv, bias_result, integrity, residual,
                      stability, interval_result, characteristics, config, winner)
    requirements = []
    saved_hyperparameters = report.get("forecast_configuration", {}).get("model_metadata", {}).get("hyperparameters")
    requirements.append({"name": "fixed_model_specification", "value": bool(saved_hyperparameters), "threshold": True, "status": "passed" if saved_hyperparameters else "unavailable"})
    policy = resolve_policy(config)
    def requirement(name, value, limit, lower=True):
        requirements.append({"name": name, "value": value, "threshold": limit,
                             "status": "unavailable" if value is None else "passed" if (value <= limit if lower else value >= limit) else "failed"})
    pooled_model = cv.get("pooled_metrics", {}).get("rmse")
    pooled_base = cv.get("pooled_baseline_metrics", {}).get("rmse")
    requirement("pooled_baseline_improvement", 100*(pooled_base-pooled_model)/pooled_base if pooled_base and pooled_model is not None else None, policy["minimum_baseline_improvement_percent"], False)
    required_horizon=report.get("horizon")
    lead_count=sum(row["lead"]==required_horizon for row in interval_rows)
    requirements.append({"name":"deployment_horizon_evidence","value":cv.get("horizon"),"threshold":required_horizon,
                         "observed_folds_at_horizon":lead_count,"status":"passed" if lead_count>=2 else "unavailable"})
    requirement("holdout_wape", metrics.get("wape"), policy["acceptable_error_percent"])
    requirement("absolute_bias", abs(bias_result["percentage_bias"]) if bias_result.get("percentage_bias") is not None else None, policy["maximum_bias_percent"])
    requirement("fold_variation", stability.get("normalized_error_variation"), policy["maximum_stability_variation"])
    requirement("evidence_completeness", scoring["evidence_completeness"], policy["minimum_evidence"], False)
    for level in (80, 95):
        requirement(f"coverage_{level}", interval_result.get(str(level), {}).get("coverage"), policy[f"minimum_coverage_{level}"], False)
    if integrity["status"] == "Confirmed leakage":
        decision["status"] = "REJECT"
    elif any(r["status"] == "unavailable" for r in requirements) or cv.get("status") != "available":
        decision["status"] = "INSUFFICIENT EVIDENCE"
    elif any(r["status"] == "failed" for r in requirements):
        decision["status"] = "REJECT"
    scoring["provisional"] = any(r["status"] == "unavailable" for r in requirements)
    scoring["note"] += " Provisional when required evidence is unavailable; never overrides decision gates."
    decision["requirements"] = requirements
    decision["downstream_suitable"] = decision["status"] in ("ACCEPT", "ACCEPT WITH CAUTION")
    if not decision["downstream_suitable"]:
        decision["reasons"]=[r for r in decision["reasons"] if r not in ("The forecast meets the configured quality requirements","Available evidence supports limited use under the configured risk tolerance")]
        decision["usage_limitations"]=["Historical review only. Do not use this forecast for operational decisions."]
        if required_horizon and lead_count<2:
            decision["reasons"].append(f"Only {lead_count} validation folds have observed outcomes at lead {required_horizon}. At least two required.")
    decision["reasons"].extend(f"{r['name']}: {r['status']}" for r in requirements if r["status"] != "passed")
    specification = {"model": winner, "seasonal_period": m, "hyperparameters": report.get("forecast_configuration", {}).get("model_metadata", {}).get("hyperparameters", {})}
    fingerprint = hashlib.sha256(json.dumps(specification, sort_keys=True).encode()).hexdigest()
    comparison = {"selected": metrics, "baseline": baseline,
                  "absolute_rmse_improvement": baseline.get("rmse")-metrics["rmse"] if baseline.get("rmse") is not None and metrics.get("rmse") is not None else None,
                  "percent_rmse_improvement": 100*(baseline["rmse"]-metrics["rmse"])/baseline["rmse"] if baseline.get("rmse") and metrics.get("rmse") is not None else None}
    future_path = forecast_dir/"forecast.csv"
    try:
        future_points = pd.read_csv(future_path).replace({np.nan: None}).to_dict(orient="records") if future_path.is_file() else []
    except (OSError, ValueError, pd.errors.ParserError):
        future_points = []
    result = {"forecast_sha256":sha(report_path),"lineage":report.get("lineage"),"evaluation_run_id":output_dir.name,"model_specification": specification, "model_specification_fingerprint": fingerprint,
              "evidence_scope": "Historical reuse; no untouched independent final test",
              "requested_validation_settings": config, "effective_validation_settings": cv.get("plan"),
              "unsupported_capabilities": ["hierarchical reconciliation", "independent verification of future feature availability"],
              "version": VERSION, "forecast_run_id": request["forecast_run_id"], "selected_model": winner,
              "dataset_id": request["dataset_id"], "forecast_report": {"split_info": report.get("split_info"),
              "seasonal_period": m, "frequency": report.get("frequency"), "warnings": report.get("warnings", []),
              "leaderboard": report.get("model_leaderboard", []), "preprocessing_contract": report.get("preprocessing_contract", {})},
              "metrics": describe(metrics, baseline), "raw_metrics": metrics, "baseline": comparison,
              "data_quality": {"readiness_score": request.get("readiness_score"), "quality_score": request.get("quality_score")},
              "data_characteristics": characteristics,
              "cross_validation": cv, "residuals": residual, "bias": bias_result, "intervals": interval_result,
              "leakage": integrity, "stability": stability, "fit_diagnostic": fit,
              "reliability": scoring, "decision": decision,
              "handoff": {"version": 1, "business_intelligence": {"decision": decision["status"],
              "reliability_score": scoring["score"], "forecast_run_id": request["forecast_run_id"],
              "bias": bias_result, "usage_limitations": decision["usage_limitations"],
              "requirements": requirements, "model_specification_fingerprint": fingerprint,
              "historical_descriptive_bi_permitted": True, "validation_evidence": cv,
              "future_forecast": future_points if decision["downstream_suitable"] else [],
              "uncertainty": interval_result},
              "explainable_ai": {"metrics": metrics, "reliability": scoring, "diagnostics": integrity,
              "decision_reasons": decision["reasons"]}}}
    if not child:
        from agents.lineage import child_runs
        result["group_evaluations"]=[]
        for item,path,dest in child_runs(report,forecast_dir,output_dir):
            sub=evaluate(dict(request,forecast_dir=str(path),output_dir=str(dest),
                forecast_run_id=report["job_id"]+"-"+item["id"],winner_model=item["model"],
                evaluation_source_path=str(path/"evaluation_source.csv"),
                readiness_score=None,quality_score=None), child=True)
            result["group_evaluations"].append(dict(id=item["id"],key=item["key"],model=item["model"],
                decision=sub["decision"],metrics=sub["raw_metrics"],validation=sub["effective_validation_settings"],
                report_sha256=sha(dest/"evaluation_report.json")))
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir/"evaluation_report.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    (output_dir/"reliability_breakdown.json").write_text(json.dumps(scoring, indent=2), encoding="utf-8")
    (output_dir/"diagnostics.json").write_text(json.dumps({"residuals": residual, "bias": bias_result, "leakage": integrity, "intervals": interval_result}, indent=2), encoding="utf-8")
    (output_dir/"recommendations.json").write_text(json.dumps(decision, indent=2), encoding="utf-8")
    pd.DataFrame([{**{"metric": key}, **value} for key, value in result["metrics"].items()]).to_csv(output_dir/"evaluation_metrics.csv", index=False)
    pd.DataFrame([{key: value for key, value in fold.items() if key != "interval_rows" and not isinstance(value, dict)} |
                  {"rmse": fold.get("metrics", {}).get("rmse"), "baseline_rmse": fold.get("baseline_metrics", {}).get("rmse")}
                  for fold in cv.get("folds", [])]).to_csv(output_dir/"cross_validation_results.csv", index=False)
    pd.DataFrame(residual.get("points", [])).to_csv(output_dir/"residuals.csv", index=False)
    (output_dir/"evaluation_report.txt").write_text(
        f"GlassBox-BI Evaluation {VERSION}\nForecast: {request['forecast_run_id']}\nModel: {winner}\n"
        f"Decision: {decision['status']}\nReliability index: {scoring['score']}\n"
        f"Evidence completeness: {scoring['evidence_completeness']}%\n"
        + "\n".join(decision["reasons"] + decision["actions"]), encoding="utf-8")
    return result
