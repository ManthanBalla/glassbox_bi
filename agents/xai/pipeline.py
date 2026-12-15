"""Evidence-based explanations of existing GlassBox forecast and evaluation runs.

The service never trains a model or interprets a feature attribution as causation.
"""
import hashlib
import time
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

VERSION = "xai-2.0"
MODELS = {
    "Seasonal Naive", "ETS (Exponential Smoothing)", "ARIMA / SARIMA",
    "Prophet", "LightGBM", "Theta", "LSTM",
}
ROOT = Path(__file__).resolve().parents[2]


def read_json(path):
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def finite_number(value):
    try:
        result = float(value)
        return result if np.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def method(name, applicable, available, reason, selected=False, succeeded=False, result=None):
    return {"name": name, "applicable": applicable, "available": available,
            "selected": selected, "succeeded": succeeded, "reason": reason,
            "result": result, "limitations": [] if succeeded else [reason]}


def native_explanation(model, metadata, forecast, history):
    params = metadata.get("hyperparameters") or {}
    period = max(1, int(metadata.get("seasonal_period") or forecast.get("seasonal_period") or 1))
    common = {"model": model, "parameters": params, "model_input": "One historical target series; no external regressors are passed to the forecasting pipeline."}
    if model == "Seasonal Naive":
        rows = []
        differences = []
        for step in range(len(forecast.get("points", []))):
            if len(history) < period:
                break
            source = history.iloc[-period + step % period]
            point = forecast["points"][step]
            observed_forecast = finite_number(point.get("forecast"))
            if observed_forecast is not None:
                differences.append(abs(float(source["value"]) - observed_forecast))
            rows.append({"forecast_date": point.get("date"), "reference_date": str(source["date"]),
                         "reference_value": finite_number(source["value"]), "forecast": observed_forecast})
        tolerance = 1e-9 * max(1.0, max((abs(float(x["value"])) for _, x in history.tail(period).iterrows()), default=1.0))
        reproduced = bool(rows and len(differences) == len(rows) and max(differences) <= tolerance)
        return {**common, "construction": f"Repeats the most recent {period}-observation cycle.",
                "seasonal_period": period, "references": rows,
                "reproduction": {"passed": reproduced, "max_absolute_error": max(differences) if differences else None,
                                 "tolerance": tolerance},
                "limitations": ["A changed seasonal pattern will not be anticipated."] + ([] if reproduced else ["Reference values did not reproduce the exported forecast; references require investigation."])}
    descriptions = {
        "ETS (Exponential Smoothing)": "Fitted exponential smoothing level, trend and seasonal terms, as configured in the saved hyperparameters.",
        "ARIMA / SARIMA": "Autoregressive, differencing and moving-average orders are listed; coefficients are not exact forecast contributions.",
        "Prophet": "Trend and configured seasonal components influence the fitted forecast. Component values are not exported by this run.",
        "LightGBM": "Recursive predictions use engineered target lags, rolling statistics and calendar fields. Feature attribution requires a verified recursive inference wrapper.",
        "Theta": "The saved Theta configuration describes trend and smoothing; exact theta-line components are not exported.",
        "LSTM": "The saved network uses a historical target sequence. Internal activations alone do not establish human-interpretable reasoning.",
    }
    return {**common, "construction": descriptions[model], "references": [],
            "limitations": ["Exact fitted component or local contribution values are unavailable from the exported evidence."]}


def fitted_evidence(model, model_dir, points, artifact_name="model.joblib"):
    trusted_root = (ROOT / "models").resolve()
    file = (model_dir / artifact_name).resolve()
    if not file.is_relative_to(trusted_root) or not file.is_file() or len(points)>365:
        return None
    if model not in {"Seasonal Naive", "Prophet", "ETS (Exponential Smoothing)", "ARIMA / SARIMA", "Theta"}:
        return None
    try:
        forecasting_path = str(ROOT / "agents" / "forecasting")
        if forecasting_path not in sys.path:
            sys.path.append(forecasting_path)
        from fitted import explain_artifact
        return explain_artifact(model, file, points)
    except (ImportError, OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError) as exc:
        return {"reproduction": {"passed": False}, "failure": str(exc)[:300]}


def tree_diagnostics(*args):
    from sensitivity import diagnostics
    try:
        return diagnostics(*args)
    except (ImportError,TypeError,ValueError,KeyError,RuntimeError) as exc:
        return {"sensitivity_unavailable":str(exc)[:180]}


