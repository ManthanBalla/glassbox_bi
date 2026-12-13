"""Internal Evaluation Agent service. Express supplies authenticated, owned paths."""
import os
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from pipeline import evaluate

app = FastAPI(title="GlassBox-BI Evaluation Agent", version="2.0.0")


class EvaluationRequest(BaseModel):
    forecast_dir: str
    output_dir: str
    forecast_run_id: str
    dataset_id: str
    winner_model: Optional[str] = None
    evaluation_source_path: Optional[str] = None
    preprocessing_recipe: Optional[Dict[str, Any]] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    readiness_score: Optional[float] = None
    quality_score: Optional[float] = None


@app.get("/health")
def health():
    return {"status": "healthy", "service": "evaluation_agent", "version": "2.0.0"}


@app.post("/evaluate")
def run(request: EvaluationRequest):
    try:
        # Internal service is localhost-only. Keep all filesystem selection in Express.
        return {"success": True, "report": evaluate(request.model_dump())}
    except (ValueError, FileNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Evaluation failed; see service logs") from exc


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("service:app", host="127.0.0.1", port=int(os.environ.get("EVALUATION_PORT", "8003")))
