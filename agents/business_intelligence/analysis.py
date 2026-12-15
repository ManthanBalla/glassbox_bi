"""Bounded, domain-neutral analysis over an already owned tabular dataset."""
import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

import sys
from functools import lru_cache
sys.path.append(str(Path(__file__).resolve().parents[2]))
from agents.preprocessing.intelligence import detect_roles

VERSION = "bi-2.0"
MAX_ROWS = 1_500_000
MAX_COLUMNS = 100
MAX_FILE_BYTES = 50 * 1024 * 1024


def number(value):
    try:
        result = float(value)
        return result if np.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def load(path):
    file = Path(path)
    if not file.is_file() or file.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Dataset is missing or exceeds the 50 MB analysis limit")
    return _read(file.resolve(), fingerprint(file)).copy(deep=False)


@lru_cache(maxsize=2)
def _read(file, digest):
    suffix = file.suffix.lower()
    if suffix == ".csv":
        with file.open(encoding="utf-8-sig",newline="") as source:
            header=next(csv.reader(source),[])
        if not header or len(header)>MAX_COLUMNS or len(set(header))!=len(header):
            raise ValueError("Use a nonempty file with up to 100 distinct column names")
        ids={c:"string" for c in header if kind(pd.Series([],name=c,dtype="string"))=="identifier"}
        frame = pd.read_csv(file, nrows=MAX_ROWS + 1, low_memory=False,dtype=ids)
    elif suffix == ".xlsx":
        frame = pd.read_excel(file, nrows=MAX_ROWS + 1, engine="openpyxl")
    elif suffix == ".xls":
        try:
            frame = pd.read_excel(file, nrows=MAX_ROWS + 1)
        except ImportError as exc:
            raise ValueError("Legacy XLS requires the optional xlrd package") from exc
    else:
        raise ValueError("Only CSV, XLSX and supported XLS files can be analyzed")
    if len(frame) > MAX_ROWS or len(frame.columns) > MAX_COLUMNS:
        raise ValueError(f"Dataset exceeds {MAX_ROWS} rows or {MAX_COLUMNS} columns")
    if frame.columns.duplicated().any():
        raise ValueError("Duplicate column names must be resolved before analysis")
    frame.columns = frame.columns.map(str)
    if frame.empty:
        raise ValueError("No business records found")
    frame = frame.replace([np.inf, -np.inf], np.nan)
    frame.attrs["digest"] = digest
    return frame


def fingerprint(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def words(name):
    return re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name)).lower())


def additive(name):
    return not (set(words(name)) & set("rate ratio pct percent percentage margin price average avg temperature balance stock inventory index age score duration latency speed".split()) or "%" in name)


def permitted(evaluation, xai=None):
    decision = (evaluation or {}).get("decision") or {}
    return (decision.get("status") in ("ACCEPT", "ACCEPT WITH CAUTION")
            and decision.get("downstream_suitable") is True
            and (not xai or xai.get("handoff", {}).get("downstream_eligible") is True))


def kind(series):
    tokens = set(words(series.name))
    if any(token.endswith("id") and token[:-2] in {"order","invoice","transaction","customer","employee","product","user","patient","account"} for token in tokens):
        return "identifier"
    if tokens & {"id","identifier","key","code","sku","zip","postcode","uuid","barcode","serial","phone"} or ("number" in tokens and tokens & {"order","invoice","customer","account","employee","transaction"}):
        return "identifier"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if tokens & set("store department dept branch region product customer warehouse location category channel supplier employee patient account country city segment".split()) and not tokens & set("sales revenue cost count amount units rate quantity".split()):
        return "categorical"
    if pd.api.types.is_numeric_dtype(series) and (tokens & {"flag","is","has"} or series.name.lower().startswith("is")) and series.dropna().isin([0,1]).all():
        return "boolean"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    nonnull = series.head(512).dropna().astype(str).str.strip()
    date_like = bool(len(nonnull) and nonnull.str.match(r"^(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})").mean() >= .8)
    if len(nonnull) and (date_like or re.search(r"date|time|period|timestamp", str(series.name), re.I)):
        parsed = pd.to_datetime(nonnull, errors="coerce")
        if parsed.notna().mean() >= .9:
            return "datetime"
    unique = nonnull.nunique()
    if unique <= min(40, max(10, int(len(series) * .1))):
        return "categorical"
    return "text_or_identifier"