def lightgbm_evidence(model_dir, metadata, history, points, artifact_name="model.joblib", actual=None):
    """Replay the production recursive feature procedure before exposing tree attributions."""
    trusted_root = (ROOT / "models").resolve()
    file = (model_dir / artifact_name).resolve()
    if not file.is_relative_to(trusted_root) or not file.is_file() or not points or len(points) > 365:
        return None
    try:
        import joblib
        from lightgbm import LGBMRegressor
        reg = joblib.load(file)
        if type(reg) is not LGBMRegressor:
            return None
        names = metadata.get("features") or []
        if not names or list(reg.feature_name_) != names:
            return None
        y = history.value.astype(float).tolist()
        m = max(1, int(metadata.get("seasonal_period") or 1))
        if len(y) < max(3, m):
            return None
        rows = []
        max_replay_error = 0.0
        max_additivity_error = 0.0
        tolerance = 1e-9 * max(1.0, max(abs(float(p["forecast"])) for p in points))
        for step, point in enumerate(points):
            dt = pd.Timestamp(point["date"])
            feats = {"lag_1": y[-1], "lag_2": y[-2], "lag_3": y[-3], "lag_m": y[-m],
                     "roll_mean_3": float(np.mean(y[-3:])), "roll_std_3": float(np.std(y[-3:])),
                     "time_index": float(len(y)), "month": float(dt.month), "quarter": float(dt.quarter),
                     "dayofweek": float(dt.day_of_week), "is_month_end": 1.0 if dt.is_month_end else 0.0}
            schedule=metadata.get("feature_contract",{}).get("future",[])
            if schedule:
                feats.update(schedule[step])
            row = pd.DataFrame([feats])[names]
            prediction = float(reg.predict(row)[0])
            exported = float(point["forecast"])
            contributions = np.asarray(reg.predict(row, pred_contrib=True), dtype=float).reshape(-1)
            if len(contributions) != len(names) + 1 or not np.isfinite(contributions).all():
                return None
            max_replay_error = max(max_replay_error, abs(prediction - exported))
            max_additivity_error = max(max_additivity_error, abs(float(np.sum(contributions)) - prediction))
            rows.append({"date": point["date"], "horizon_step": step + 1, "prediction": prediction,
                         "bias": float(contributions[-1]),
                         "contributions": [{"feature": name, "feature_value": float(feats[name]),
                                            "shap_value": float(contributions[index])} for index, name in enumerate(names)]})
            y.append(prediction)
        if max_replay_error > tolerance or max_additivity_error > tolerance:
            return {"reproduction": {"passed": False, "max_absolute_error": max_replay_error,
                                      "max_additivity_error": max_additivity_error, "tolerance": tolerance}}
        aggregate = [{"feature": name, "mean_absolute_contribution_across_future_horizons":
                      float(np.mean([abs(row["contributions"][index]["shap_value"]) for row in rows]))}
                     for index, name in enumerate(names)]
        aggregate.sort(key=lambda item: item["mean_absolute_contribution_across_future_horizons"], reverse=True)
        # LIME-style local surrogate on genuine contiguous historical windows.
        # All lag/rolling features are rebuilt together; no independent lag shuffling.
        from sklearn.linear_model import Ridge
        original_y = history.value.to_numpy(dtype=float)
        candidates = []
        for end in range(max(3,m), len(original_y)+1):
            buffer = original_y[:end]
            dt = pd.Timestamp(points[0]['date'])
            item = {"lag_1":buffer[-1], "lag_2":buffer[-2], "lag_3":buffer[-3], "lag_m":buffer[-m],
                "roll_mean_3":float(np.mean(buffer[-3:])), "roll_std_3":float(np.std(buffer[-3:])),
                "time_index":float(len(original_y)), "month":float(dt.month), "quarter":float(dt.quarter),
                "dayofweek":float(dt.day_of_week), "is_month_end":float(dt.is_month_end)}
            if schedule:
                item.update(schedule[0])
            candidates.append([item[name] for name in names])
        sample = np.asarray(candidates[-256:], dtype=float)
        lime = {"status":"insufficient_evidence", "reason":"At least 20 genuine historical windows required"}
        if len(sample)>=20:
            center=sample[-1]; scale=sample.std(axis=0); scale[scale==0]=1
            normalized=(sample-center)/scale
            weights=np.exp(-np.mean(normalized**2,axis=1)/2)
            outputs=np.asarray(reg.predict(pd.DataFrame(sample,columns=names)))
            split=max(10,int(.8*len(sample)))
            surrogate=Ridge(alpha=1.).fit(normalized[:split],outputs[:split],sample_weight=weights[:split])
            test=surrogate.predict(normalized[split:]); truth=outputs[split:]
            denom=float(np.sum((truth-truth.mean())**2))
            lime={"status":"approximate", "method":"LIME-style kernel-weighted local Ridge surrogate",
                "sampling":"last up to 256 contiguous real history windows; future calendar and time index fixed",
                "sample_count":len(sample), "heldout_count":len(truth), "random_seed":None,
                "fidelity_r2":float(1-np.sum((test-truth)**2)/denom) if denom>0 else None,
                "local_prediction":float(surrogate.predict(np.zeros((1,len(names))))[0]),
                "original_prediction":rows[0]['prediction'],
                "weights":[{"feature":name,"coefficient_per_standard_deviation":float(value)} for name,value in zip(names,surrogate.coef_)],
                "limitations":["Approximate first-step explanation only; historical windows may not be local; correlated features make coefficients nonunique; not causal"]}
        return {"reproduction": {"passed": True, "max_absolute_error": max_replay_error,
                                  "max_additivity_error": max_additivity_error, "tolerance": tolerance},
                **tree_diagnostics(reg,names,original_y,m,rows,actual),
                "tree_contributions": rows, "horizon_importance": aggregate, "lime": lime,
                "attribution_method": "LightGBM native TreeSHAP contributions",
                "attribution_limit": "Tree path contribution values explain model output for recursively generated lag and calendar inputs; they do not establish causal influence or validation error importance."}
    except (ImportError, OSError, ValueError, TypeError, AttributeError, KeyError):
        return None


