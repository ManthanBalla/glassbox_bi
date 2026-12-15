"""Explicit arithmetic scenarios and user-specified decision models."""
import ast
import math

import numpy as np
import pandas as pd
from scipy.optimize import linprog

from analysis import additive, kind, number


def custom_kpi(frame, expression):
    """Safe arithmetic of aggregate calls, e.g. SUM(revenue)-SUM(cost)."""
    if not isinstance(expression, str) or len(expression) > 200:
        raise ValueError("KPI expression must be at most 200 characters")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid KPI expression") from exc
    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.BinOp) and type(node.op) in {ast.Add, ast.Sub, ast.Mult, ast.Div}:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Add): return left + right
            if isinstance(node.op, ast.Sub): return left - right
            if isinstance(node.op, ast.Mult): return left * right
            if right == 0: raise ValueError("Division by zero")
            return left / right
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -evaluate(node.operand)
        if isinstance(node, ast.Constant) and type(node.value) in {int, float} and math.isfinite(node.value):
            return float(node.value)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1 and not node.keywords:
            operation = node.func.id.upper()
            if operation not in {"SUM", "MEAN", "COUNT", "DISTINCT"} or not isinstance(node.args[0], ast.Name):
                raise ValueError("Only SUM, MEAN, COUNT and DISTINCT(column) are allowed")
            name = node.args[0].id
            if name not in frame: raise ValueError("Unknown KPI column")
            values = frame[name]
            if operation == "COUNT": return float(values.notna().sum())
            if operation == "DISTINCT": return float(values.nunique(dropna=True))
            if kind(values) != "numeric": raise ValueError("SUM and MEAN require a numeric column")
            numbers = pd.to_numeric(values, errors="coerce")
            if operation=="SUM" and not additive(name):
                raise ValueError("Summing this measure is inappropriate")
            return float(numbers.sum(min_count=1) if operation == "SUM" else numbers.mean())
        raise ValueError("Unsupported KPI syntax")
    value = evaluate(tree)
    if not math.isfinite(value): raise ValueError("KPI result is not finite")
    return {"value": value, "formula": expression, "rows": len(frame),
            "limitations": ["Business meaning, unit and additivity of columns must be confirmed by the user."]}


def arithmetic_scenario(frame, column, change_percent):
    if column not in frame or kind(frame[column]) != "numeric" or not additive(column):
        raise ValueError("Choose a numeric column in this dataset")
    if not isinstance(change_percent, (int, float)) or not math.isfinite(change_percent) or abs(change_percent) > 1000:
        raise ValueError("Change percent must be finite and within -1000 to 1000")
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    if values.empty: raise ValueError("No numeric observations available")
    baseline = float(values.sum())
    hypothetical = baseline * (1 + change_percent / 100)
    return {"type": "arithmetic_hypothetical", "column": column, "observations": len(values),
            "baseline_total": baseline, "change_percent": change_percent, "scenario_total": hypothetical,
            "absolute_difference": hypothetical - baseline,
            "formula": f"SUM({column}) * (1 + change_percent / 100)",
            "limitations": ["This applies the assumption arithmetically to every observed value; it is not a model forecast or causal prediction.",
                            "Unit and additivity require business confirmation."]}


def weighted_decision(criteria, alternatives):
    if not isinstance(criteria, list) or not 1 <= len(criteria) <= 12 or not isinstance(alternatives, list) or not 2 <= len(alternatives) <= 20:
        raise ValueError("Provide 1-12 criteria and 2-20 alternatives")
    names = [item.get("name") for item in criteria]
    if any(not isinstance(name, str) or not name or len(name) > 80 for name in names) or len(set(names)) != len(names):
        raise ValueError("Criteria names must be unique and nonempty")
    weights = [item.get("weight") for item in criteria]
    if any(not isinstance(w, (int, float)) or not math.isfinite(w) or w < 0 for w in weights) or not math.isclose(sum(weights), 1, abs_tol=1e-6):
        raise ValueError("Criterion weights must be nonnegative and sum to 1")
    if any(item.get("direction") not in {"benefit", "cost"} for item in criteria):
        raise ValueError("Criterion direction must be benefit or cost")
    matrix = []
    for alternative in alternatives:
        values = alternative.get("values") or {}
        if not isinstance(alternative.get("name"), str) or not alternative["name"] or any(name not in values or not isinstance(values[name], (int,float)) or not math.isfinite(values[name]) for name in names):
            raise ValueError("Every alternative must have finite values for each criterion")
        matrix.append([float(values[name]) for name in names])
    array = np.asarray(matrix, dtype=float)
    normalized = np.zeros_like(array)
    for index, criterion in enumerate(criteria):
        low, high = array[:, index].min(), array[:, index].max()
        normalized[:, index] = .5 if high == low else ((array[:, index] - low) / (high - low) if criterion["direction"] == "benefit" else (high - array[:, index]) / (high - low))
    scores = normalized @ np.asarray(weights)
    rows = [{"name": alternatives[index]["name"], "score": float(scores[index]),
             "normalized": {name: float(normalized[index, ci]) for ci, name in enumerate(names)}} for index in range(len(alternatives))]
    rows.sort(key=lambda row: row["score"], reverse=True)
    return {"method": "weighted_minmax_scoring", "ranking": rows,
            "criteria": criteria, "assumptions": ["Weights, directions and raw values were supplied by the user.",
                                            "Scores are relative to the supplied alternatives and change when alternatives change."],
            "limitations": ["This is a preference-based comparison, not an objectively optimal business decision."]}