def dictionary(frame):
    result = []
    hints = {x["column"]: x for x in detect_roles(frame.head(512))["columns"]}
    for name in frame.columns:
        column = frame[name]
        observed = int(column.notna().sum())
        unique = int(column.nunique(dropna=True))
        semantic = kind(column)
        possible_id = bool(observed > 0 and unique / observed >= .98)
        role = ("identifier" if semantic == "identifier" else "nonadditive" if semantic=="numeric" and not additive(name) else
                "measure" if semantic == "numeric" else
                "dimension" if semantic in {"categorical", "boolean", "datetime"} else "text")
        result.append({"name": str(name), "physical_type": str(column.dtype), "semantic_type": semantic,
                       "role": role, "role_confidence": "tentative", "profile_hint": hints[name],
                       "operations": (["mean","median","min","max"] + (["sum"] if additive(name) else [])) if semantic=="numeric" else ["count","distinct","group"], "non_missing": observed,
                       "missing": int(column.isna().sum()), "unique": unique, "possible_primary_key": possible_id,
                       "constant": unique <= 1, "business_definition": None,
                       "limitations": ["Business role and units require user confirmation."]})
    return result


def describe(frame, name):
    if name not in frame:
        raise ValueError("Column does not exist in this dataset")
    series = frame[name]
    semantic = kind(series)
    base = {"column": name, "semantic_type": semantic, "count": int(series.notna().sum()),
            "missing": int(series.isna().sum()), "unique": int(series.nunique(dropna=True))}
    base["missing_percent"] = 100*base["missing"]/len(frame) if len(frame) else None
    if semantic == "numeric":
        values = pd.to_numeric(series, errors="coerce").dropna()
        if values.empty:
            return {**base, "statistics": {}, "chart": None}
        q1, median, q3 = [float(x) for x in values.quantile([.25, .5, .75])]
        iqr = q3 - q1
        chart = {"type": "histogram", "title": f"Distribution of {name}", "column": name,
                 "values": [float(x) for x in np.histogram(values, bins=min(20, max(1, int(np.sqrt(len(values))))))[0]],
                 "bin_edges": [float(x) for x in np.histogram_bin_edges(values, bins=min(20, max(1, int(np.sqrt(len(values))))))],
                 "source": "observed_dataset", "limitation": "Histogram bins summarize observed values."}
        return {**base, "statistics": {"mean": number(values.mean()), "median": median,
                "minimum": number(values.min()), "maximum": number(values.max()),
                "std": number(values.std(ddof=1)) if len(values) > 1 else None,
                "variance": number(values.var(ddof=1)) if len(values) > 1 else None,
                "q1": q1, "q3": q3, "iqr": iqr,
                "outlier_count_iqr": int(((values < q1 - 1.5 * iqr) | (values > q3 + 1.5 * iqr)).sum()),
                "sum": number(values.sum()) if additive(name) else None,
                "zero_count": int(values.eq(0).sum()), "negative_count": int(values.lt(0).sum()),
                "skew": number(values.skew()), "excess_kurtosis": number(values.kurt()),
                "percentiles": {str(i): number(values.quantile(i/100)) for i in (5,10,90,95,99)},
                "cv": number(values.std()/values.mean()) if values.mean()>0 else None}, "chart": chart,
                "limitations": ["The sum is an arithmetic total; business additivity and units are unconfirmed."]}
    if semantic == "datetime":
        values = pd.to_datetime(series, errors="coerce").dropna()
        dates = pd.DatetimeIndex(values.unique()).sort_values()
        counts = values.dt.to_period("M").value_counts().sort_index().tail(120)
        freq=pd.infer_freq(dates) if len(dates)>=3 else None
        base["frequency"]=getattr(freq,"freqstr",freq)
        base["distinct_dates"] = len(dates)
        base["monthly_counts"] = {str(k):int(v) for k,v in counts.items()}
        return {**base, "statistics": {"earliest": str(values.min()) if len(values) else None,
                                        "latest": str(values.max()) if len(values) else None}, "chart": None}
    freq = series.astype("string").fillna("(missing)").value_counts()
    counts = freq.head(20)
    base.update(singletons=int(freq.eq(1).sum()), repeated_rows=base["count"]-base["unique"],
                least_frequent=freq.tail(5).to_dict())
    if semantic=="boolean":
        base.update(true_count=int(series.eq(True).sum()), false_count=int(series.eq(False).sum()))
    if semantic=="text_or_identifier":
        base["median_length"]=number(series.astype("string").str.len().median())
    return {**base, "statistics": {"top_categories": [{"value": str(key), "count": int(value),
                 "fraction": number(value / len(frame)) if len(frame) else None} for key, value in counts.items()]},
            "chart": {"type": "bar", "title": f"Most frequent values in {name}", "column": name,
                      "labels": [str(x) for x in counts.index], "values": [int(x) for x in counts.values],
                      "source": "observed_dataset", "limitation": "At most 20 categories displayed."}}