def lstm_evidence(model_dir, history, points, mode, artifact_name="model.joblib"):
    """Reconstruct the exported LSTM and attribute recursive horizons to its input window."""
    trusted_root = (ROOT / "models").resolve()
    file = (model_dir / artifact_name).resolve()
    if not file.is_relative_to(trusted_root) or not file.is_file() or not points or len(points) > 365:
        return None
    try:
        import joblib
        import torch
        from torch import nn
        artifact = joblib.load(file)
        if not isinstance(artifact, dict) or artifact.get("model_name") != "LSTM" or artifact.get("framework") != "PyTorch":
            return None
        params = artifact["hyperparameters"]
        lookback, hidden = int(params["lookback"]), int(params["hidden_size"])
        if lookback < 2 or hidden < 1 or lookback > 512 or hidden > 512 or len(history) < lookback:
            return None
        torch.set_num_threads(1)

        class Network(nn.Module):
            def __init__(self):
                super().__init__()
                self.lstm = nn.LSTM(input_size=1, hidden_size=hidden, num_layers=1, batch_first=True)
                self.output = nn.Linear(hidden, 1)

            def forward(self, batch):
                sequence, _ = self.lstm(batch)
                return self.output(sequence[:, -1, :])

        network = Network().cpu()
        network.load_state_dict({key: torch.as_tensor(value, dtype=torch.float32) for key, value in artifact["state_dict"].items()}, strict=True)
        network.eval()
        mean, std = float(artifact["scaler_mean"]), float(artifact["scaler_std"])
        actual = np.asarray(artifact["last_window"], dtype=np.float32)
        if len(actual) != lookback or not np.isfinite(actual).all() or std <= 0:
            return None
        exported = np.asarray([float(row["forecast"]) for row in points], dtype=float)
        window = actual.copy()
        replay = []
        with torch.no_grad():
            for _ in points:
                scaled = float(network(torch.from_numpy(window[None, :, None])).item())
                replay.append(scaled * std + mean)
                window = np.concatenate((window[1:], np.array([scaled], dtype=np.float32)))
        tolerance = 1e-8 * max(1.0, float(np.max(np.abs(exported))))
        max_error = float(np.max(np.abs(exported - np.asarray(replay))))
        result = {"reproduction": {"passed": max_error <= tolerance, "max_absolute_error": max_error,
                                   "tolerance": tolerance}, "lookback": lookback}
        if not result["reproduction"]["passed"] or mode == "quick":
            return result
        baseline = ((history.value.to_numpy(dtype=float)[:lookback] - mean) / std).astype(np.float32)
        if not np.isfinite(baseline).all():
            return result
        baseline_dates = history.date.head(lookback).tolist()
        input_dates = history.date.tail(lookback).tolist()

        def recursive_output(source, horizon):
            buffer = source.reshape(1, lookback, 1)
            value = None
            for _ in range(horizon):
                value = network(buffer).reshape(1, 1, 1)
                buffer = torch.cat((buffer[:, 1:, :], value), dim=1)
            return value.reshape(()) * std + mean

        horizons = [1, len(points)] if mode == "standard" else list(range(1, min(len(points), 12) + 1))
        horizons = sorted(set(horizons))
        steps = 32 if mode == "standard" else 64
        actual_tensor = torch.from_numpy(actual)
        baseline_tensor = torch.from_numpy(baseline)
        delta = actual_tensor - baseline_tensor
        attributions = []
        for horizon in horizons:
            total_gradient = torch.zeros_like(delta)
            for index in range(1, steps + 1):
                sample = (baseline_tensor + delta * (index / steps)).detach().requires_grad_(True)
                prediction = recursive_output(sample, horizon)
                total_gradient += torch.autograd.grad(prediction, sample)[0].detach()
            contribution = (delta * total_gradient / steps).numpy()
            with torch.no_grad():
                difference = float(recursive_output(actual_tensor, horizon) - recursive_output(baseline_tensor, horizon))
            attributions.append({"horizon_step": horizon, "forecast_date": points[horizon - 1].get("date"),
                "reference_strategy": "earliest observed training window, scaled with saved training statistics",
                "reference_dates": baseline_dates, "input_dates": input_dates,
                "contributions": [float(x) for x in contribution],
                "prediction_difference_from_reference": difference,
                "convergence_delta": float(np.sum(contribution) - difference),
                "integration_steps": steps})
        result["integrated_gradients"] = attributions
        result["attribution_limit"] = "Integrated Gradients attributes the forecast difference from a real historical reference window; it does not establish causal influence."
        return result
    except (ImportError, OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError):
        return None