def linear_optimization(request):
    variables = request.get("variables") or []
    objective = request.get("objective") or []
    constraints = request.get("constraints") or []
    maximize = bool(request.get("maximize", False))
    if not 1 <= len(variables) <= 20 or len(objective) != len(variables) or len(constraints) > 50:
        raise ValueError("Provide 1-20 variables, one objective coefficient per variable and at most 50 constraints")
    def finite_list(values, length):
        if not isinstance(values, list) or len(values) != length or any(not isinstance(x, (int,float)) or not math.isfinite(x) for x in values):
            raise ValueError("Coefficients must be finite numbers with matching variable count")
        return [float(x) for x in values]
    c = finite_list(objective, len(variables))
    bounds = []
    seen_names = set()
    for variable in variables:
        low, high = variable.get("lower", 0), variable.get("upper")
        if not isinstance(variable.get("name"), str) or not variable["name"] or not isinstance(low,(int,float)) or not math.isfinite(low) or (high is not None and (not isinstance(high,(int,float)) or not math.isfinite(high) or high < low)):
            raise ValueError("Variable names and bounds must be valid")
        if variable["name"] in seen_names:
            raise ValueError("Variable names must be unique")
        seen_names.add(variable["name"])
        bounds.append((float(low), float(high) if high is not None else None))
    A, b = [], []
    for constraint in constraints:
        coeff = finite_list(constraint.get("coefficients"), len(variables))
        rhs = constraint.get("limit")
        if not isinstance(rhs,(int,float)) or not math.isfinite(rhs) or constraint.get("operator") not in {"<=", ">="}:
            raise ValueError("Constraints require <= or >= and a finite limit")
        sign = -1 if constraint["operator"] == ">=" else 1
        A.append([sign * x for x in coeff]); b.append(sign * rhs)
    solved = linprog([-x for x in c] if maximize else c, A_ub=A or None, b_ub=b or None,
                     bounds=bounds, method="highs", options={"time_limit": 10})
    return {"status": "optimal" if solved.success else "infeasible_or_unresolved", "solver_message": solved.message,
            "solution": {variable["name"]: number(solved.x[index]) for index, variable in enumerate(variables)} if solved.success else None,
            "objective_value": number((-1 if maximize else 1) * solved.fun) if solved.success else None,
            "maximize": maximize, "assumptions": ["All coefficients, bounds and constraints were explicitly supplied by the user."],
            "limitations": ["Continuous linear optimization only; integer decisions and uncertain coefficients are unsupported."]}


def ahp_weights(names, comparisons):
    if not isinstance(names, list) or not 2 <= len(names) <= 10 or len(set(names)) != len(names) or any(not isinstance(x, str) or not x for x in names):
        raise ValueError("AHP needs 2-10 unique criterion names")
    matrix = np.asarray(comparisons, dtype=float)
    n = len(names)
    if matrix.shape != (n, n) or not np.isfinite(matrix).all() or (matrix <= 0).any() or not np.allclose(np.diag(matrix), 1, atol=1e-6) or not np.allclose(matrix * matrix.T, 1, atol=1e-4):
        raise ValueError("AHP comparisons must be a positive reciprocal square matrix with diagonal 1")
    values, vectors = np.linalg.eig(matrix)
    index = int(np.argmax(values.real))
    principal = np.abs(vectors[:, index].real)
    weights = principal / principal.sum()
    lambda_max = float(values[index].real)
    consistency_index = max(0.0, (lambda_max - n) / (n - 1))
    random_index = {2:0,3:.58,4:.90,5:1.12,6:1.24,7:1.32,8:1.41,9:1.45,10:1.49}[n]
    ratio = consistency_index / random_index if random_index else 0.0
    return {"method": "AHP_eigenvector", "weights": {name: float(weights[i]) for i, name in enumerate(names)},
            "lambda_max": lambda_max, "consistency_index": consistency_index,
            "consistency_ratio": ratio, "status": "consistent" if ratio <= .1 else "inconsistent",
            "limitations": ["Pairwise preferences are user supplied; an inconsistent matrix should be revised before use."]}