def relationship(frame, left, right):
    if left not in frame or right not in frame or left == right:
        raise ValueError("Choose two distinct columns in the dataset")
    a, b = frame[left], frame[right]
    ka, kb = kind(a), kind(b)
    pair = pd.DataFrame({"a": a, "b": b}).dropna()
    if {ka, kb} == {"datetime", "numeric"}:
        date_name = left if ka == "datetime" else right
        value_name = right if date_name == left else left
        data = pd.DataFrame({"date": pd.to_datetime(frame[date_name], errors="coerce"),
                             "value": pd.to_numeric(frame[value_name], errors="coerce")}).dropna()
        if len(data) < 3:
            return {"status": "insufficient", "reason": "At least three dated numerical observations are required"}
        groups = data.assign(period=data.date.dt.to_period("M")).groupby("period").value.agg(["mean", "count"])
        if len(groups) < 2:
            return {"status": "insufficient", "reason": "At least two observed months are required"}
        groups = groups.tail(60)
        rows = [{"period": str(period), "mean": number(row["mean"]), "count": int(row["count"])}
                for period, row in groups.iterrows()]
        return {"status": "available", "method": "observed_monthly_mean", "columns": [date_name, value_name],
                "n": len(data), "periods": rows,
                "limitation": "Monthly means are descriptive; partial months and changing sample counts can distort comparisons. No causal trend is inferred.",
                "chart": {"type": "line", "x": date_name, "y": value_name,
                          "labels": [row["period"] for row in rows], "values": [row["mean"] for row in rows],
                          "purpose": "Observed monthly mean; not a model forecast"}}
    if {ka,kb} <= {"categorical","boolean","identifier","text_or_identifier"}:
        if pair.a.nunique()*pair.b.nunique()>10000 or min(pair.a.nunique(),pair.b.nunique())<2:
            return {"status":"insufficient","reason":"Select two varying dimensions with at most 10,000 combined cells"}
        tab=pd.crosstab(pair.a,pair.b)
        chi,p,_,expected=stats.chi2_contingency(tab,correction=False)
        return {"status":"available","method":"contingency","n":len(pair),
                "rows":tab.index.astype(str).tolist(),"columns":tab.columns.astype(str).tolist(),
                "counts":tab.values.tolist(),"cramers_v":float(np.sqrt(chi/(len(pair)*(min(tab.shape)-1)))),
                "p_value":float(p) if expected.min()>=5 else None,
                "limitation":"Chi-square assumes independent observations. Sparse expected counts suppress the p-value."}
    if ka == kb == "numeric":
        pair = pair.apply(pd.to_numeric, errors="coerce").dropna()
        if len(pair) < 8 or pair.a.nunique() < 2 or pair.b.nunique() < 2:
            return {"status": "insufficient", "reason": "At least eight paired, varying observations are required"}
        pearson, pp = stats.pearsonr(pair.a, pair.b)
        spearman, sp = stats.spearmanr(pair.a, pair.b)
        return {"status": "available", "method": "Pearson and Spearman correlation", "columns": [left, right],
                "n": len(pair), "pearson": number(pearson), "pearson_p": number(pp),
                "spearman": number(spearman), "spearman_p": number(sp),
                "limitation": "Association is not causation; temporal dependence can invalidate these p-values.",
                "chart": {"type": "scatter", "x": left, "y": right,
                          "points": pair.sample(min(len(pair), 300), random_state=42).rename(columns={"a": left, "b": right}).to_dict("records"),
                          "sampled": len(pair) > 300}}
    if "numeric" in (ka, kb) and (ka in {"categorical", "boolean","identifier"} or kb in {"categorical", "boolean","identifier"}):
        numeric = left if ka == "numeric" else right
        category = right if numeric == left else left
        pairs = frame[[numeric, category]].dropna()
        stats_by = pairs.groupby(category)[numeric].agg(["median","sum","std","mean","count"])
        counts = pairs[category].value_counts().head(20)
        groups = [{"category": str(item), "count": int(counts[item]),
                   **{stat:number(stats_by.loc[item,stat]) for stat in ("median","std","mean","sum") if stat!="sum" or additive(numeric)}}
                  for item in counts.index]
        return {"status": "available", "method": "grouped descriptive comparison", "columns": [left, right],
                "n": len(pairs), "groups": groups, "limitation": "Group means are descriptive and do not prove a causal difference."}
    return {"status": "unsupported", "reason": "This pair has no validated relationship method in the current BI Agent"}


