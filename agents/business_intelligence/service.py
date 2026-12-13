"""Local BI service; the Express gateway owns authorization and artifact selection."""
import json
import os
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from analysis import VERSION, describe, fingerprint, load, overview, relationship, write_report
from decisions import ahp_weights, arithmetic_scenario, custom_kpi, linear_optimization, monte_carlo, topsis, weighted_decision
from questions import answer

ROOT = Path(__file__).resolve().parents[2]
app = FastAPI(title="GlassBox-BI Business Intelligence Agent", version="1.0.0")


def managed(path, folder):
    result = Path(path).resolve()
    if not result.is_relative_to((ROOT / folder).resolve()):
        raise ValueError(f"Path is outside managed {folder} storage")
    return result


def read_json(file):
    return json.loads(file.read_text(encoding="utf-8")) if file and file.is_file() else None


def sources(request):
    dataset = managed(request.dataset_path, request.source)
    forecast = None
    evaluation = None
    xai = None
    if request.forecast_dir:
        folder = managed(request.forecast_dir, "forecasts")
        forecast = read_json(folder / "report.json")
        if forecast is None: raise ValueError("Selected forecast report is missing")
        forecast["future_points"] = pd.read_csv(folder / "forecast.csv").replace({float("nan"): None}).to_dict("records")
    if request.evaluation_dir:
        evaluation = read_json(managed(request.evaluation_dir, "evaluations") / "evaluation_report.json")
        if evaluation is None: raise ValueError("Selected evaluation report is missing")
    if request.xai_dir:
        xai = read_json(managed(request.xai_dir, "xai") / "xai_report.json")
        if xai is None: raise ValueError("Selected XAI report is missing")
    ids = {"dataset_id": request.dataset_id, "processed_dataset_id": request.processed_dataset_id,
           "forecast_run_id": request.forecast_run_id, "evaluation_run_id": request.evaluation_run_id,
           "xai_run_id": request.xai_run_id}
    if forecast and (forecast.get("job_id") != request.forecast_run_id or
                     (request.source == "processed" and forecast.get("target_column") not in load(dataset).columns)):
        raise ValueError("Forecast does not match the selected dataset")
    if evaluation and (evaluation.get("forecast_run_id") != request.forecast_run_id or
                       evaluation.get("dataset_id") != request.processed_dataset_id):
        raise ValueError("Evaluation does not match the selected forecast and dataset")
    if xai and (xai.get("forecast_run_id") != request.forecast_run_id or
                xai.get("dataset_id") != request.processed_dataset_id or
                (request.evaluation_run_id and xai.get("evaluation_run_id") != request.evaluation_run_id)):
        raise ValueError("XAI run does not match selected artifacts")
    return dataset, ids, forecast, evaluation, xai


class SourceRequest(BaseModel):
    dataset_path: str
    source: str = Field(pattern="^(uploads|processed)$")
    dataset_id: int
    processed_dataset_id: Optional[str] = None
    forecast_run_id: Optional[str] = None
    evaluation_run_id: Optional[str] = None
    xai_run_id: Optional[str] = None
    forecast_dir: Optional[str] = None
    evaluation_dir: Optional[str] = None
    xai_dir: Optional[str] = None
    expected_sha256: Optional[str] = None


class AnalysisRequest(SourceRequest):
    output_dir: str
    mode: str = Field(default="data", pattern="^(data|predictive|full)$")


class ColumnRequest(SourceRequest):
    column: str


class RelationshipRequest(SourceRequest):
    left: str
    right: str


class QuestionRequest(SourceRequest):
    question: str
    context: dict[str, Any] = Field(default_factory=dict)


class ScenarioRequest(SourceRequest):
    column: str
    change_percent: float


class KpiRequest(SourceRequest):
    expression: str


class DecisionRequest(BaseModel):
    criteria: list[dict[str, Any]]
    alternatives: list[dict[str, Any]]


class OptimizeRequest(BaseModel):
    variables: list[dict[str, Any]]
    objective: list[float]
    constraints: list[dict[str, Any]] = Field(default_factory=list)
    maximize: bool = False


class AhpRequest(BaseModel):
    names: list[str]
    comparisons: list[list[float]]


class SimulationRequest(BaseModel):
    inputs: list[dict[str, Any]]
    coefficients: list[float]
    simulations: int = 1000
    seed: int = 42


def checked(request):
    dataset, ids, forecast, evaluation, xai = sources(request)
    if request.expected_sha256 and fingerprint(dataset) != request.expected_sha256:
        raise ValueError("Dataset changed since this analysis was created")
    return load(dataset), dataset, ids, forecast, evaluation, xai


def execute(callback):
    try:
        return {"success": True, "result": callback()}
    except (ValueError, KeyError, FileNotFoundError, pd.errors.ParserError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/health")
def health():
    return {"status": "healthy", "service": "business_intelligence_agent", "version": VERSION}


@app.post("/analyze")
def analyze(request: AnalysisRequest):
    def run():
        frame, dataset, ids, forecast, evaluation, xai = checked(request)
        output = managed(request.output_dir, "bi")
        report = overview(frame, dataset, request.source, ids, forecast, evaluation, xai)
        report["mode"] = request.mode
        return write_report(report, output)
    return execute(run)


@app.post("/column")
def column(request: ColumnRequest):
    return execute(lambda: describe(checked(request)[0], request.column))


@app.post("/relationship")
def pair(request: RelationshipRequest):
    return execute(lambda: relationship(checked(request)[0], request.left, request.right))


@app.post("/question")
def question(request: QuestionRequest):
    def run():
        frame, _, _, forecast, evaluation, xai = checked(request)
        return answer(frame, request.question, request.context, forecast, evaluation, xai)
    return execute(run)


@app.post("/scenario")
def scenario(request: ScenarioRequest):
    return execute(lambda: arithmetic_scenario(checked(request)[0], request.column, request.change_percent))


@app.post("/kpi")
def kpi(request: KpiRequest):
    return execute(lambda: custom_kpi(checked(request)[0], request.expression))


@app.post("/decision")
def decision(request: DecisionRequest):
    return execute(lambda: weighted_decision(request.criteria, request.alternatives))


@app.post("/optimize")
def optimize(request: OptimizeRequest):
    return execute(lambda: linear_optimization(request.model_dump()))


@app.post("/ahp")
def ahp(request: AhpRequest):
    return execute(lambda: ahp_weights(request.names, request.comparisons))


@app.post("/topsis")
def rank_topsis(request: DecisionRequest):
    return execute(lambda: topsis(request.criteria, request.alternatives))


@app.post("/simulate")
def simulate(request: SimulationRequest):
    return execute(lambda: monte_carlo(request.model_dump()))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("service:app", host="127.0.0.1", port=int(os.environ.get("BI_PORT", "8005")))
