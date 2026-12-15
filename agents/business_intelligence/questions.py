"""Deterministic, allowlisted question planner and executor. No generated code or SQL."""
import re

import pandas as pd

from analysis import permitted, describe, kind, number, relationship


def resolve(question, columns):
    lowered = question.casefold()
    matches = [name for name in columns if re.search(r"(?<!\w)" + re.escape(str(name).casefold()) + r"(?!\w)", lowered)]
    return sorted(matches, key=lambda value: lowered.find(str(value).casefold()))


def answer(frame, question, context=None, forecast=None, evaluation=None, xai=None):
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise ValueError("Question must contain 1 to 500 characters")
    q = question.strip().casefold()
    context = context or {}
    from planner import dispatch
    try:
        parsed = dispatch(frame,q,context,forecast,evaluation,xai)
        if parsed is not None:
            return parsed
    except (ValueError,TypeError,KeyError) as exc:
        return unsupported(str(exc), {"version":2,"intent":"clarify"})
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
        points = forecast.get("future_points", []) if permitted(evaluation,xai) else []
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
                      {"model_native": native if permitted(evaluation,xai) else {"construction":native.get("construction"),"restricted":True}, "quality": xai.get("quality")}, "xai_report")
    if "correlat" in q or "relationship" in q or "trend" in q:
        if len(columns) != 2:
            return unsupported("Name exactly two columns for a relationship question", plan)
        evidence = relationship(frame, columns[0], columns[1])
        plan.update(intent="relationship", operation=evidence.get("method", "relationship_analysis"))
        if evidence["status"] != "available":
            return unsupported(evidence.get("reason", "Relationship unavailable"), plan)
        statement = (f"Observed monthly mean of {evidence['columns'][1]} spans {len(evidence['periods'])} months. "
                     "Partial months may affect comparisons." if "periods" in evidence else
                     f"Association strength V = {evidence['cramers_v']:.3f}" if "cramers_v" in evidence else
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
    if q.rstrip("?. ") in ("count","row count","count rows","how many rows","number of rows","how many rows are there","how many records") and not columns:
        plan.update(intent="count", operation="count_rows")
        return result(f"The dataset contains {len(frame)} rows.", plan,
                      {"value": len(frame), "formula": "COUNT(rows)", "rows": len(frame)}, "observed_dataset")
    return unsupported("I can answer supported counts, totals, averages, grouped rankings, column descriptions, relationships, forecasts, evaluation and XAI questions. Name the relevant columns explicitly.", plan)


def result(text, plan, evidence, source, context=None):
    return {"status": "answered", "answer": text, "plan": plan, "evidence": evidence,
            "evidence_class": source, "context": context or {},
            "limitations": ["Arithmetic association or aggregation does not establish a business cause or unit."]}


def unsupported(reason, plan):
    return {"status": "unsupported", "answer": reason, "plan": plan, "evidence": None,
            "evidence_class": None, "context": {}, "limitations": [reason]}