def group_evidence(forecast, evaluation, xai):
    decisions={g["id"]:g for g in (evaluation or {}).get("group_evaluations",[])}
    explanations={g["id"]:g for g in (xai or {}).get("group_explanations",[])}
    groups=[]
    for g in forecast.get("grouped_forecasting",{}).get("groups",[]):
        ev=decisions.get(g["id"],{})
        ex=explanations.get(g["id"],{})
        matched=all(rec.get("key")==g["key"] and rec.get("model")==g.get("model")
                    for rec in ([ev,ex] if xai else [ev]))
        allowed=bool(g.get("report_sha256") and g["status"]=="completed" and matched
                     and permitted(evaluation,xai) and permitted(ev)
                     and (not xai or ex.get("eligible") is True))
        groups.append(dict(key=g["key"],model=g.get("model"),status=g["status"],
            decision=ev["decision"]["status"] if matched else "UNASSESSED",
            usable=allowed,points=g["points"] if allowed else [],
            explanation=ex.get("construction") if matched else None))
    return groups


def overview(frame, path, source, ids, forecast=None, evaluation=None, xai=None):
    data_dict = dictionary(frame)
    columns = [item["name"] for item in data_dict]
    kpis = [{"name": "Row count", "value": len(frame), "formula": "COUNT(rows)", "unit": "rows",
             "evidence": {"source": source, "dataset_id": ids["dataset_id"]}},
            {"name": "Missing cells", "value": int(frame.isna().sum().sum()), "formula": "COUNT(missing cells)",
             "unit": "cells", "evidence": {"source": source, "dataset_id": ids["dataset_id"]}}]
    insights = []
    for item in data_dict:
        if item["missing"] and len(frame):
            rate = item["missing"] / len(frame)
            if rate >= .1:
                insights.append({"title": f"Missing values in {item['name']}", "category": "data_quality",
                    "statement": f"{item['missing']} of {len(frame)} rows are missing {item['name']} ({rate:.1%}).",
                    "evidence": {"column": item["name"], "missing": item["missing"], "rows": len(frame)},
                    "limitation": "The cause of missing data is unknown."})
        if item["semantic_type"] == "numeric" and item["role"] != "identifier":
            values = pd.to_numeric(frame[item["name"]], errors="coerce").dropna()
            if len(values) >= 8 and values.nunique() > 1:
                q1, q3 = values.quantile([.25, .75])
                outliers = int(((values < q1 - 1.5 * (q3-q1)) | (values > q3 + 1.5 * (q3-q1))).sum())
                if outliers:
                    insights.append({"title": f"Unusual values in {item['name']}", "category": "anomaly",
                        "statement": f"{outliers} observed values fall outside the 1.5×IQR fences.",
                        "evidence": {"column": item["name"], "count": outliers, "method": "IQR"},
                        "limitation": "Unusual does not mean erroneous or fraudulent."})
        if item["semantic_type"] == "categorical" and len(frame) >= 8:
            counts = frame[item["name"]].value_counts(dropna=True)
            if len(counts) >= 2 and counts.iloc[0] / len(frame) >= .5:
                insights.append({"title": f"Concentration in {item['name']}", "category": "concentration",
                    "statement": f"{counts.iloc[0]} of {len(frame)} rows ({counts.iloc[0] / len(frame):.1%}) have {item['name']} = {counts.index[0]}.",
                    "evidence": {"column": item["name"], "category": str(counts.index[0]),
                                 "count": int(counts.iloc[0]), "rows": len(frame)},
                    "limitation": "Row concentration is descriptive; business exposure depends on the meaning of each row."})
    predictive = {"status": "not_selected"}
    if forecast:
        decision = (evaluation or {}).get("decision") or {}
        suitable = permitted(evaluation,xai)
        predictive = {"groups":group_evidence(forecast,evaluation,xai),"status": "usable_with_evaluation" if suitable else "restricted",
                      "forecast_run_id": ids.get("forecast_run_id"), "model": forecast.get("winner_model"),
                      "decision": decision.get("status"), "reasons": decision.get("reasons", []),
                      "target":forecast.get("target_column"),"frequency":forecast.get("frequency"),
                      "horizon":forecast.get("horizon"),"selection":forecast.get("winner_evidence"),
                      "interval_method":forecast.get("interval_method"),"interval_status":forecast.get("interval_status"),"requirements":decision.get("requirements"),
                      "usage":decision.get("usage_limitations"),"validation":(evaluation or {}).get("effective_validation_settings"),
                      "reliability":(evaluation or {}).get("reliability"),"bias":(evaluation or {}).get("bias"),
                      "stability":(evaluation or {}).get("stability"),
                      "points": forecast.get("future_points", []) if suitable else [],
                      "limitation": "Forecast-dependent recommendations require a suitable Evaluation Agent decision."}
    from analytics_engine import registry
    kpis.extend(registry(frame, data_dict))
    report = {"contract_version": 2, "artifact":Path(path).name, "methodology_version": VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "ids": ids, "dataset_sha256": frame.attrs.get("digest") or fingerprint(path), "source": source,
        "row_count": len(frame), "column_count": len(columns), "columns": columns,
        "dictionary": data_dict, "preview": frame.head(50).replace({np.nan: None}).astype(object).where(pd.notna(frame.head(50)), None).to_dict("records"),
        "kpis": kpis, "insights": insights[:30], "predictive": predictive,
        "xai": {"status": "selected", "run_id": ids.get("xai_run_id"),
                "model": xai.get("model"), "construction":xai.get("model_native",{}).get("construction"),
                "reproduction":(xai.get("model_native") or {}).get("reproduction"),
                "component_reconstruction_error":(xai.get("model_native") or {}).get("component_reconstruction_error"),
                "component_type":(xai.get("model_native") or {}).get("component_type"),
                "components":xai.get("local_explanations",[]) if permitted(evaluation,xai) else [],
                "error_analysis":xai.get("error_analysis"),"fingerprint":xai.get("model_specification_fingerprint"), "quality": xai.get("quality"),
                "limitations": xai.get("limitations", [])} if xai else {"status": "not_selected"},
        "limitations": ["Business meanings, units and desirable KPI directions require user confirmation.",
                        "Automatically detected unusual values are exploratory findings, not diagnoses."]}
    report["executive_summary"] = {
        "observed": f"The selected dataset contains {len(frame)} rows and {len(columns)} columns; {kpis[1]['value']} cells are missing.",
        "findings": [item["statement"] for item in report["insights"][:3]],
        "predictive": predictive["status"],
        "limitations": report["limitations"]}
    return report


def write_report(report, output_dir):
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bi_report.json").write_text(json.dumps(report, indent=2, allow_nan=False, default=str), encoding="utf-8")
    (directory / "semantic_dictionary.json").write_text(json.dumps(report["dictionary"], indent=2), encoding="utf-8")
    (directory / "insights.json").write_text(json.dumps(report["insights"], indent=2), encoding="utf-8")
    (directory / "kpi_results.json").write_text(json.dumps(report["kpis"], indent=2), encoding="utf-8")
    (directory / "executive_summary.json").write_text(json.dumps(report["executive_summary"], indent=2), encoding="utf-8")
    (directory / "evidence_registry.json").write_text(json.dumps({
        "dataset_id": report["ids"]["dataset_id"], "dataset_sha256": report["dataset_sha256"],
        "source": report["source"], "created_at": report["created_at"],
        "source_runs": report["ids"], "methodology_version": report["methodology_version"]}, indent=2), encoding="utf-8")
    return report
