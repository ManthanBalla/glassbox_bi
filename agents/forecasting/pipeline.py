"""
10-Step Time-Series Forecasting Pipeline for GlassBox-BI Forecasting Agent.
Executes the portfolio of 7 models, chronological holdout evaluation, model selection,
full refit with 80%/95% prediction intervals, explainability audit logging, and XAI artifact export.
"""

import hashlib
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[2]))
from agents.lineage import sha,require
import os
import json
import logging
import time
import importlib.util
from typing import Dict, Any, Optional, List, Tuple
import numpy as np
import pandas as pd
import joblib

from metrics import evaluate_forecast, METRIC_DEFINITIONS
from models import (
    BaseModelWrapper,
    SeasonalNaiveWrapper,
    ETSWrapper,
    ARIMAWrapper,
    ProphetWrapper,
    LightGBMWrapper,
    LSTMWrapper,
    ThetaWrapper
)

logger = logging.getLogger("forecasting_pipeline")


class ForecastingPipeline:
    def __init__(
        self,
        file_path: str,
        date_column: str,
        target_column: str,
        frequency: str,
        user_id: str,
        job_id: str,
        horizon: int = 12,
        selected_models: Optional[List[str]] = None,
        ranking_metric: str = "rmse",
        holdout_percent: float = 0.20,
        holdout_strategy: str = "percentage",
        holdout_count: Optional[int] = None,
        confidence_levels: Optional[List[float]] = None,
        output_dir: Optional[str] = None,
        models_dir: Optional[str] = None,
        evaluation_file_path: Optional[str] = None,
        preprocessing_recipe: Optional[Dict[str, Any]] = None,
        preprocessing_contract: Optional[Dict[str, Any]] = None
    ):
        self.file_path = os.path.abspath(file_path)
        self.date_column = date_column
        self.target_column = target_column
        freq_raw = (frequency or "D").upper()
        if freq_raw in ["M", "MONTHLY"]:
            self.frequency = "MS"
        elif freq_raw in ["W", "WEEKLY"]:
            self.frequency = "W"
        elif freq_raw in ["Q", "QUARTERLY"]:
            self.frequency = "QS"
        elif freq_raw in ["Y", "YEARLY", "A", "ANNUAL"]:
            self.frequency = "YS"
        elif freq_raw in ["D", "DAILY"]:
            self.frequency = "D"
        elif freq_raw in ["H", "HOURLY"]:
            self.frequency = "h"
        else:
            self.frequency = freq_raw
        self.user_id = str(user_id)
        self.job_id = str(job_id)
        self.horizon = int(horizon)
        default_models = ["Seasonal Naive", "ETS (Exponential Smoothing)", "ARIMA / SARIMA", "Prophet", "LightGBM", "LSTM", "Theta"]
        self.selected_models = list(dict.fromkeys(["Seasonal Naive"] + (default_models if selected_models is None else selected_models)))
        self.ranking_metric = ranking_metric.lower()
        if self.ranking_metric not in ("rmse", "mae", "mape", "smape", "wape", "mase", "mse"):
            raise ValueError("Ranking metric must be a supported lower-is-better error measure.")
        self.holdout_percent = float(holdout_percent)
        self.holdout_strategy = holdout_strategy
        self.holdout_count = int(holdout_count) if holdout_count is not None else None
        if self.holdout_strategy not in ("percentage", "count", "horizon"):
            raise ValueError("Holdout strategy must be percentage, count, or horizon.")
        if not 0 < self.holdout_percent < 1:
            raise ValueError("Holdout percentage must be between 0 and 1.")
        self.confidence_levels = sorted(set(confidence_levels if confidence_levels is not None else [0.80, 0.95]))
        if not self.confidence_levels or any(level not in (0.80, 0.95) for level in self.confidence_levels):
            raise ValueError("Prediction bounds must include 80%, 95%, or both.")
        self.requested_horizon = self.horizon

        # Directory destinations
        self.output_dir = os.path.abspath(output_dir) if output_dir else os.path.abspath(os.path.join("forecasts", self.user_id, self.job_id))
        self.models_dir = os.path.abspath(models_dir) if models_dir else os.path.abspath(os.path.join("models", self.user_id, self.job_id))
        self.evaluation_file_path = evaluation_file_path
        self.preprocessing_recipe = preprocessing_recipe or {}
        self.preprocessing_contract = preprocessing_contract or {}
        self.group_options=None
        self.feature_options=None
        self.external=None
        self.feature_contract={}
        self.evaluation_note = "Legacy processed dataset used for evaluation. Historical preprocessing may have used future holdout information."

        # Runtime State
        self.df: Optional[pd.DataFrame] = None
        self.seasonal_period: int = 1
        self.actions: List[Dict[str, Any]] = []
        self.step_counter: int = 0
        self.validation_result: Dict[str, Any] = {}
        self.eligibility_results: Dict[str, Dict[str, Any]] = {}
        self.train_df: Optional[pd.DataFrame] = None
        self.holdout_df: Optional[pd.DataFrame] = None
        self.holdout_predictions: Dict[str, np.ndarray] = {}
        self.model_results: List[Dict[str, Any]] = []
        self.winner_model_name: Optional[str] = None
        self.winner_model_obj: Optional[BaseModelWrapper] = None
        self.future_forecast_df: Optional[pd.DataFrame] = None
        self.warnings: List[str] = []
        self.features_engineered: List[str] = []
        self.seasonal_evidence: Dict[str, Any] = {}
        self.baseline_model_name = "Seasonal Naive"
        self.holdout_model_obj: Optional[BaseModelWrapper] = None
        self.final_model_obj: Optional[BaseModelWrapper] = None
        self.effective_holdout_count: Optional[int] = None

    def _log_action(self, step_name: str, action: str, description: str, model_name: Optional[str] = None):
        self.step_counter += 1
        entry = {
            "step_order": self.step_counter,
            "step_name": step_name,
            "model_name": model_name,
            "action": action,
            "description": description,
            "timestamp": time.time()
        }
        self.actions.append(entry)
        logger.info(f"[{step_name}] {description}")

    def _set_progress(self, stage: str,model=None):
        if (Path(self.output_dir)/".cancelled").exists() or (getattr(self,"group_identity",None) and (Path(self.output_dir).parent.parent/".cancelled").exists()):
            raise RuntimeError("Run cancelled")
        os.makedirs(self.output_dir, exist_ok=True)
        with open(os.path.join(self.output_dir, "progress.json"), "w", encoding="utf-8") as handle:
            json.dump({"stage":stage,"model":model},handle)

    def requested_holdout_count(self, observations: int) -> int:
        if self.holdout_strategy == "percentage":
            return int(np.ceil(observations * self.holdout_percent))
        if self.holdout_strategy == "count":
            if self.holdout_count is None or self.holdout_count < 1:
                raise ValueError("Fixed holdout requires a positive observation count.")
            return self.holdout_count
        return self.requested_horizon

    # =========================================================================
    # STEP 1: LOAD
    # =========================================================================
    def step1_load(self) -> pd.DataFrame:
        if not os.path.exists(self.file_path):
            raise FileNotFoundError(f"Cleaned dataset not found at {self.file_path}")

        # Path traversal safeguard
        real_path = os.path.realpath(self.file_path)
        if not os.path.isfile(real_path):
            raise ValueError("Invalid file path provided.")

        for name,expected in (self.preprocessing_contract.get("artifact_hashes") or {}).items():
            if Path(name).name!=name:
                raise ValueError("Invalid processing manifest")
            require(Path(real_path).parent/name,expected)
        if self.preprocessing_contract.get("user_id") is not None and str(self.preprocessing_contract["user_id"])!=str(self.user_id):
            raise ValueError("Processing owner mismatch")
        df = pd.read_csv(real_path)

        if self.date_column not in df.columns:
            raise ValueError(f"Specified date column '{self.date_column}' not found in dataset. Available: {list(df.columns)}")
        if self.target_column not in df.columns:
            raise ValueError(f"Specified target column '{self.target_column}' not found in dataset. Available: {list(df.columns)}")

        # Parse date and sort
        df[self.date_column] = pd.to_datetime(df[self.date_column], errors="coerce")
        invalid_date_count = int(df[self.date_column].isna().sum())
        if invalid_date_count:
            raise ValueError(f"Date column contains {invalid_date_count} invalid dates. Reprocess the dataset before forecasting.")
        df = df.sort_values(by=self.date_column).reset_index(drop=True)
        df[self.target_column] = pd.to_numeric(df[self.target_column], errors="coerce")

        if df.empty:
            raise ValueError("Dataset contains no dated observations. Review the date column and preprocessing output.")

        self.df = df
        start_dt = str(df[self.date_column].iloc[0].date())
        end_dt = str(df[self.date_column].iloc[-1].date())
        total_rows = len(df)

        self._log_action(
            step_name="LOAD",
            action="dataset_loaded",
            description=f"Loaded cleaned time-series dataset with {total_rows} observations from {start_dt} to {end_dt} at frequency '{self.frequency}'."
        )
        return df

    # =========================================================================
    # STEP 2: TIME-SERIES VALIDATION
    # =========================================================================
    def step2_validate(self) -> Dict[str, Any]:
        if self.df is None:
            self.step1_load()
        df = self.df
        total_rows = len(df)

        # Seasonal evidence is assessed after the chronological split.
        freq_prefix = self.frequency[0] if self.frequency else "D"
        self.seasonal_period = 1

        errors = []
        warnings = []

        # Check unique dates
        if df[self.date_column].duplicated().any():
            errors.append("Duplicate timestamps detected in chronological index.")
        expected_dates = pd.date_range(df[self.date_column].iloc[0], df[self.date_column].iloc[-1], freq=self.frequency)
        missing_periods = max(0, len(expected_dates) - df[self.date_column].nunique())
        regular_frequency = missing_periods == 0 and len(expected_dates) == total_rows
        if not regular_frequency:
            warnings.append(f"Calendar frequency has {missing_periods} missing periods or off-cycle dates. Review the preprocessing alignment.")

        # Check target nulls
        null_count = int(df[self.target_column].isnull().sum())
        if null_count > 0:
            if self.evaluation_file_path and os.path.isfile(self.evaluation_file_path):
                warnings.append(f"Target has {null_count} unobserved periods. Training imputation will be fitted after the chronological split; holdout gaps will not be scored.")
            else:
                errors.append(f"Target column '{self.target_column}' contains {null_count} null/missing values.")

        # Check target constant
        target_std = float(df[self.target_column].std()) if total_rows > 1 else 0.0
        if target_std == 0.0 or np.isnan(target_std):
            errors.append(f"Target column '{self.target_column}' is constant with zero variance.")

        requested_holdout = self.requested_holdout_count(total_rows)
        if requested_holdout >= total_rows - 1:
            errors.append(f"Requested {requested_holdout} holdout observations leave fewer than two training observations from {total_rows} total. Reduce the holdout; no setting was changed automatically.")
        if total_rows < 24:
            warnings.append(f"Short history ({total_rows} rows): only simple models may be eligible.")
        elif total_rows < 50:
            warnings.append(f"Small sample size ({total_rows} rows). Models may experience reduced statistical reliability below 50 observations.")

        # Check maximum horizon vs history
        max_allowed_horizon = max(3, int(total_rows * 0.5))
        if self.horizon > max_allowed_horizon:
            warnings.append(f"Requested horizon ({self.horizon}) exceeds half of history ({total_rows}); uncertainty may be high. The request is preserved.")

        # Suggested horizon by frequency
        suggested_horizons = {"D": 30, "W": 12, "M": 12, "Q": 4, "Y": 3}
        suggested_horizon = suggested_horizons.get(freq_prefix, 12)
        suggested_horizon = min(suggested_horizon, max_allowed_horizon)

        is_valid = len(errors) == 0
        status = "pass" if is_valid and len(warnings) == 0 else ("warn" if is_valid else "fail")
        self.warnings.extend(warning for warning in warnings if warning not in self.warnings)

        self.validation_result = {
            "status": status,
            "is_valid": is_valid,
            "total_rows": total_rows,
            "seasonal_period": self.seasonal_period,
            "requested_holdout_observations": requested_holdout,
            "holdout_strategy": self.holdout_strategy,
            "effective_holdout_percent": round(100 * requested_holdout / total_rows, 2) if total_rows else None,
            "suggested_horizon": suggested_horizon,
            "errors": errors,
            "warnings": warnings,
            "checks": {
                "valid_dates": True,
                "unique_dates": not df[self.date_column].duplicated().any(),
                "regular_frequency": regular_frequency,
                "missing_periods": missing_periods,
                "complete_target": null_count == 0,
                "target_variation": bool(target_std > 0 and np.isfinite(target_std)),
                "sufficient_history": total_rows >= 24
            },
            "horizon_adjusted": self.horizon != self.requested_horizon,
            "requested_horizon": self.requested_horizon,
            "effective_horizon": self.horizon
        }

        if not is_valid:
            err_msg = "; ".join(errors)
            self._log_action(
                step_name="TIME_SERIES_VALIDATION",
                action="validation_failed",
                description=f"Time-series validation failed: {err_msg}"
            )
            raise ValueError(f"Time-series validation failed: {err_msg}")

        warn_desc = f" ({'; '.join(warnings)})" if warnings else ""
        self._log_action(
            step_name="TIME_SERIES_VALIDATION",
            action="validation_passed",
            description=f"Time-series validation completed for {total_rows} chronological observations.{warn_desc}"
        )
        return self.validation_result

    # =========================================================================
    # STEP 3: MODEL ELIGIBILITY CHECK
    # =========================================================================
    def detect_training_seasonality(self) -> Dict[str, Any]:
        if self.train_df is None:
            self.step5_split()
        y = pd.to_numeric(self.train_df[self.target_column], errors="coerce").to_numpy(dtype=float)
        n = len(y)
        prefix = self.frequency.upper()[0]
        spacing = self.train_df[self.date_column].diff().dropna().dt.total_seconds().median() / 86400 if n > 1 else np.nan
        candidates = []
        if prefix == "H":
            candidates = [24, 168]
        elif prefix == "B":
            candidates = [5]
        elif prefix == "D":
            candidates = [7]
        elif prefix in ("W", "M", "Q") and np.isfinite(spacing) and spacing > 0:
            candidates = [max(2, round(365.2425 / spacing))]
        candidates = [lag for lag in candidates if n >= 2 * lag and lag > 1]
        t = np.arange(n, dtype=float)
        detrended = y - np.polyval(np.polyfit(t, y, 1), t) if n >= 8 else y
        evidence = []
        for lag in candidates:
            left, right = detrended[:-lag], detrended[lag:]
            strength = float(np.corrcoef(left, right)[0, 1]) if np.std(left) > 1e-12 and np.std(right) > 1e-12 else None
            evidence.append({"period": lag, "strength": round(strength, 4) if strength is not None and np.isfinite(strength) else None,
                             "training_cycles": round(n / lag, 2)})
        supported = [item for item in evidence if item["strength"] is not None and item["strength"] >= .35]
        chosen = max(supported, key=lambda item: item["strength"]) if supported else None
        self.seasonal_period = chosen["period"] if chosen else 1
        self.seasonal_evidence = {"frequency": self.frequency, "training_observations": n,
                                  "anchor": self.frequency.split("-", 1)[1] if "-" in self.frequency else None,
                                  "candidates": evidence, "detected_period": chosen["period"] if chosen else None,
                                  "seasonal_strength": chosen["strength"] if chosen else None,
                                  "decision": "Training-only detrended lag correlation >= 0.35 with at least two cycles" if chosen else "No candidate met the two-cycle and strength requirements; use nonseasonal configuration"}
        self._log_action("SEASONALITY", "training_only_detection", self.seasonal_evidence["decision"])
        return self.seasonal_evidence

    def step3_check_eligibility(self) -> Dict[str, Dict[str, Any]]:
        if not self.validation_result:
            self.step2_validate()
        if self.train_df is None:
            self.step5_split()
        if not self.seasonal_evidence:
            self.detect_training_seasonality()
        N = len(self.train_df)
        m = self.seasonal_period
        eligibility = {}

        # 1. Seasonal Naive
        eligibility["Seasonal Naive"] = {
            "eligible": True,
            "status": "ok",
            "reason": f"{'Seasonal naive' if m > 1 else 'Naive'} baseline using training-only seasonal evidence (m={m})."
        }

        # 2. ETS
        if m > 1 and N >= 2 * m:
            ets_reason = f"Eligible: {N} rows provide at least 2 full seasonal cycles ({2 * m} needed) for additive trend and seasonal components."
        else:
            ets_reason = f"Eligible: using non-seasonal trend smoothing because {N} rows is less than 2 seasonal cycles ({2 * m} needed)."
        if N < 8:
            ets_reason = f"ETS skipped: requires at least 8 training observations, found {N}."
        eligibility["ETS (Exponential Smoothing)"] = {
            "eligible": N >= 8,
            "status": "ok" if N >= 8 else "skipped",
            "reason": ets_reason
        }

        # 3. ARIMA / SARIMA
        if m > 1 and N >= 2 * m and m <= 52:
            arima_reason = f"Eligible: {N} observations sufficient for seasonal SARIMA order search."
        else:
            arima_reason = f"Eligible: using non-seasonal ARIMA order search (p,d,q) based on AIC."
        if N < 8:
            arima_reason = f"ARIMA skipped: requires at least 8 training observations, found {N}."
        eligibility["ARIMA / SARIMA"] = {
            "eligible": N >= 8,
            "status": "ok" if N >= 8 else "skipped",
            "reason": arima_reason
        }

        # 4. Prophet
        if N < 30:
            eligibility["Prophet"] = {
                "eligible": False,
                "status": "skipped",
                "reason": f"Prophet skipped: requires at least 30 observations to fit Bayesian changepoint priors reliably, found {N}."
            }
        elif m > 1 and N < 2 * m:
            eligibility["Prophet"] = {
                "eligible": False,
                "status": "skipped",
                "reason": f"Prophet skipped: only {N} observations, at least {2 * m} needed for 2 full seasonal cycles."
            }
        else:
            eligibility["Prophet"] = {
                "eligible": True,
                "status": "ok",
                "reason": f"Eligible: {N} observations sufficient to model Bayesian trend and seasonal components."
            }

        # 5. LightGBM
        if N < max(50, m + 5):
            eligibility["LightGBM"] = {
                "eligible": False,
                "status": "skipped",
                "reason": f"LightGBM skipped: requires at least {max(50, m + 5)} training observations for lags and fitting, found {N}."
            }
        else:
            eligibility["LightGBM"] = {
                "eligible": True,
                "status": "ok",
                "reason": f"Eligible: {N} observations sufficient for recursive gradient boosting with engineered lag and rolling features."
            }

        # 6. LSTM: the training slice must contain a 24-step window plus 12 targets.
        training_rows = N
        if importlib.util.find_spec("torch") is None:
            eligibility["LSTM"] = {
                "eligible": False,
                "status": "unavailable",
                "reason": "LSTM unavailable: PyTorch is not installed in the forecasting service environment."
            }
        elif training_rows < 36:
            eligibility["LSTM"] = {
                "eligible": False,
                "status": "skipped",
                "reason": f"LSTM skipped: {training_rows} training observations after holdout; at least 36 needed for a 24-step window and 12 training targets."
            }
        else:
            eligibility["LSTM"] = {
                "eligible": True,
                "status": "ok",
                "reason": f"Eligible: {training_rows} chronological training observations support a 24-step window and at least 12 training targets."
            }

        # 7. Theta
        if "Theta" not in self.selected_models:
            eligibility["Theta"] = {
                "eligible": False,
                "status": "skipped",
                "reason": "Theta skipped: disabled by user configuration."
            }
        elif N < 12:
            eligibility["Theta"] = {
                "eligible": False,
                "status": "skipped",
                "reason": f"Theta skipped: series too short ({N} observations, minimum 12 required)."
            }
        else:
            eligibility["Theta"] = {
                "eligible": True,
                "status": "ok",
                "reason": f"Eligible: decomposing series into dual curvature and trend lines with period m={m}."
            }

        for model_name, decision in eligibility.items():
            required = {"Seasonal Naive": max(2, m), "ETS (Exponential Smoothing)": 8,
                        "ARIMA / SARIMA": 8, "Prophet": 30, "LightGBM": max(50, m + 5),
                        "LSTM": 36, "Theta": 12}[model_name]
            decision.update({"required_observations": required, "available_training_observations": N,
                             "seasonal_period": m, "configuration": "seasonal" if m > 1 else "nonseasonal"})
            if model_name not in self.selected_models:
                decision.update({"eligible": False, "status": "skipped", "reason": "Skipped: not selected for this forecasting run."})

        self.eligibility_results = eligibility

        for m_name, info in eligibility.items():
            action = "model_eligible" if info["eligible"] else "model_skipped"
            self._log_action(
                step_name="MODEL_ELIGIBILITY",
                model_name=m_name,
                action=action,
                description=info["reason"]
            )

        return eligibility

    # =========================================================================
    # STEP 4: FEATURE ENGINEERING (LightGBM only)
    # =========================================================================
    def step4_feature_engineering_info(self) -> List[str]:
        m = self.seasonal_period
        features = [
            "lag_1 (y_{t-1})",
            "lag_2 (y_{t-2})",
            "lag_3 (y_{t-3})",
            f"lag_m (y_{{t-{m}}})",
            "roll_mean_3 (backward 3-period rolling average on y_{t-1})",
            "roll_std_3 (backward 3-period rolling std on y_{t-1})",
            "calendar_month (1-12)",
            "calendar_quarter (1-4)",
            "calendar_dayofweek (0-6)",
            "is_month_end (binary indicator)",
            "time_index (monotonically increasing integer)"
        ]
        self.features_engineered = features
        if "LightGBM" in self.selected_models and self.eligibility_results.get("LightGBM", {}).get("eligible"):
            self._log_action(
                step_name="FEATURE_ENGINEERING",
                model_name="LightGBM",
                action="features_described",
                description="LightGBM will use backward-looking lag, rolling, and calendar features."
            )
        return features

    # =========================================================================
    # STEP 5: CHRONOLOGICAL SPLIT
    # =========================================================================
    def step5_split(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        df = self.df
        N = len(df)
        
        H = self.requested_holdout_count(N)
        if H < 1 or H >= N - 1:
            raise ValueError(f"Requested holdout of {H} observations is infeasible for {N} observations; at least two training observations are required.")
        self.effective_holdout_count = H

        train_size = N - H
        self.train_df = df.iloc[:train_size].copy().reset_index(drop=True)
        self.holdout_df = df.iloc[train_size:].copy().reset_index(drop=True)

        if self.evaluation_file_path and os.path.isfile(self.evaluation_file_path):
            source = pd.read_csv(self.evaluation_file_path)
            source[self.date_column] = pd.to_datetime(source[self.date_column], errors="coerce")
            source[self.target_column] = pd.to_numeric(source[self.target_column], errors="coerce")
            source = source.dropna(subset=[self.date_column]).drop_duplicates(subset=[self.date_column])
            source = df[[self.date_column]].merge(source[[self.date_column, self.target_column]], on=self.date_column, how="left")
            training_target = source[self.target_column].iloc[:train_size].copy()
            if training_target.notna().sum() < 2:
                raise ValueError("The training period has too few observed target values for forecasting.")
            # Only the training slice contributes to fitted imputation and outlier bounds.
            training_target = (training_target.ffill() if self.preprocessing_recipe.get("imputation_strategy") == "forward_fill" else training_target.interpolate(method="linear")).ffill().bfill()
            if self.preprocessing_recipe.get("outlier_action") == "cap" and len(training_target) >= 10:
                if self.preprocessing_recipe.get("outlier_method") == "zscore":
                    center, spread = training_target.mean(), training_target.std()
                    lower, upper = center - 3 * spread, center + 3 * spread
                elif self.preprocessing_recipe.get("outlier_method") in ("modified_zscore", "mad"):
                    center = training_target.median()
                    spread = (training_target - center).abs().median()
                    lower, upper = center - (3.5 / .6745) * spread, center + (3.5 / .6745) * spread
                else:
                    q1, q3 = training_target.quantile(.25), training_target.quantile(.75)
                    lower, upper = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
                if pd.notna(lower) and pd.notna(upper) and lower < upper:
                    training_target = training_target.clip(lower, upper)
            self.train_df[self.target_column] = training_target.to_numpy()
            self.holdout_df[self.target_column] = source[self.target_column].iloc[train_size:].to_numpy()
            self.evaluation_note = "Holdout evaluation uses observed targets from evaluation_source.csv. Imputation and optional capping are fitted on training dates only; missing holdout targets are excluded from scoring."
            self._log_action("EVALUATION_PREPROCESSING", "train_only", self.evaluation_note)

        train_start = self.train_df[self.date_column].iloc[0].isoformat()
        train_end = self.train_df[self.date_column].iloc[-1].isoformat()
        holdout_start = self.holdout_df[self.date_column].iloc[0].isoformat()
        holdout_end = self.holdout_df[self.date_column].iloc[-1].isoformat()

        self._log_action(
            step_name="CHRONOLOGICAL_SPLIT",
            action="dataset_split",
            description=f"Chronological {self.holdout_strategy} holdout: {train_size} training periods ({train_start} to {train_end}) and {H} holdout periods ({holdout_start} to {holdout_end}), {100 * H / N:.2f}% effective. Horizon {self.horizon} is independent. No data shuffled."
        )
        return self.train_df, self.holdout_df

    # =========================================================================
    # STEP 6 & 7: TRAIN & EVALUATE HOLDOUT
    # =========================================================================
    def step6_train_and_evaluate(self) -> List[Dict[str, Any]]:
        if self.train_df is None or self.holdout_df is None:
            self.step5_split()

        train_series = self.train_df[self.target_column]
        train_dates = self.train_df[self.date_column]
        holdout_actuals = np.asarray(self.holdout_df[self.target_column].values, dtype=float)
        observed_mask = np.isfinite(holdout_actuals)
        if not observed_mask.any():
            raise ValueError("The holdout period has no observed target values for evaluation.")
        H = len(holdout_actuals)
        m = self.seasonal_period
        freq = self.frequency

        # Model instantiations
        candidates: List[BaseModelWrapper] = [
            SeasonalNaiveWrapper(),
            ETSWrapper(),
            ARIMAWrapper(),
            ProphetWrapper(),
            LightGBMWrapper(),
            LSTMWrapper(),
            ThetaWrapper()
        ]

        results = []

        for model in candidates:
            m_name = model.name
            elig = self.eligibility_results.get(m_name, {"eligible": True, "reason": "Eligible"})

            if not elig["eligible"]:
                results.append({
                    "model_name": m_name,
                    "status": "skipped",
                    "skip_reason": elig["reason"],
                    "mae": None, "rmse": None, "mape": None, "smape": None, "mase": None,
                    "beats_baseline": False,
                    "train_seconds": 0.0,
                    "hyperparameters": {},
                    "rank": 999
                })
                continue

            # Model is eligible: train and predict
            try:
                t0 = time.time()
                self._set_progress("training",m_name)
                if isinstance(model,LightGBMWrapper):
                    model.external=self.external
                model.fit(train_series, train_dates, freq, m)
                preds = model.predict(H)
                fit_secs = time.time() - t0

                if len(preds) != H:
                    raise ValueError(f"Model {m_name} returned {len(preds)} predictions, expected {H}")

                self.holdout_predictions[m_name] = preds

                # Evaluate metrics
                metrics = evaluate_forecast(
                    actual=holdout_actuals[observed_mask],
                    predicted=preds[observed_mask],
                    train_series=train_series.values,
                    seasonal_period=m
                )

                res_entry = {
                    "model_name": m_name,
                    "status": "ok",
                    "skip_reason": None,
                    **{key: value for key, value in metrics.items() if key != "metric_definitions"},
                    "excluded_observations": H - int(observed_mask.sum()),
                    "train_seconds": round(model.fit_time_seconds, 3),
                    "predict_seconds": round(max(0, fit_secs - model.fit_time_seconds), 3),
                    "hyperparameters": model.hyperparameters,
                    "model_instance": model
                }
                results.append(res_entry)

                self._log_action(
                    step_name="TRAIN_AND_EVALUATE",
                    model_name=m_name,
                    action="model_evaluated",
                    description=f"{m_name} trained in {round(fit_secs, 2)}s. Holdout RMSE: {metrics['rmse']}, MAE: {metrics['mae']}, sMAPE: {metrics['smape']}%, MASE: {metrics['mase']}. Baseline comparison follows after all candidates finish."
                )

            except Exception as e:
                logger.error(f"Error training {m_name}: {e}", exc_info=True)
                results.append({
                    "model_name": m_name,
                    "status": "failed",
                    "skip_reason": f"Execution failed: {str(e)}",
                    "mae": None, "rmse": None, "mape": None, "smape": None, "mase": None,
                    "beats_baseline": False,
                    "train_seconds": 0.0,
                    "hyperparameters": {},
                    "rank": 999
                })
                self._log_action(
                    step_name="TRAIN_AND_EVALUATE",
                    model_name=m_name,
                    action="model_failed",
                    description=f"{m_name} failed during holdout training: {str(e)}"
                )

        baseline = next((entry for entry in results if entry["model_name"] == self.baseline_model_name and entry["status"] == "ok"), None)
        baseline_error = baseline.get(self.ranking_metric) if baseline else None
        for entry in results:
            score = entry.get(self.ranking_metric)
            comparable = entry["status"] == "ok" and score is not None and baseline_error is not None
            is_baseline = entry["model_name"] == self.baseline_model_name
            tolerance = max(1e-9, abs(baseline_error or 0) * 1e-9)
            tie = bool(comparable and abs(score - baseline_error) <= tolerance)
            entry.update({"baseline_model": self.baseline_model_name, "baseline_metric_value": baseline_error,
                          "model_metric_value": score, "baseline_improvement_percent":
                          round(100 * (baseline_error - score) / baseline_error, 4) if comparable and baseline_error > 0 else None,
                          "beats_baseline": bool(comparable and not is_baseline and score < baseline_error - tolerance),
                          "is_baseline": is_baseline, "baseline_tie": tie,
                          "comparison_eligible": bool(comparable)})
        self.model_results = results
        return results

    # =========================================================================
    # STEP 8: MODEL COMPARISON & SELECTION
    # =========================================================================
    def step8_select_winner(self) -> Dict[str, Any]:
        valid_results = [r for r in self.model_results if r["status"] == "ok" and r[self.ranking_metric] is not None]

        if not valid_results:
            raise RuntimeError("No forecasting model could be successfully fitted to this dataset. Review target values, history length, frequency, and model selection.")

        # Rank ascending by the chosen metric (lowest error wins)
        valid_results.sort(key=lambda x: (x[self.ranking_metric], x["model_name"] != self.baseline_model_name, x["model_name"]))

        for rank, r in enumerate(valid_results, start=1):
            r["rank"] = rank

        # Non-trained models receive trailing ranks
        for r in self.model_results:
            if r["status"] != "ok":
                r["rank"] = len(valid_results) + 1

        winner = valid_results[0]
        self.winner_model_name = winner["model_name"]
        self.winner_model_obj = winner.get("model_instance")
        self.holdout_model_obj = self.winner_model_obj

        # Baseline check warning
        baseline_model = next((r for r in valid_results if r["model_name"] == self.baseline_model_name), None)
        any_beat_baseline = any(r.get("beats_baseline") for r in valid_results)

        if not any_beat_baseline and len(valid_results) > 1:
            warn_text = f"{self.baseline_model_name} remained strongest on holdout {self.ranking_metric.upper()}; a more complex model was not forced to win."
            self.warnings.append(warn_text)
            self._log_action(
                step_name="MODEL_SELECTION",
                action="baseline_warning",
                description=warn_text
            )

        winner_metric_val = winner[self.ranking_metric]
        winner_mase = winner["mase"]
        winner_reason = (
            f"{winner['model_name']} achieved the best holdout performance with {self.ranking_metric.upper()} {winner_metric_val} "
            f"(MASE: {winner_mase}), ranking 1st of {len(valid_results)} successfully evaluated models."
        )

        self._log_action(
            step_name="MODEL_SELECTION",
            model_name=self.winner_model_name,
            action="winner_selected",
            description=winner_reason
        )

        return winner

    # =========================================================================
    # STEP 9: REFIT & FORECAST
    # =========================================================================
    def step9_refit_and_forecast(self) -> pd.DataFrame:
        if not self.winner_model_name:
            self.step8_select_winner()

        full_series = self.df[self.target_column].copy()
        if full_series.isna().any():
            full_series = (full_series.ffill() if self.preprocessing_recipe.get("imputation_strategy") == "forward_fill"
                           else full_series.interpolate(method="linear")).ffill().bfill()
            self._log_action("REFIT_PREPROCESSING", "fit_full_history",
                             "Filled unobserved target periods from the complete observed history for the final refit; holdout scores still use observed values only.")
        full_dates = self.df[self.date_column]
        freq = self.frequency
        m = self.seasonal_period
        H = self.horizon

        # Re-instantiate a fresh instance of the winning model for full refit
        winner_class_map = {
            "Seasonal Naive": SeasonalNaiveWrapper,
            "ETS (Exponential Smoothing)": ETSWrapper,
            "ARIMA / SARIMA": ARIMAWrapper,
            "Prophet": ProphetWrapper,
            "LightGBM": LightGBMWrapper,
            "LSTM": LSTMWrapper,
            "Theta": ThetaWrapper
        }

        if self.winner_model_name not in winner_class_map:
            raise ValueError(f"Cannot refit unknown selected model: {self.winner_model_name}")
        model_cls = winner_class_map[self.winner_model_name]
        final_model = model_cls()
        if self.holdout_model_obj and self.winner_model_name in ("ARIMA / SARIMA","Prophet","ETS (Exponential Smoothing)"):
            final_model.fixed_configuration=self.holdout_model_obj.hyperparameters

        t0 = time.time()
        if isinstance(final_model,LightGBMWrapper):
            final_model.external=self.external
            final_model.fixed_configuration=self.holdout_model_obj.hyperparameters
        final_model.fit(full_series, full_dates, freq, m)
        refit_time = time.time() - t0

        point_preds = final_model.predict(H)
        lower_80, upper_80 = final_model.predict_interval(H, level=0.80) if 0.80 in self.confidence_levels else (np.full(H, np.nan), np.full(H, np.nan))
        lower_95, upper_95 = final_model.predict_interval(H, level=0.95) if 0.95 in self.confidence_levels else (np.full(H, np.nan), np.full(H, np.nan))
        interval_status = {}
        for level, lower, upper in ((0.80, lower_80, upper_80), (0.95, lower_95, upper_95)):
            if level not in self.confidence_levels:
                continue
            lower, upper = np.asarray(lower, dtype=float), np.asarray(upper, dtype=float)
            if lower.shape != (H,) or upper.shape != (H,):
                raise ValueError(f"{self.winner_model_name} returned malformed {level:.0%} interval bounds.")
            finite = np.isfinite(lower) & np.isfinite(upper)
            if finite.any() and (not finite.all() or np.any(lower > upper)):
                raise ValueError(f"{self.winner_model_name} returned invalid {level:.0%} interval bounds.")
            interval_status[str(int(level * 100))] = "available" if finite.all() else "unsupported"
        if "unsupported" in interval_status.values():
            warning = f"{self.winner_model_name} does not provide calibrated prediction intervals; unsupported bounds are blank."
            self.warnings.append(warning)
            self._log_action("PREDICTION_INTERVALS", "unsupported", warning, self.winner_model_name)
        if interval_status.get("80")==interval_status.get("95")=="available":
            lower_95=np.minimum(lower_95,lower_80)
            upper_95=np.maximum(upper_95,upper_80)
        self.interval_evidence=getattr(final_model,"interval_evidence",[])
        self.interval_status = interval_status
        self.interval_method = {
            "Seasonal Naive": "Empirical absolute seasonal errors with at least 20 spaced origins per lead, otherwise approximate normal residual bounds or unavailable. Serial dependence and preprocessing prevent coverage guarantees.",
            "ETS (Exponential Smoothing)": "training residual standard deviation times square-root lead; approximate, uncalibrated",
            "ARIMA / SARIMA": "statsmodels forecast confidence interval under fitted SARIMA assumptions",
            "Prophet": "Prophet native predictive interval at requested level",
            "Theta": "statsmodels Theta prediction interval under fitted model assumptions",
            "LightGBM": "unsupported; no independent recursive forecast calibration",
            "LSTM": "unsupported; no independent recursive forecast calibration",
        }[self.winner_model_name]

        # Generate future dates
        last_dt = full_dates.iloc[-1]
        future_dates = pd.date_range(start=last_dt, periods=H + 1, freq=freq)[1:]
        date_strs = [pd.Timestamp(d).isoformat() for d in future_dates]

        forecast_df = pd.DataFrame({
            "date": date_strs,
            "forecast": point_preds,
            "lower_80": lower_80,
            "upper_80": upper_80,
            "lower_95": lower_95,
            "upper_95": upper_95
        })

        self.future_forecast_df = forecast_df
        self.final_model_obj = final_model
        self.winner_model_obj = final_model

        self._log_action(
            step_name="REFIT_AND_FORECAST",
            model_name=self.winner_model_name,
            action="forecast_generated",
            description=f"Refit {self.winner_model_name} on all {len(full_series)} observations in {round(refit_time, 2)}s. Generated {H}-step future forecast. Interval availability: {interval_status}."
        )

        return forecast_df

    # =========================================================================
    # STEP 10: EXPORT & SAVE
    # =========================================================================
    def step10_export(self) -> Dict[str, Any]:
        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.models_dir, exist_ok=True)

        # 1. forecast.csv
        forecast_csv_path = os.path.join(self.output_dir, "forecast.csv")
        export_columns = ["date", "forecast"]
        if 0.80 in self.confidence_levels:
            export_columns.extend(["lower_80", "upper_80"])
        if 0.95 in self.confidence_levels:
            export_columns.extend(["lower_95", "upper_95"])
        self.future_forecast_df[export_columns].to_csv(forecast_csv_path, index=False, float_format="%.17g")

        # 2. holdout_predictions.csv
        holdout_csv_path = os.path.join(self.output_dir, "holdout_predictions.csv")
        holdout_df_out = pd.DataFrame({
            "date": [pd.Timestamp(d).isoformat() for d in self.holdout_df[self.date_column]],
            "actual": self.holdout_df[self.target_column].values
        })
        for m_name, preds in self.holdout_predictions.items():
            safe_col = m_name.replace(" ", "_").replace("(", "").replace(")", "").replace("/", "_").lower()
            holdout_df_out[safe_col] = preds
        holdout_df_out.to_csv(holdout_csv_path, index=False, float_format="%.17g")

        # 3. Model artifact for XAI Agent
        model_artifact_path = os.path.join(self.models_dir, "model.joblib")
        if self.winner_model_obj and self.winner_model_obj.model_artifact is not None:
            joblib.dump(self.winner_model_obj.model_artifact, model_artifact_path)
        else:
            joblib.dump(self.winner_model_obj, model_artifact_path)
        holdout_artifact_path = os.path.join(self.models_dir, "holdout_model.joblib")
        joblib.dump(self.holdout_model_obj.model_artifact if self.holdout_model_obj.model_artifact is not None else self.holdout_model_obj,
                    holdout_artifact_path)

        # 4. Feature metadata for XAI Agent
        feature_meta_path = os.path.join(self.models_dir, "metadata.json")
        features_used = []
        if isinstance(self.winner_model_obj, LightGBMWrapper):
            features_used = self.winner_model_obj.feature_names
        else:
            features_used = [self.target_column, self.date_column]

        if self.external is not None:
            self.external.iloc[:len(self.df)].to_csv(Path(self.output_dir)/"regressors.csv",index_label="timestamp",float_format="%.17g")
        xai_meta = {
            "feature_contract":self.feature_contract,
            "holdout_hyperparameters":self.holdout_model_obj.hyperparameters,
            "model_name": self.winner_model_name,
            "target_column": self.target_column,
            "date_column": self.date_column,
            "frequency": self.frequency,
            "seasonal_period": self.seasonal_period,
            "features": features_used,
            "hyperparameters": self.winner_model_obj.hyperparameters if self.winner_model_obj else {},
            "training_scope": "all_observations",
            "holdout_model_artifact": holdout_artifact_path,
            "interval_status": getattr(self, "interval_status", {}),
            "interval_method": getattr(self, "interval_method", None),
            "created_at": time.time()
        }
        with open(feature_meta_path, "w", encoding="utf-8") as f:
            json.dump(xai_meta, f, indent=2)

        xai_meta["specification_version"] = "model-1.0"
        xai_meta["specification_fingerprint"] = hashlib.sha256(json.dumps({"model": self.winner_model_name, "seasonal_period": self.seasonal_period, "hyperparameters": xai_meta["hyperparameters"]}, sort_keys=True).encode()).hexdigest()

        with open(feature_meta_path, "w", encoding="utf-8") as f:
            json.dump(xai_meta, f, indent=2)

        # 5. Clean model results for serialization
        clean_model_results = []
        for r in self.model_results:
            clean_entry = {k: v for k, v in r.items() if k != "model_instance"}
            clean_model_results.append(clean_entry)

        # 6. Evidence-based comparison and downstream handoff
        valid = sorted((r for r in clean_model_results if r["status"] == "ok" and r.get(self.ranking_metric) is not None),
                       key=lambda r: (r[self.ranking_metric], r["model_name"] != self.baseline_model_name, r["model_name"]))
        winner = valid[0]
        runner_up = valid[1] if len(valid) > 1 else None
        baseline = next((r for r in valid if r["model_name"] == self.baseline_model_name), None)
        def comparison(other):
            if not other or not other[self.ranking_metric] or not np.isfinite(other[self.ranking_metric]):
                return None
            return round((other[self.ranking_metric] - winner[self.ranking_metric]) / other[self.ranking_metric] * 100, 2)
        winner_evidence = {
            "metric": self.ranking_metric,
            "winner_score": winner[self.ranking_metric],
            "runner_up": runner_up["model_name"] if runner_up else None,
            "runner_up_score": runner_up[self.ranking_metric] if runner_up else None,
            "runner_up_improvement_percent": comparison(runner_up),
            "baseline_score": baseline[self.ranking_metric] if baseline else None,
            "baseline_improvement_percent": comparison(baseline)
        }
        metadata = {
            "winning_model": self.winner_model_name,
            "ranking_metric": self.ranking_metric,
            "selected_models": self.selected_models,
            "prediction_levels": self.confidence_levels,
            "requested_horizon": self.requested_horizon,
            "effective_horizon": self.horizon,
            "holdout_percent": self.holdout_percent,
            "holdout_strategy": self.holdout_strategy,
            "requested_holdout_count": self.requested_holdout_count(len(self.df)),
            "effective_holdout_count": self.effective_holdout_count,
            "effective_holdout_percent": round(self.effective_holdout_count / len(self.df) * 100, 4),
            "seasonal_evidence": self.seasonal_evidence,
            "metric_definitions": METRIC_DEFINITIONS,
            "interval_status": getattr(self, "interval_status", {}),
            "interval_method": getattr(self, "interval_method", None),
            "external_features": {"status": "not_requested", "used_columns": [],
                                  "ignored_columns": [col for col in self.df.columns if col not in (self.date_column, self.target_column)]},
            "grouped_forecasting": {"status": "not_requested", "series_count": 1},
            "evaluation_preprocessing": self.evaluation_note,
            "preprocessing_contract": self.preprocessing_contract,
            "winner_evidence": winner_evidence,
            "model_metadata": xai_meta,
            "warnings": self.warnings
        }
        metadata_path = os.path.join(self.output_dir, "forecast_metadata.json")
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)

        self._log_action(step_name="EXPORT", action="artifacts_saved", description=f"Exported forecast.csv ({self.horizon} periods), holdout_predictions.csv, report.json, forecast_metadata.json, and winning model artifacts.")

        # 7. report.json
        report_data = {
            "job_id": self.job_id,
            "user_id": self.user_id,
            "dataset_file": os.path.basename(self.file_path),
            "date_column": self.date_column,
            "target_column": self.target_column,
            "frequency": self.frequency,
            "seasonal_period": self.seasonal_period,
            "total_observations": len(self.df),
            "train_observations": len(self.train_df),
            "holdout_observations": len(self.holdout_df),
            "holdout_observed_targets": int(self.holdout_df[self.target_column].notna().sum()),
            "horizon": self.horizon,
            "requested_horizon": self.requested_horizon,
            "holdout_percent": self.holdout_percent,
            "holdout_strategy": self.holdout_strategy,
            "requested_holdout_count": self.requested_holdout_count(len(self.df)),
            "effective_holdout_percent": round(self.effective_holdout_count / len(self.df) * 100, 4),
            "seasonal_evidence": self.seasonal_evidence,
            "metric_definitions": METRIC_DEFINITIONS,
            "interval_status": getattr(self, "interval_status", {}),
            "interval_method": getattr(self, "interval_method", None),
            "external_features": metadata["external_features"],
            "grouped_forecasting": metadata["grouped_forecasting"],
            "confidence_levels": self.confidence_levels,
            "selected_models": self.selected_models,
            "ranking_metric": self.ranking_metric,
            "winner_model": self.winner_model_name,
            "warnings": self.warnings,
            "validation": self.validation_result,
            "evaluation_preprocessing": self.evaluation_note,
            "preprocessing_contract": self.preprocessing_contract,
            "model_leaderboard": clean_model_results,
            "winner_evidence": winner_evidence,
            "baseline_comparison": {"model": self.baseline_model_name, "score": baseline[self.ranking_metric] if baseline else None, "improvement_percent": comparison(baseline)},
            "eligibility_decisions": self.eligibility_results,
            "features_engineered": self.features_engineered if "LightGBM" in self.selected_models else [],
            "split_info": {
                "train_start": self.train_df[self.date_column].iloc[0].isoformat(),
                "train_end": self.train_df[self.date_column].iloc[-1].isoformat(),
                "holdout_start": self.holdout_df[self.date_column].iloc[0].isoformat(),
                "holdout_end": self.holdout_df[self.date_column].iloc[-1].isoformat()
            },
            "audit_actions": self.actions,
            "forecast_configuration": metadata,
            "handoff": {"winning_model": self.winner_model_name, "ranking_metric": self.ranking_metric, "leaderboard": clean_model_results, "holdout_predictions": "holdout_predictions.csv", "future_forecast": "forecast.csv", "prediction_intervals": self.confidence_levels, "model_metadata": xai_meta, "decision_log": self.actions, "forecast_configuration": metadata, "data_contract": self.preprocessing_contract, "warnings": self.warnings},
            "output_files": {
                "forecast_csv": forecast_csv_path,
                "holdout_csv": holdout_csv_path,
                "model_artifact": model_artifact_path,
                "holdout_model_artifact": holdout_artifact_path,
                "feature_metadata": feature_meta_path,
                "forecast_metadata": metadata_path
            }
        }

        def sanitize_json_obj(obj):
            if isinstance(obj, dict):
                return {str(k): sanitize_json_obj(v) for k, v in obj.items()}
            elif isinstance(obj, (list, tuple, set)):
                return [sanitize_json_obj(v) for v in obj]
            elif isinstance(obj, (np.floating, float)):
                return None if (np.isnan(obj) or np.isinf(obj)) else float(obj)
            elif isinstance(obj, (np.bool_, bool)):
                return bool(obj)
            elif isinstance(obj, (np.integer, int)):
                return int(obj)
            elif isinstance(obj, np.ndarray):
                return sanitize_json_obj(obj.tolist())
            elif hasattr(obj, "item") and callable(getattr(obj, "item")):
                try:
                    return sanitize_json_obj(obj.item())
                except Exception:
                    return None
            elif pd.isna(obj):
                return None
            return obj

        self.train_df[[self.date_column,self.target_column]].to_csv(Path(self.models_dir)/"training.csv",index=False,float_format="%.17g")
        report_data["lineage"]=dict(version=1,user_id=self.user_id,forecast_run_id=self.job_id,
            dataset_id=self.preprocessing_contract.get("dataset_id"),dataset_sha256=self.preprocessing_contract.get("dataset_sha256"),
            processing_run_id=self.preprocessing_contract.get("processing_run_id"),group=getattr(self,"group_identity",None),
            target=self.target_column,frequency=self.frequency,origin=pd.Timestamp(self.df[self.date_column].iloc[-1]).isoformat(),
            dates=self.future_forecast_df.date.tolist(),recipe=self.preprocessing_recipe,features=features_used,
            specification=xai_meta["specification_fingerprint"],inputs=self.preprocessing_contract.get("artifact_hashes",{}),
            models={name:sha(Path(self.models_dir)/name) for name in ("training.csv","metadata.json","model.joblib","holdout_model.joblib")},
            outputs={name:sha(Path(self.output_dir)/name) for name in ("forecast.csv","holdout_predictions.csv")})
        if self.external is not None:
            report_data["lineage"]["outputs"]["regressors.csv"]=sha(Path(self.output_dir)/"regressors.csv")
            used=[self.feature_contract["mapping"][c] for c in features_used if c in self.feature_contract["mapping"]]
            report_data["external_features"]=metadata["external_features"]=dict(self.feature_contract,
                status="used" if used else "winner_univariate",used_columns=used,
                candidate_columns=[self.feature_contract["mapping"][c] for c in next((r.get("hyperparameters",{}).get("features_engineered",[]) for r in clean_model_results if r["model_name"]=="LightGBM"),[]) if c in self.feature_contract["mapping"]])
        if self.group_options:
            from segments import run_groups
            self._set_progress("groups")
            report_data["grouped_forecasting"]=metadata["grouped_forecasting"]=run_groups(self,self.group_options)
        report_data["interval_evidence"]=self.interval_evidence
        report_data = sanitize_json_obj(report_data)

        report_json_path = os.path.join(self.output_dir, "report.json")
        with open(report_json_path, "w", encoding="utf-8") as f:
            json.dump(report_data, f, indent=2)

        return report_data

    # =========================================================================
    # EXECUTE FULL PIPELINE
    # =========================================================================
    def run(self) -> Dict[str, Any]:
        self._set_progress("validating")
        self.step1_load()
        self.step2_validate()
        if self.feature_options and self.group_options:
            raise ValueError("Run group and external feature analyses separately")
        if self.feature_options:
            from segments import attach_external
            attach_external(self,self.feature_options)
        self.step5_split()
        self._set_progress("eligibility")
        self.detect_training_seasonality()
        self.step3_check_eligibility()
        self.step4_feature_engineering_info()
        self._set_progress("training")
        self.step6_train_and_evaluate()
        self._set_progress("evaluating")
        self._set_progress("selecting")
        self.step8_select_winner()
        self._set_progress("forecasting")
        self.step9_refit_and_forecast()
        report = self.step10_export()
        self._set_progress("completed")
        return report