def methods_for(model, mode, native):
    results = [method("model_native", True, True, "Saved model configuration and forecast evidence are available.", True, True, native)]
    results.append(method("historical_decomposition", True, True, "Historical data only; this is not model attribution.", mode != "quick"))
    for name, family, why in [
        ("TreeSHAP", "LightGBM", "A validated recursive prediction wrapper and training-only background are required."),
        ("LIME", "LightGBM", "Independent lag perturbations can produce invalid historical sequences."),
        ("temporal_occlusion", "LSTM", "Reconstructed network and realistic reference sequences are required."),
        ("Integrated_Gradients", "LSTM", "Reconstructed differentiable network and reference sequence are required."),
        ("permutation_importance", "LightGBM", "Requires observed validation features aligned to the holdout-trained artifact; not implemented."),
        ("PDP_ICE", "LightGBM", "Dependent lag features require constrained feature interventions; not implemented."),
        ("TimeSHAP", "LSTM", "Sequence prediction wrapper and temporal reference distribution are required."),
    ]:
        results.append(method(name, model == family, False, why if model == family else f"Not applicable to {model}."))
    return results


def explain(request, *, child=False):
    started = time.perf_counter()
    forecast_dir = Path(request["forecast_dir"])
    processed_dir = Path(request["processed_dir"])
    model_dir = Path(request["model_dir"])
    evaluation_dir = Path(request["evaluation_dir"]) if request.get("evaluation_dir") else None
    output_dir = Path(request["output_dir"])
    report = read_json(forecast_dir / "report.json")
    metadata = read_json(model_dir / "metadata.json")
    preprocessing = read_json(processed_dir / "report.json")
    evaluation = read_json(evaluation_dir / "evaluation_report.json") if evaluation_dir else None
    if not all((report, metadata, preprocessing)):
        raise ValueError("Forecast, model metadata or preprocessing report is missing")
    sys.path.append(str(ROOT))
    from agents.lineage import verify,sha
    verify(report,forecast_dir,model_dir,forecast_dir if child else processed_dir,evaluation)
    if evaluation and evaluation.get("evaluation_run_id") and evaluation["evaluation_run_id"]!=request.get("evaluation_run_id"):
        raise ValueError("Evaluation run mismatch")
    model = report.get("winner_model")
    if model not in MODELS or metadata.get("model_name") != model:
        raise ValueError("Forecast and model metadata do not match a supported winner")
    if report.get("job_id") != request["forecast_run_id"]:
        raise ValueError("Forecast report belongs to another run")
    if evaluation_dir and evaluation is None:
        raise ValueError("Requested evaluation artifact is missing")
    if metadata.get("target_column") and metadata["target_column"] != report.get("target_column"):
        raise ValueError("Model target mismatch")
    if metadata.get("frequency") and metadata["frequency"] != report.get("frequency"):
        raise ValueError("Model frequency mismatch")
    if metadata.get("seasonal_period") and metadata["seasonal_period"] != report.get("seasonal_period"):
        raise ValueError("Model seasonal period mismatch")
    specification = {"model": model, "seasonal_period": report.get("seasonal_period"), "hyperparameters": metadata.get("hyperparameters", {})}
    fingerprint = hashlib.sha256(json.dumps(specification, sort_keys=True).encode()).hexdigest()
    for stored in (metadata.get("specification_fingerprint"), (evaluation or {}).get("model_specification_fingerprint")):
        if stored and stored != fingerprint:
            raise ValueError("Model specification fingerprint mismatch")
    if evaluation and (evaluation.get("forecast_run_id") != request["forecast_run_id"] or
                       evaluation.get("dataset_id") != request["dataset_id"] or
                       evaluation.get("selected_model") != model):
        raise ValueError("Evaluation report does not belong to the selected forecast and dataset")
    if preprocessing.get("job_id") != request["processing_job_id"]:
        raise ValueError("Preprocessing report belongs to another job")
    if report.get("target_column") != preprocessing.get("target_column") or report.get("date_column") != preprocessing.get("date_column"):
        raise ValueError("Preprocessing and forecast columns do not match")
    clean = pd.read_csv(forecast_dir / "evaluation_source.csv" if child else processed_dir / "cleaned_data.csv")
    target, date = report["target_column"], report["date_column"]
    if target not in clean or date not in clean:
        raise ValueError("Cleaned data lacks forecast columns")
    if report.get("lineage") and clean[target].isna().any():
        raw=clean[target]
        clean[target]=(raw.ffill() if report["lineage"]["recipe"].get("imputation_strategy")=="forward_fill" else raw.interpolate()).ffill().bfill()
    history = pd.DataFrame({"date": clean[date].astype(str), "value": pd.to_numeric(clean[target], errors="coerce")}).dropna()
    if history.empty:
        raise ValueError("No observed history remains")
    points = pd.read_csv(forecast_dir / "forecast.csv").replace({np.nan: None}).to_dict("records")
    forecast_dates = pd.to_datetime([p['date'] for p in points], errors='coerce')
    history_dates = pd.to_datetime(history.date, errors='coerce')
    if forecast_dates.isna().any() or forecast_dates.duplicated().any() or not forecast_dates.is_monotonic_increasing or forecast_dates.min() <= history_dates.max():
        raise ValueError("Forecast timestamps are invalid or overlap history")
    expected_dates = pd.date_range(history_dates.max(), periods=len(points)+1, freq=report['frequency'])[1:]
    if not np.array_equal(forecast_dates.values, expected_dates.values):
        raise ValueError("Forecast timestamps do not match frequency and origin")
    forecast = {"points": points, "seasonal_period": report.get("seasonal_period")}
    native = native_explanation(model, metadata, forecast, history)
    fitted = (lightgbm_evidence(model_dir, metadata, history, points) if model == "LightGBM"
              else lstm_evidence(model_dir, history, points, request.get("mode", "standard")) if model == "LSTM"
              else fitted_evidence(model, model_dir, points))
    if fitted:
        native.update(fitted)
        if fitted.get("forecast_components"):
            native["construction"] = fitted.get("component_formula", "Verified fitted model components")
            native["limitations"] = ["Fitted components reproduce the saved forecast within the reported tolerance; they do not establish causal effects."]
        elif fitted.get("coefficients"):
            native["limitations"] = [fitted["coefficient_limit"]]
        elif fitted.get("tree_contributions"):
            native["limitations"] = [fitted["attribution_limit"]]
        elif fitted.get("integrated_gradients"):
            native["limitations"] = [fitted["attribution_limit"]]
    if (output_dir/".cancelled").exists():
        raise RuntimeError("Run cancelled")
    mode = request.get("mode", "standard")
    methods = methods_for(model, mode, native)
    if native.get("tree_contributions"):
        tree_method = next(item for item in methods if item["name"] == "TreeSHAP")
        tree_method.update(available=True, selected=True, succeeded=True,
                           reason="Native LightGBM tree contributions passed recursive replay and additivity checks.",
                           result={"horizons": len(points), "reproduction": native["reproduction"]},
                           limitations=[native["attribution_limit"]])
    holdout={}
    if report.get("lineage") and (model_dir/"training.csv").is_file():
        held=pd.read_csv(forecast_dir/"holdout_predictions.csv")
        column=model.replace(" ","_").replace("(","").replace(")","").replace("/","_").lower()
        training=pd.read_csv(model_dir/"training.csv").rename(columns={date:"date",target:"value"})
        if column in held and 0<len(held)<=365:
            saved=[dict(date=str(d),forecast=float(v)) for d,v in zip(held.date,held[column])]
            artifact="holdout_model.joblib"
            if model=="LightGBM":
                meta=dict(metadata)
                if (forecast_dir/"regressors.csv").is_file():
                    regressors=pd.read_csv(forecast_dir/"regressors.csv",index_col=0,parse_dates=True)
                    meta["feature_contract"]={"future":regressors.loc[pd.to_datetime(held.date)].to_dict("records")}
                holdout=lightgbm_evidence(model_dir,meta,training,saved,artifact,held.actual.to_numpy(float))
            elif model=="LSTM":
                holdout=lstm_evidence(model_dir,training,saved,mode,artifact)
            else:
                holdout=fitted_evidence(model,model_dir,saved,artifact)
            holdout=holdout or {}
            holdout.update(artifact_scope="holdout_trained",artifact_sha256=sha(model_dir/artifact))
            if model=="Seasonal Naive" and holdout.get("reproduction",{}).get("passed"):
                period=int(metadata["seasonal_period"])
                holdout["references"]=[dict(date=point["date"],reference_date=str(training.date.iloc[-period+i%period]),value=point["forecast"]) for i,point in enumerate(saved)]
    for method_name,result in [("LIME",native.get("lime_package")),("PDP_ICE",native.get("PDP_ICE")),("permutation_importance",holdout.get("permutation_importance"))]:
        if result:
            entry=next(item for item in methods if item["name"]==method_name)
            entry.update(available=True,selected=True,succeeded=True,result=result,reason="Computed with verified fitted tree on the indicated scope")
    if native.get("integrated_gradients"):
        gradient_method = next(item for item in methods if item["name"] == "Integrated_Gradients")
        gradient_method.update(available=True, selected=True, succeeded=True,
            reason="Saved PyTorch network passed recursive replay; gradient computed through the selected horizons.",
            result={"horizons": [item["horizon_step"] for item in native["integrated_gradients"]],
                    "reproduction": native["reproduction"]}, limitations=[native["attribution_limit"]])
    decomposition = None
    period = int(report.get("seasonal_period") or 1)
    if mode != "quick" and period >= 2 and len(history) >= 2 * period:
        try:
            from statsmodels.tsa.seasonal import STL
            fit = STL(history.value.to_numpy(dtype=float), period=period, robust=True).fit()
            decomposition = {"objective": "historical_data_only", "period": period,
                             "trend": [finite_number(v) for v in fit.trend[-min(120, len(history)):]],
                             "seasonal": [finite_number(v) for v in fit.seasonal[-min(120, len(history)):]],
                             "residual": [finite_number(v) for v in fit.resid[-min(120, len(history)):]],
                             "dates": history.date.tail(120).tolist()}
            methods[1].update(succeeded=True, result={"period": period})
        except (ImportError, ValueError) as exc:
            methods[1]["reason"] = f"Historical decomposition unavailable: {exc}"
    elif mode != "quick":
        methods[1]["reason"] = "At least two complete seasonal cycles are required."
    leaderboard = report.get("model_leaderboard") or []
    metric = report.get("ranking_metric")
    selected = next((row for row in leaderboard if row.get("model_name") == model), None)
    selection = {"ranking_metric": metric, "winner": model, "winner_metric": selected.get(metric) if selected else None,
                 "leaderboard": leaderboard, "eligibility": report.get("eligibility_decisions") or {},
                 "split": report.get("split_info"), "statement": f"{model} was selected by the stored {metric} holdout ranking."}
    preprocessing_explanation = {"quality_before": preprocessing.get("quality_score_before"),
        "quality_after": preprocessing.get("quality_score_after"), "readiness": preprocessing.get("readiness_score"),
        "transformations": read_json(processed_dir / "transformation_log.json") or [],
        "contract": read_json(processed_dir / "data_contract.json") or {},
        "limitations": ["The report describes recorded cleaning decisions; it does not measure each decision's causal effect on accuracy."]}
    evaluation_explanation = None if not evaluation else {"decision": evaluation.get("decision"),
        "reliability": evaluation.get("reliability"), "metrics": evaluation.get("metrics"),
        "leakage": evaluation.get("leakage"), "stability": evaluation.get("stability"),
        "intervals": evaluation.get("intervals")}
    limitations = ["Only final refit future predictions are explained; holdout-model attribution is not implemented.", "Feature attribution and causal effects are not established by model configuration or historical decomposition."]
    if not evaluation:
        limitations.append("No evaluation run was selected; forecast reliability is unassessed here.")
    reproduction = native.get("reproduction") or {}
    reproduced = reproduction.get("passed") is True
    quality = {"artifact_replay_verified": bool(fitted and reproduced), "status": "verified_reconstruction" if reproduced else "insufficient_evidence", "score": None, "reason": "Prediction replay and component checks only; attribution stability and forecasting accuracy are separate assessments.", "explained_predictions": len(native.get("forecast_components") or native.get("tree_contributions") or native.get("references") or []), "verification": reproduction, "component_reconstruction_error": native.get("component_reconstruction_error"),
               "evidence_checks": {"forecast_match": True, "model_match": True, "preprocessing_match": True,
                                   "evaluation_match": evaluation is not None,
                                   "model_reproduction": native.get("reproduction")}}
    for item in methods:
        if item['name']=='model_native':
            item['succeeded']=reproduced
            item['reason']='Fitted prediction replay passed' if reproduced else 'Configuration description only; fitted prediction replay unavailable or failed'
        item['status']='successfully_executed' if item['succeeded'] else 'unsupported' if not item['applicable'] else 'insufficient_evidence'
        item['explanation_type']='historical_pattern' if item['name']=='historical_decomposition' else 'model_output'
        item['output_units']='target units' if item['name']!='historical_decomposition' else 'historical target units'
        item['required_artifacts']=['final model.joblib','model metadata','forecast.csv','historical target context']
        item['limitations'] = item.get('limitations', []) + ['Model attribution is not causation or proof of accuracy']
        item['verification']='prediction replay and method-specific reconstruction; no causal interpretation'
    for item in methods:
        if item['name']=='permutation_importance' and item['succeeded']:
            item['required_artifacts']=['holdout_model.joblib','training.csv','holdout_predictions.csv']
        if item['name']=='LIME' and item['succeeded']:
            item['status']='approximate'
        if item['name']=='Integrated_Gradients' and item['succeeded']:
            errors=[abs(row['convergence_delta']) for row in native.get('integrated_gradients',[])]
            item['result']['max_completeness_error']=max(errors) if errors else None
            item['status']='approximate'
    local = native.get('forecast_components') or native.get('tree_contributions') or native.get('references') or []
    restrictions = (evaluation or {}).get('decision', {})
    allowed = restrictions.get('status') in ('ACCEPT','ACCEPT WITH CAUTION') and restrictions.get('downstream_suitable') is True and reproduced
    artifact_file = model_dir/'model.joblib'
    allowed = allowed and artifact_file.is_file()
    artifact_identity = {"scope":"final_refit", "path":str(artifact_file), "sha256":hashlib.sha256(artifact_file.read_bytes()).hexdigest() if artifact_file.is_file() else None}
    insights = [{"statement":f"{model} was selected on historical {metric} with score {selection['winner_metric']}", "method":"stored_model_selection", "evidence_reference":"selection", "limitation":"Selection evidence is not independent future accuracy evidence"}]
    for row in local:
        if row.get('sum') is not None:
            insights.append({"statement":f"Fitted model components reconstruct {row['sum']} at {row.get('date')}", "method":native.get('component_type'), "evidence_reference":"local_explanations", "limitation":"Model components do not establish causes"})
    residual_points = (evaluation or {}).get('residuals', {}).get('points', [])
    errors = sorted(residual_points, key=lambda row: abs(row.get('residual',0)), reverse=True)[:10]
    result = {"holdout_attribution":holdout,"forecast_sha256":sha(forecast_dir/"report.json"),"lineage":report.get("lineage"),
              "evaluation_sha256":sha(evaluation_dir/"evaluation_report.json") if evaluation_dir else None,
              "artifact_identity": artifact_identity, "business_insights": insights,
              "error_analysis": {"source":"linked Evaluation out-of-sample residuals", "largest_errors":errors, "causes":"unavailable; no causal evidence"},
              "explanation_run_id":output_dir.name, "contract_version": 2, "processing_job_id": request['processing_job_id'],
              "model_specification_fingerprint": fingerprint, "artifact_scope": "final_refit_future_predictions",
              "local_explanations": local, "execution_seconds": time.perf_counter()-started, "methodology_version": VERSION, "dataset_id": request["dataset_id"],
              "forecast_run_id": request["forecast_run_id"], "evaluation_run_id": request.get("evaluation_run_id"),
              "mode": mode, "model": model, "target": target, "frequency": report.get("frequency"),
              "selection": selection, "model_native": native, "preprocessing": preprocessing_explanation,
              "evaluation": evaluation_explanation, "methods": methods, "decomposition": decomposition,
              "future_forecast": points, "quality": quality, "limitations": limitations,
              "handoff": {"version": 1, "forecast_run_id": request["forecast_run_id"],
                          "evaluation_decision": (evaluation or {}).get("decision", {}).get("status") if evaluation else None,
                          "artifact_scope": "final_refit_future_predictions", "explanation_quality_status": quality['status'], "downstream_eligible": allowed,
                          "artifact_identity": artifact_identity, "business_insights": insights, "error_analysis": errors, "explanation_run_id": output_dir.name,
                          "dataset_id": request['dataset_id'], "processing_job_id": request['processing_job_id'],
                          "evaluation_run_id": request.get('evaluation_run_id'), "model_specification_fingerprint": fingerprint,
                          "historical_descriptive_bi_permitted": True, "model_native": native,
                          "selection_evidence": selection, "evaluation_evidence": evaluation_explanation,
                          "local_explanations": local, "quality": quality,
                          "usage_restrictions": restrictions.get('usage_limitations', []),
                          "unsupported_causal_claims": True, "limitations": limitations}}
    if not child:
        from agents.lineage import child_runs,require
        result["group_explanations"]=[]
        linked={item["id"]:item for item in (evaluation or {}).get("group_evaluations",[])}
        for item,path,dest in child_runs(report,forecast_dir,output_dir):
            slug=item["id"]
            ev=evaluation_dir/"groups"/slug if slug in linked else None
            if ev:
                require(ev/"evaluation_report.json",linked[slug]["report_sha256"])
            sub=explain(dict(request,forecast_dir=str(path),output_dir=str(dest),
                model_dir=str(model_dir/"groups"/slug),forecast_run_id=report["job_id"]+"-"+slug,
                evaluation_dir=str(ev) if ev else None,evaluation_run_id=slug if ev else None),child=True)
            result["group_explanations"].append(dict(id=slug,key=item["key"],model=item["model"],
                eligible=sub["handoff"]["downstream_eligible"],quality=sub["quality"],decision=sub["handoff"]["evaluation_decision"],
                construction=sub["model_native"]["construction"],
                local=sub["local_explanations"] or sub["model_native"].get("integrated_gradients",[]),
                report_sha256=sha(dest/"xai_report.json")))
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "xai_report.json").write_text(json.dumps(result, indent=2, allow_nan=False, default=str), encoding="utf-8")
    if native.get("tree_contributions"):
        pd.DataFrame([{"date": row["date"], "horizon_step": row["horizon_step"],
                       "prediction": row["prediction"], "bias": row["bias"],
                       **{item["feature"]: item["shap_value"] for item in row["contributions"]}}
                      for row in native["tree_contributions"]]).to_csv(output_dir / "local_attributions.csv", index=False)
        pd.DataFrame(native["horizon_importance"]).to_csv(output_dir / "horizon_attributions.csv", index=False)
    if native.get("integrated_gradients"):
        pd.DataFrame([{"horizon_step": row["horizon_step"], "forecast_date": row["forecast_date"],
                       "convergence_delta": row["convergence_delta"],
                       **{f"lag_{len(row['contributions'])-index}": value for index, value in enumerate(row["contributions"])}}
                      for row in native["integrated_gradients"]]).to_csv(output_dir / "temporal_attributions.csv", index=False)
    (output_dir / "method_selection_log.json").write_text(json.dumps(methods, indent=2, default=str), encoding="utf-8")
    (output_dir / "xai_handoff.json").write_text(json.dumps(result["handoff"], indent=2), encoding="utf-8")
    (output_dir / "xai_report.txt").write_text(
        f"GlassBox-BI XAI {VERSION}\nForecast: {request['forecast_run_id']}\nModel: {model}\n"
        f"Selection: {selection['statement']}\nExplanation quality: {quality['status']}\n"
        + "\n".join(limitations), encoding="utf-8")
    return result