def topsis(criteria, alternatives):
    if not isinstance(criteria, list) or not 1 <= len(criteria) <= 12 or not isinstance(alternatives, list) or not 2 <= len(alternatives) <= 20:
        raise ValueError("TOPSIS needs 1-12 criteria and 2-20 alternatives")
    names = [item.get("name") for item in criteria]
    weights = [item.get("weight") for item in criteria]
    if any(not isinstance(x,str) or not x for x in names) or len(set(names)) != len(names) or any(item.get("direction") not in {"benefit","cost"} for item in criteria):
        raise ValueError("TOPSIS criteria need unique names and benefit/cost directions")
    if any(not isinstance(x,(int,float)) or not math.isfinite(x) or x < 0 for x in weights) or not math.isclose(sum(weights),1,abs_tol=1e-6):
        raise ValueError("TOPSIS weights must be nonnegative and sum to 1")
    matrix = []
    for item in alternatives:
        values = item.get("values") or {}
        if not isinstance(item.get("name"),str) or not item["name"] or any(name not in values or not isinstance(values[name],(int,float)) or not math.isfinite(values[name]) for name in names):
            raise ValueError("Each alternative needs finite values for all criteria")
        matrix.append([float(values[name]) for name in names])
    array = np.asarray(matrix)
    norms = np.linalg.norm(array, axis=0)
    normalized = np.divide(array, norms, out=np.zeros_like(array), where=norms!=0) * np.asarray(weights)
    ideal = np.array([normalized[:,i].max() if criteria[i]["direction"] == "benefit" else normalized[:,i].min() for i in range(len(names))])
    anti = np.array([normalized[:,i].min() if criteria[i]["direction"] == "benefit" else normalized[:,i].max() for i in range(len(names))])
    good = np.linalg.norm(normalized - ideal, axis=1)
    bad = np.linalg.norm(normalized - anti, axis=1)
    closeness = np.divide(bad, good + bad, out=np.full(len(alternatives), .5), where=(good+bad)!=0)
    ranking = [{"name": item["name"], "closeness": float(closeness[i]),
                "distance_to_ideal": float(good[i]), "distance_to_anti_ideal": float(bad[i])}
               for i,item in enumerate(alternatives)]
    ranking.sort(key=lambda item: item["closeness"], reverse=True)
    return {"method": "TOPSIS_vector_normalization", "ranking": ranking, "criteria": criteria,
            "limitations": ["Weights and criterion direction are user preferences; closeness is relative to supplied alternatives."]}


def monte_carlo(request):
    """Independent explicit input distributions for a linear outcome; no inferred probability model."""
    inputs = request.get("inputs") or []
    coefficients = request.get("coefficients") or []
    simulations = request.get("simulations", 1000)
    seed = request.get("seed", 42)
    if not 1 <= len(inputs) <= 12 or len(coefficients) != len(inputs) or not isinstance(simulations,int) or not 100 <= simulations <= 5000 or not isinstance(seed,int):
        raise ValueError("Supply 1-12 inputs, matching coefficients, 100-5000 simulations and an integer seed")
    if any(not isinstance(x,(int,float)) or not math.isfinite(x) for x in coefficients):
        raise ValueError("Outcome coefficients must be finite")
    rng = np.random.default_rng(seed)
    draws = []
    assumptions = []
    for item in inputs:
        distribution = item.get("distribution")
        if distribution == "normal":
            mean, std = item.get("mean"), item.get("std")
            if not isinstance(mean,(int,float)) or not isinstance(std,(int,float)) or not math.isfinite(mean) or not math.isfinite(std) or std < 0:
                raise ValueError("Normal inputs require finite mean and nonnegative std")
            draws.append(rng.normal(mean,std,simulations))
        elif distribution == "uniform":
            low, high = item.get("low"), item.get("high")
            if not isinstance(low,(int,float)) or not isinstance(high,(int,float)) or not math.isfinite(low) or not math.isfinite(high) or high < low:
                raise ValueError("Uniform inputs require finite ordered bounds")
            draws.append(rng.uniform(low,high,simulations))
        else:
            raise ValueError("Only explicit normal and uniform inputs are supported")
        assumptions.append({"name": item.get("name"), "distribution": distribution, "parameters": item})
    outcome = np.asarray(coefficients) @ np.asarray(draws)
    return {"method": "independent_input_monte_carlo", "simulations": simulations, "seed": seed,
            "outcome_formula": "sum(coefficient_i * input_i)", "assumptions": assumptions,
            "mean": float(np.mean(outcome)), "median": float(np.median(outcome)),
            "q05": float(np.quantile(outcome,.05)), "q95": float(np.quantile(outcome,.95)),
            "limitations": ["Distributions and coefficients were supplied by the user; independence is assumed.",
                            "Simulated quantiles are conditional on those assumptions and are not validated forecast intervals."]}
