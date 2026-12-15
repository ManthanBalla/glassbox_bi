"""Local XAI service. The gateway validates ownership before passing paths."""
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from pipeline import explain, seasonal_experiment

app = FastAPI(title="GlassBox-BI XAI Agent", version="1.0.0")
ROOT = Path(__file__).resolve().parents[2]


def internal_path(path, folder):
    resolved = Path(path).resolve()
    if not resolved.is_relative_to((ROOT / folder).resolve()):
        raise ValueError(f"Path outside managed {folder} storage")


class ExplainRequest(BaseModel):
    forecast_dir: str
    processed_dir: str
    model_dir: str
    evaluation_dir: Optional[str] = None
    output_dir: str
    dataset_id: str
    processing_job_id: str
    forecast_run_id: str
    evaluation_run_id: Optional[str] = None
    mode: str = Field(default="standard", pattern="^(quick|standard|advanced)$")


class ExperimentRequest(BaseModel):
    report_path: str
    horizon_step: int
    observation_delta: Optional[float] = None
    desired_forecast: Optional[float] = None


@app.get("/health")
def health():
    return {"status": "healthy", "service": "xai_agent", "version": "1.0.0"}


@app.post("/explain")
def run(request: ExplainRequest):
    try:
        internal_path(request.forecast_dir, "forecasts")
        internal_path(request.processed_dir, "processed")
        internal_path(request.model_dir, "models")
        internal_path(request.output_dir, "xai")
        if request.evaluation_dir:
            internal_path(request.evaluation_dir, "evaluations")
        return {"success": True, "report": explain(request.model_dump())}
    except (ValueError, FileNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/experiment")
def experiment(request: ExperimentRequest):
    try:
        internal_path(request.report_path, "xai")
        return {"success": True, "result": seasonal_experiment(request.model_dump())}
    except (ValueError, FileNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("service:app", host="127.0.0.1", port=int(os.environ.get("XAI_PORT", "8004")))