def seasonal_experiment(request):
    """Exact replay of the saved Seasonal Naive rule for a hypothetical observation edit."""
    report = read_json(Path(request["report_path"]))
    if not report or report.get("model") != "Seasonal Naive":
        raise ValueError("Observation scenarios are available only for validated Seasonal Naive runs")
    native = report.get("model_native") or {}
    if not (native.get("reproduction") or {}).get("passed"):
        raise ValueError("Saved forecast could not be reproduced; scenario unavailable")
    step = request["horizon_step"]
    points = report.get("future_forecast") or []
    if not isinstance(step, int) or step < 1 or step > len(points):
        raise ValueError("Horizon step is outside the saved forecast")
    reference = native.get("references") or []
    if step > len(reference):
        raise ValueError("Historical reference for this horizon was not exported")
    original = finite_number(points[step - 1].get("forecast"))
    if original is None:
        raise ValueError("Saved forecast point is invalid")
    delta = finite_number(request.get("observation_delta"))
    desired = finite_number(request.get("desired_forecast"))
    if (delta is None) == (desired is None):
        raise ValueError("Supply exactly one observation delta or desired forecast")
    if desired is not None:
        delta = desired - original
    if abs(delta) > 10 * max(1.0, abs(original)):
        raise ValueError("Scenario change exceeds the supported bounded range")
    result = {"method": "exact_seasonal_naive_replay", "horizon_step": step,
        "forecast_date": points[step - 1].get("date"), "reference": reference[step - 1],
        "original_forecast": original, "observation_delta": delta,
        "scenario_forecast": original + delta, "forecast_change": delta,
        "assumptions": ["Only the referenced historical target observation changes; the model and seasonal period stay fixed.",
                        "This is a hypothetical model response, not a causal intervention or a new trained forecast."],
        "limitations": ["Prediction intervals and downstream forecast steps are not recalibrated."]}
    return result
