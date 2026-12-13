"""Deterministic, allowlisted question planner and executor. No generated code or SQL."""
import re

import pandas as pd

from analysis import describe, kind, number, relationship


def resolve(question, columns):
    lowered = question.casefold()
    matches = [name for name in columns if re.search(r"(?<!\w)" + re.escape(str(name).casefold()) + r"(?!\w)", lowered)]
    return sorted(matches, key=lambda value: lowered.find(str(value).casefold()))


def answer(frame, question, context=None, forecast=None, evaluation=None, xai=None):
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise ValueError("Question must contain 1 to 500 characters")
    q = question.strip().casefold()
    context = context or {}
    columns = resolve(q, frame.columns)
    plan = {"version": 1, "intent": None, "columns": columns, "filters": {}, "operation": None}
    asks_explanation = any(term in q for term in ("why model", "why did the model", "why was the model", "explain model", "xai", "explanation"))
    if any(term in q for term in ("forecast", "prediction", "predict", "future")) and not asks_explanation:
        if not forecast:
            return unsupported("No compatible forecast was selected", plan)
        if "reliable" in q or "reliability" in q or "trust" in q:
            if not evaluation:
                return unsupported("No matching evaluation was selected; reliability is not assessed", plan)
            decision = evaluation.get("decision") or {}
            plan.update(intent="evaluation_retrieval", operation="read_matching_evaluation_decision")
            return result(f"Evaluation decision: {decision.get('status', 'unavailable')}. " + " ".join(decision.get("reasons", [])[:3]),
                          plan, {"decision": decision, "reliability": evaluation.get("reliability")}, "evaluation_report")
        plan.update(intent="forecast_retrieval", operation="read_saved_forecast")
        decision = (evaluation or {}).get("decision") or {}
        points = forecast.get("future_points", []) if decision.get("downstream_suitable") else []
        return result(f"The selected model is {forecast.get('winner_model')}. " +
                      (f"{len(points)} saved future points are eligible for downstream use." if points else "Future values are restricted until a suitable evaluation is selected."),
                      plan, {"points": points, "decision": decision.get("status")}, "forecast_report")
    if asks_explanation:
        if not xai:
            return unsupported("No matching XAI run was selected", plan)
        selection = xai.get("selection") or {}
        native = xai.get("model_native") or {}
        if "selected" in q or "chosen" in q or "choose" in q:
            plan.update(intent="xai_retrieval", operation="read_saved_model_selection")
            return result(selection.get("statement", "Model selection explanation unavailable"), plan,
                          {"selection": selection, "quality": xai.get("quality")}, "xai_report")
        plan.update(intent="xai_retrieval", operation="read_saved_model_evidence")
        return result(native.get("construction", "Model evidence unavailable") +
                      " A specific forecast horizon is needed for a local contribution explanation.", plan,
                      {"model_native": native, "quality": xai.get("quality")}, "xai_report")
    if "correlat" in q or "relationship" in q or "trend" in q:
        if len(columns) != 2:
            return unsupported("Name exactly two columns for a relationship question", plan)
        evidence = relationship(frame, columns[0], columns[1])
        plan.update(intent="relationship", operation=evidence.get("method", "relationship_analysis"))
        if evidence["status"] != "available":
            return unsupported(evidence.get("reason", "Relationship unavailable"), plan)
        statement = (f"Observed monthly mean of {evidence['columns'][1]} spans {len(evidence['periods'])} months. "
                     "Partial months may affect comparisons." if "periods" in evidence else
                     f"Pearson correlation is {evidence['pearson']:.3f} across {evidence['n']} paired rows. "
                     "Association does not establish causation." if "pearson" in evidence else
                     f"Compared {len(evidence['groups'])} groups across {evidence['n']} rows.")
        return result(statement, plan, evidence, "observed_dataset")
    if "describe" in q or "distribution" in q or "statistics" in q:
        if len(columns) != 1:
            return unsupported("Name exactly one column to describe", plan)
        evidence = describe(frame, columns[0])
        plan.update(intent="column_description", operation="describe_column")
        return result(f"{columns[0]} has {evidence['count']} observed values and {evidence['missing']} missing values.",
                      plan, evidence, "observed_dataset")
    if ("count" in q or "how many rows" in q or "number of rows" in q) and not columns:
        plan.update(intent="count", operation="count_rows")
        return result(f"The dataset contains {len(frame)} rows.", plan,
                      {"value": len(frame), "formula": "COUNT(rows)", "rows": len(frame)}, "observed_dataset")
    numeric = [name for name in columns if kind(frame[name]) == "numeric"]
    dimensions = [name for name in columns if kind(frame[name]) in {"categorical", "boolean"}]
    if not numeric and context.get("measure") in frame:
        numeric = [context["measure"]]
    if not dimensions and ("group by" in q or "by " in q) and context.get("dimension") in frame:
        dimensions = [context["dimension"]]
    operation = ("mean" if any(word in q for word in ("average", "mean")) else
                 "sum" if any(word in q for word in ("total", "sum")) else
                 "count" if "count" in q else None)
    if operation is None and ("group by" in q or q.startswith("now by ")):
        operation = context.get("operation")
    if operation and len(numeric) == 1:
        measure = numeric[0]
        series = pd.to_numeric(frame[measure], errors="coerce")
        if dimensions:
            if len(dimensions) != 1:
                return unsupported("Name one grouping column", plan)
            dimension = dimensions[0]
            grouped = frame.assign(_bi_value=series).groupby(dimension, dropna=False)["_bi_value"].agg(operation)
            grouped = grouped.sort_values(ascending=False).head(100)
            rows = [{"group": str(key), "value": number(value)} for key, value in grouped.items()]
            plan.update(intent="grouped_aggregation", operation=operation, columns=[measure, dimension])
            evidence = {"rows": rows, "formula": f"{operation.upper()}({measure}) GROUP BY {dimension}",
                        "sample_size": len(frame), "limited_to_top": 100, "metric": measure, "dimension": dimension}
            return result(f"Calculated {operation} of {measure} for {len(rows)} displayed groups. The highest displayed group is {rows[0]['group']} ({rows[0]['value']})" if rows else "No groups with usable values were found.",
                          plan, evidence, "observed_dataset", {"measure": measure, "dimension": dimension, "operation": operation})
        value = number(series.agg(operation))
        plan.update(intent="aggregation", operation=operation, columns=[measure])
        return result(f"{operation.title()} of {measure}: {value} across {int(series.notna().sum())} observed values.",
                      plan, {"value": value, "formula": f"{operation.upper()}({measure})",
                             "sample_size": int(series.notna().sum()), "column": measure},
                      "observed_dataset", {"measure": measure, "operation": operation})
    if "top" in q or "highest" in q or "best" in q:
        if len(numeric) != 1 or len(dimensions) != 1:
            return unsupported("Name one numeric measure and one category for ranking", plan)
        amount = re.search(r"\btop\s+(\d+)\b", q)
        n = min(20, max(1, int(amount.group(1)))) if amount else 5
        measure, dimension = numeric[0], dimensions[0]
        grouped = frame.assign(_bi_value=pd.to_numeric(frame[measure], errors="coerce")).groupby(dimension, dropna=False)["_bi_value"].sum().sort_values(ascending=False).head(n)
        rows = [{"group": str(key), "value": number(value)} for key, value in grouped.items()]
        plan.update(intent="ranking", operation="sum_then_descending", columns=[measure, dimension])
        return result(f"Top {len(rows)} {dimension} groups by arithmetic total of {measure}.", plan,
                      {"rows": rows, "formula": f"TOP {n} SUM({measure}) GROUP BY {dimension}", "sample_size": len(frame)},
                      "observed_dataset", {"measure": measure, "dimension": dimension})
    return unsupported("I can answer supported counts, totals, averages, grouped rankings, column descriptions, relationships, forecasts, evaluation and XAI questions. Name the relevant columns explicitly.", plan)


def result(text, plan, evidence, source, context=None):
    return {"status": "answered", "answer": text, "plan": plan, "evidence": evidence,
            "evidence_class": source, "context": context or {},
            "limitations": ["Arithmetic association or aggregation does not establish a business cause or unit."]}


def unsupported(reason, plan):
    return {"status": "unsupported", "answer": reason, "plan": plan, "evidence": None,
            "evidence_class": None, "context": {}, "limitations": [reason]}
