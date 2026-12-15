"""Bounded independent series and origin-known numeric feature contracts."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


def observations(parent):
    folder = Path(parent.file_path).parent
    file = folder / "observations.csv"
    if not file.is_file():
        raise ValueError(
            "Reprocess the upload to obtain observations before imputation."
        )
    return pd.read_csv(file, low_memory=False)


def attach_external(parent, config):
    if not config:
        return
    cols = config.get("columns")
    if (
        config.get("availability") not in ("known_future", "scenario")
        or config.get("known_at_each_origin") is not True
    ):
        raise ValueError(
            "Supply a known schedule available at every historical forecast origin"
        )
    if (
        not isinstance(cols, list)
        or not 1 <= len(cols) <= 8
        or not all(isinstance(c, str) for c in cols)
        or len(set(cols)) != len(cols)
    ):
        raise ValueError("Choose one to eight distinct historical feature columns")
    if parent.selected_models and "LightGBM" not in parent.selected_models:
        raise ValueError("External regressors require LightGBM")
    frame = observations(parent)
    date = parent.date_column
    blocked = {date, parent.target_column}
    blocked.update(
        item["column"]
        for item in parent.preprocessing_contract.get("semantic_roles", [])
        if item["role"]
        in ("primary_identifier", "foreign_identifier", "target", "derived")
    )
    if not set(cols) <= set(frame) or blocked.intersection(cols):
        raise ValueError("External features must be independent observed input columns")
    frame[date] = pd.to_datetime(frame[date], errors="raise")
    if (
        frame[date].isna().any()
        or frame[cols].isna().any().any()
        or (frame.groupby(date)[cols].nunique() > 1).any().any()
    ):
        raise ValueError("Require one complete value per timestamp per feature")
    history = frame.set_index(date)[cols].groupby(level=0).first()
    dates = pd.DatetimeIndex(parent.df[date])
    if not history.index.equals(dates):
        raise ValueError(
            "Historical feature timestamps must exactly match the forecast calendar"
        )
    future = pd.DataFrame(config.get("future", []))
    if set(future) != set(cols + [date]) or len(future) != parent.horizon:
        raise ValueError(
            "Supply date and all future feature values for each forecast step"
        )
    future.index = pd.to_datetime(future.pop(date), errors="raise")
    if not future.index.equals(
        pd.date_range(dates[-1], periods=parent.horizon + 1, freq=parent.frequency)[1:]
    ):
        raise ValueError(
            "Future feature dates must match the ordered deployment calendar"
        )
    values = pd.concat([history, future[cols]]).astype(float)
    if not np.isfinite(values.to_numpy()).all():
        raise ValueError("Features must be finite numeric values")
    values.columns = ["external_" + str(i) for i in range(len(cols))]
    parent.external = values
    parent.feature_contract = dict(
        availability=config["availability"],
        known_at_each_origin=True,
        source_columns=cols,
        mapping=dict(zip(values.columns, cols)),
        transformation="numeric identity, no scaling",
        future=[
            dict(zip(values.columns, row))
            for row in values.tail(parent.horizon).values.tolist()
        ],
    )


def run_groups(parent, config):
    from agents.preprocessing.pipeline import aggregate_periods, period_anchor

    dims = config.get("dimensions")
    budget = config.get("budget", 5)
    if type(budget) != int or not 1 <= budget <= 20:
        raise ValueError("Choose a budget between 1 and 20 groups")
    if (
        not isinstance(dims, list)
        or not 1 <= len(dims) <= 3
        or not all(isinstance(d, str) for d in dims)
        or len(set(dims)) != len(dims)
    ):
        raise ValueError("Choose one to three different group dimensions")
    source = observations(parent)
    date, target = parent.date_column, parent.target_column
    if not set(dims) <= set(source) or set(dims) & {date, target}:
        raise ValueError("Invalid group dimensions")
    selected = config.get("keys") or []
    if (
        not isinstance(selected, list)
        or len(selected) > budget
        or any(not isinstance(k, list) or len(k) != len(dims) for k in selected)
    ):
        raise ValueError("Provide a bounded array of composite keys in dimension order")
    missing = source[dims].isna().any(axis=1)
    source = source[~missing].copy()
    source[dims] = source[dims].astype(str)
    if selected:
        keys = pd.DataFrame(selected, columns=dims).astype(str).drop_duplicates()
        source = source.merge(keys, on=dims, how="inner")
    groups = source.groupby(dims, sort=True)
    if not 1 <= groups.ngroups <= budget or (selected and groups.ngroups != len(keys)):
        raise ValueError("Select existing group keys within the execution budget")
    results = []
    for key, frame in groups:
        parent._set_progress("groups", f"Group {len(results)+1} of {groups.ngroups}")
        identity = dict(zip(dims, key if isinstance(key, tuple) else [key]))
        slug = hashlib.sha256(
            json.dumps(identity, sort_keys=True).encode()
        ).hexdigest()[:24]
        out = Path(parent.output_dir) / "groups" / slug
        record = dict(key=identity, id=slug, downstream_suitable=False)
        results.append(record)
        try:
            out.mkdir(parents=True, exist_ok=True)
            frame = frame.copy()
            frame[date] = pd.to_datetime(frame[date], errors="coerce")
            frame = frame.dropna(subset=[date]).sort_values(date, kind="stable")
            frame[date] = period_anchor(frame[date], parent.frequency)
            method = parent.preprocessing_contract.get("aggregation_rules", {}).get(
                target
            )
            series = aggregate_periods(
                frame,
                date,
                target,
                method,
                parent.preprocessing_contract.get("weight_column"),
            ).set_index(date)
            if len(series) < 10 or series[target].count() < 10:
                raise ValueError("At least ten observed periods required")
            index = pd.date_range(
                series.index.min(), series.index.max(), freq=parent.frequency, name=date
            )
            if (
                not series.index.isin(index).all()
                or len(index) > len(parent.df)
                or series[target].count() / len(index) < 0.7
            ):
                raise ValueError("Off-calendar or below 70% observed coverage")
            file = out / "evaluation_source.csv"
            series.reindex(index).to_csv(file)
            child = type(parent)(
                str(file),
                date,
                target,
                parent.frequency,
                parent.user_id,
                parent.job_id + "-" + slug,
                horizon=parent.horizon,
                selected_models=parent.selected_models,
                ranking_metric=parent.ranking_metric,
                holdout_percent=parent.holdout_percent,
                holdout_strategy=parent.holdout_strategy,
                holdout_count=parent.holdout_count,
                confidence_levels=parent.confidence_levels,
                output_dir=str(out),
                models_dir=str(Path(parent.models_dir) / "groups" / slug),
                evaluation_file_path=str(file),
                preprocessing_recipe=parent.preprocessing_recipe,
                preprocessing_contract={
                    **parent.preprocessing_contract,
                    "artifact_hashes": {
                        "evaluation_source.csv": hashlib.sha256(
                            file.read_bytes()
                        ).hexdigest()
                    },
                },
            )
            child.group_identity = identity
            report = child.run()
            record.update(
                status="completed",
                report_sha256=hashlib.sha256(
                    (out / "report.json").read_bytes()
                ).hexdigest(),
                model=report["winner_model"],
                split=report["split_info"],
                evaluation=report["winner_evidence"],
                season=report["seasonal_period"],
                eligibility=report["eligibility_decisions"],
                explanation=report["forecast_configuration"]["model_metadata"][
                    "hyperparameters"
                ],
                model_sha256=report["lineage"]["models"]["model.joblib"],
                points=[
                    dict(date=r.date, forecast=float(r.forecast))
                    for r in child.future_forecast_df.itertuples()
                ],
            )
            if report["winner_model"] == "Seasonal Naive":
                record["reference_dates"] = [
                    str(
                        child.df[date].iloc[
                            -child.seasonal_period + i % child.seasonal_period
                        ]
                    )
                    for i in range(child.horizon)
                ]
        except Exception as exc:
            record.update(status="failed", reason=str(exc)[:220])
    return dict(
        status=(
            "completed"
            if all(r["status"] == "completed" for r in results)
            else "incomplete"
        ),
        dimensions=dims,
        series_count=len(results),
        excluded_missing_keys=int(missing.sum()),
        groups=results,
        limitation="Independent series without reconciliation. Run Evaluation for separate validation. Aggregate approval never transfers to groups.",
    )
