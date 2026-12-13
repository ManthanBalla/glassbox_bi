"""Retraining adapters for forecasting models; register future models here."""
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from agents.forecasting.models import (SeasonalNaiveWrapper, ETSWrapper, ARIMAWrapper,
                                       ProphetWrapper, LightGBMWrapper, ThetaWrapper, LSTMWrapper)


@dataclass(frozen=True)
class ModelSpec:
    column: str
    factory: Callable
    minimum_train: int
    expensive: bool = False


MODELS = {
    "Seasonal Naive": ModelSpec("seasonal_naive", SeasonalNaiveWrapper, 8),
    "ETS (Exponential Smoothing)": ModelSpec("ets_exponential_smoothing", ETSWrapper, 16),
    "ARIMA / SARIMA": ModelSpec("arima___sarima", ARIMAWrapper, 24, True),
    "Prophet": ModelSpec("prophet", ProphetWrapper, 24, True),
    "LightGBM": ModelSpec("lightgbm", LightGBMWrapper, 24),
    "LSTM": ModelSpec("lstm", LSTMWrapper, 36, True),
    "Theta": ModelSpec("theta", ThetaWrapper, 16),
}


def register_model(name, spec):
    if not isinstance(name, str) or not name or not isinstance(spec, ModelSpec):
        raise ValueError("Provide a model name and ModelSpec")
    MODELS[name] = spec
