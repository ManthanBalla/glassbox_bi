"""
Portfolio of 7 Forecasting Models for GlassBox-BI Forecasting Agent.
Provides a unified wrapper interface: fit, predict, predict_interval, get_metadata.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, Tuple, List
import warnings
import logging
import time
import random
import numpy as np
import pandas as pd
from scipy import stats

logger = logging.getLogger("forecasting_models")


class BaseModelWrapper(ABC):
    """Common interface for all time-series forecasting model wrappers."""
    
    def __init__(self, name: str):
        self.name = name
        self.is_fitted = False
        self.fit_time_seconds = 0.0
        self.hyperparameters: Dict[str, Any] = {}
        self.status = "ok"  # 'ok', 'skipped', 'failed', 'unavailable'
        self.skip_reason: Optional[str] = None
        self.error_message: Optional[str] = None
        self.model_artifact: Any = None
        self.train_residuals: Optional[np.ndarray] = None
        self.train_std: float = 1.0

    @abstractmethod
    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        pass

    @abstractmethod
    def predict(self, horizon: int) -> np.ndarray:
        pass

    @abstractmethod
    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        pass

    def get_metadata(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "skip_reason": self.skip_reason,
            "error_message": self.error_message,
            "fit_time_seconds": round(self.fit_time_seconds, 3),
            "hyperparameters": self.hyperparameters
        }


# ============================================================================
# 1. Seasonal Naive Model (Baseline)
# ============================================================================
class SeasonalNaiveWrapper(BaseModelWrapper):
    """
    Seasonal Naive baseline model.
    Repeats the observation from the previous seasonal cycle: y_{T+h} = y_{T+h - m*k}.
    Always eligible; serves as the benchmark for MASE.
    """
    def __init__(self):
        super().__init__("Seasonal Naive")
        self.seasonal_period = 1
        self.last_cycle_values: np.ndarray = np.array([])
        self.last_value: float = 0.0

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        y = np.asarray(series.values, dtype=float)
        self.seasonal_period = max(1, seasonal_period)
        m = self.seasonal_period

        if len(y) >= m:
            self.last_cycle_values = y[-m:]
        else:
            self.last_cycle_values = y
            self.seasonal_period = len(y)

        self.last_value = float(y[-1]) if len(y) > 0 else 0.0
        self.observed_history=y.copy()

        # In-sample seasonal residuals for prediction intervals
        if len(y) > m:
            residuals = y[m:] - y[:-m]
            self.train_residuals = residuals
            self.train_std = float(np.std(residuals)) if len(residuals) > 0 else 1.0
        else:
            self.train_residuals = np.array([0.0])
            self.train_std = float(np.std(y)) if len(y) > 1 else 1.0

        if self.train_std == 0.0:
            self.train_std = 1.0

        self.hyperparameters = {
            "seasonal_period": self.seasonal_period,
            "baseline_type": "seasonal_naive" if m > 1 else "naive"
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        m = self.seasonal_period
        if m <= 0 or len(self.last_cycle_values) == 0:
            return np.full(horizon, self.last_value)

        # Tile last cycle values to cover horizon
        reps = int(np.ceil(horizon / m))
        preds = np.tile(self.last_cycle_values, reps)[:horizon]
        return preds

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        preds = self.predict(horizon)
        z = float(stats.norm.ppf(0.5 + level / 2.0))
        m = max(1, self.seasonal_period)
        
        # Standard error grows with forecast steps spanning seasons
        k = np.floor((np.arange(horizon)) / m) + 1.0
        se = self.train_std * np.sqrt(k)
        widths=z*se
        self.interval_evidence=[]
        history=getattr(self,"observed_history",np.array([]))
        for i in range(horizon):
            lead=i+1
            lag=int(k[i])*m
            indices=np.arange(len(history)-1,lag-1,-lead,dtype=int)
            errors=np.abs(history[indices]-history[indices-lag])
            errors=errors[np.isfinite(errors)]
            method="approximate normal residual"
            if len(errors)>=20:
                rank=min(len(errors),int(np.ceil((len(errors)+1)*level)))
                widths[i]=np.partition(errors,rank-1)[rank-1]
                method="empirical absolute error"
            elif len(self.train_residuals)<2 or np.std(self.train_residuals)==0:
                widths[i]=np.nan
                method="unavailable"
            self.interval_evidence.append(dict(lead=lead,observations=len(errors),method=method))
        if not np.isfinite(widths).all():
            widths[:]=np.nan
        return preds-widths,preds+widths


# ============================================================================
# 2. ETS / Exponential Smoothing (statsmodels)
# ============================================================================
class ETSWrapper(BaseModelWrapper):
    """
    ETS (Error, Trend, Seasonal) exponential smoothing model using statsmodels.
    Selects trend and seasonal components automatically based on cycle eligibility.
    """
    def __init__(self):
        super().__init__("ETS (Exponential Smoothing)")
        self.model_res = None
        self.trend = None
        self.seasonal = None
        self.seasonal_period = 1

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        from statsmodels.tsa.holtwinters import ExponentialSmoothing

        y = np.asarray(series.values, dtype=float)
        N = len(y)
        m = seasonal_period

        # Determine trend and seasonal configuration
        use_seasonal = (m > 1) and (N >= 2 * m)
        trend_type = "add" if N >= 8 else None
        seasonal_type = "add" if use_seasonal else None

        fitted = False
        candidates = []
        if use_seasonal:
            candidates.append({"trend": "add", "seasonal": "add", "seasonal_periods": m})
            candidates.append({"trend": None, "seasonal": "add", "seasonal_periods": m})
        candidates.append({"trend": "add", "seasonal": None, "seasonal_periods": None})
        candidates.append({"trend": None, "seasonal": None, "seasonal_periods": None})

        fixed = getattr(self, "fixed_configuration", None)
        if fixed is not None:
            candidates = [{"trend": fixed.get("trend"), "seasonal": fixed.get("seasonal"), "seasonal_periods": m if fixed.get("seasonal") else None}]
        last_err = None
        for cfg in candidates:
            try:
                mod = ExponentialSmoothing(
                    y,
                    trend=cfg["trend"],
                    seasonal=cfg["seasonal"],
                    seasonal_periods=cfg["seasonal_periods"],
                    initialization_method="estimated"
                )
                self.model_res = mod.fit(optimized=True)
                self.trend = cfg["trend"]
                self.seasonal = cfg["seasonal"]
                self.seasonal_period = cfg["seasonal_periods"] or 1
                fitted = True
                break
            except Exception as e:
                last_err = e
                continue

        if not fitted or self.model_res is None:
            raise RuntimeError(f"ETS fitting failed across all candidates: {last_err}")

        # Compute in-sample residual std
        fitted_vals = np.asarray(self.model_res.fittedvalues)
        if len(fitted_vals) == len(y):
            residuals = y - fitted_vals
            self.train_residuals = residuals
            self.train_std = float(np.std(residuals)) if len(residuals) > 0 else 1.0
        else:
            self.train_std = float(np.std(y)) if len(y) > 1 else 1.0

        if self.train_std == 0.0:
            self.train_std = 1.0

        def _clean_param(p):
            if p is None:
                return None
            try:
                val = float(p)
                return None if (np.isnan(val) or np.isinf(val)) else round(val, 6)
            except (TypeError, ValueError):
                return None

        self.hyperparameters = {
            "trend": self.trend,
            "seasonal": self.seasonal,
            "seasonal_period": self.seasonal_period,
            "smoothing_level": _clean_param(getattr(self.model_res.params, 'get', lambda k: None)('smoothing_level')),
            "smoothing_trend": _clean_param(getattr(self.model_res.params, 'get', lambda k: None)('smoothing_trend')),
            "smoothing_seasonal": _clean_param(getattr(self.model_res.params, 'get', lambda k: None)('smoothing_seasonal'))
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        if not self.is_fitted or self.model_res is None:
            raise RuntimeError("ETS model is not fitted")
        forecasts = self.model_res.forecast(horizon)
        return np.asarray(forecasts, dtype=float)

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        preds = self.predict(horizon)
        z = float(stats.norm.ppf(0.5 + level / 2.0))
        # Cumulative error variance for ETS steps
        se = self.train_std * np.sqrt(np.arange(1, horizon + 1))
        if len(self.train_residuals)<2 or np.std(self.train_residuals)==0:
            return np.full(horizon,np.nan),np.full(horizon,np.nan)
        return preds-z*se,preds+z*se


# ============================================================================
# 3. ARIMA / SARIMA (statsmodels)
# ============================================================================
class ARIMAWrapper(BaseModelWrapper):
    """
    ARIMA / SARIMA model using statsmodels SARIMAX with AIC-based order search.
    """
    def __init__(self):
        super().__init__("ARIMA / SARIMA")
        self.model_res = None
        self.order = (1, 1, 1)
        self.seasonal_order = (0, 0, 0, 0)

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        from statsmodels.tsa.statespace.sarimax import SARIMAX

        y = np.asarray(series.values, dtype=float)
        N = len(y)
        m = seasonal_period
        use_seasonal = (m > 1) and (N >= 2 * m) and (m <= 52)

        # Candidate order grid to search for best AIC without excessive lag
        non_seasonal_orders = [(1, 1, 1), (0, 1, 1), (1, 1, 0), (2, 1, 1), (1, 0, 1), (0, 1, 0)]
        if use_seasonal:
            seasonal_orders = [(1, 0, 0, m), (0, 1, 1, m), (0, 0, 0, 0)]
        else:
            seasonal_orders = [(0, 0, 0, 0)]

        fixed = getattr(self, "fixed_configuration", None)
        if fixed is not None:
            non_seasonal_orders = [tuple(fixed["order"])]
            seasonal_orders = [tuple(fixed["seasonal_order"])]
        best_aic = float("inf")
        best_res = None
        best_order = (1, 1, 1)
        best_s_order = (0, 0, 0, 0)

        for p_d_q in non_seasonal_orders:
            for P_D_Q_m in seasonal_orders:
                try:
                    mod = SARIMAX(
                        y,
                        order=p_d_q,
                        seasonal_order=P_D_Q_m,
                        enforce_stationarity=True,
                        enforce_invertibility=False
                    )
                    res = mod.fit(disp=False, maxiter=40)
                    if res.aic < best_aic and not np.isnan(res.aic):
                        best_aic = res.aic
                        best_res = res
                        best_order = p_d_q
                        best_s_order = P_D_Q_m
                except Exception:
                    continue

        # Fallback to simple AR(1) or Random Walk if search failed
        if best_res is None and fixed is not None:
            raise RuntimeError("Fixed SARIMA configuration failed; fallback prohibited")
        if best_res is None:
            try:
                mod = SARIMAX(y, order=(1, 1, 0), enforce_stationarity=True, enforce_invertibility=False)
                best_res = mod.fit(disp=False, maxiter=30)
                best_order = (1, 1, 0)
                best_s_order = (0, 0, 0, 0)
            except Exception as e:
                raise RuntimeError(f"ARIMA fitting failed: {e}")

        self.model_res = best_res
        self.order = best_order
        self.seasonal_order = best_s_order
        self.model_artifact = self.model_res

        self.hyperparameters = {
            "order": list(self.order),
            "seasonal_order": list(self.seasonal_order),
            "aic": round(float(self.model_res.aic), 2) if hasattr(self.model_res, 'aic') else None
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        if not self.is_fitted or self.model_res is None:
            raise RuntimeError("ARIMA model is not fitted")
        forecast = self.model_res.forecast(steps=horizon)
        arr = np.asarray(forecast, dtype=float)
        return arr

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        if not self.is_fitted or self.model_res is None:
            raise RuntimeError("ARIMA model is not fitted")
        alpha = 1.0 - level
        pred_res = self.model_res.get_forecast(steps=horizon)
        conf_int = pred_res.conf_int(alpha=alpha)
        lower = np.asarray(conf_int[:, 0], dtype=float)
        upper = np.asarray(conf_int[:, 1], dtype=float)
        return lower, upper


# ============================================================================
# 4. Prophet Model
# ============================================================================
class ProphetWrapper(BaseModelWrapper):
    """
    Facebook Prophet model wrapper for trend + seasonality forecasting.
    """
    def __init__(self):
        super().__init__("Prophet")
        self.prophet_model = None
        self.freq_str = "D"
        self.last_date = None

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        import prophet
        import logging
        # Suppress noisy prophet/cmdstanpy output
        logging.getLogger('cmdstanpy').setLevel(logging.WARNING)
        logging.getLogger('prophet').setLevel(logging.WARNING)

        df = pd.DataFrame({
            "ds": pd.to_datetime(dates),
            "y": np.asarray(series.values, dtype=float)
        })

        self.last_date = df["ds"].iloc[-1]
        self.freq_str = freq if freq else "D"

        # Determine seasonalities based on frequency
        has_weekly = freq.upper().startswith("D")
        has_yearly = len(df) >= 2 * seasonal_period and seasonal_period > 1

        fixed = getattr(self, "fixed_configuration", {})
        has_yearly = fixed.get("yearly_seasonality", has_yearly)
        has_weekly = fixed.get("weekly_seasonality", has_weekly)
        m = prophet.Prophet(
            interval_width=0.95,
            yearly_seasonality=has_yearly,
            weekly_seasonality=has_weekly,
            changepoint_prior_scale=fixed.get("changepoint_prior_scale", 0.05),
            daily_seasonality=fixed.get("daily_seasonality", False)
        )
        m.fit(df)

        self.prophet_model = m
        self.model_artifact = m
        self.hyperparameters = {
            "yearly_seasonality": has_yearly,
            "weekly_seasonality": has_weekly,
            "changepoint_prior_scale": fixed.get("changepoint_prior_scale",0.05),
            "daily_seasonality":fixed.get("daily_seasonality",False)
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        if not self.is_fitted or self.prophet_model is None:
            raise RuntimeError("Prophet model is not fitted")
        future = self.prophet_model.make_future_dataframe(periods=horizon, freq=self.freq_str)
        fcst = self.prophet_model.predict(future)
        return np.asarray(fcst["yhat"].iloc[-horizon:].values, dtype=float)

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        if not self.is_fitted or self.prophet_model is None:
            raise RuntimeError("Prophet model is not fitted")
        
        future = self.prophet_model.make_future_dataframe(periods=horizon, freq=self.freq_str)
        prior_level = self.prophet_model.interval_width
        try:
            self.prophet_model.interval_width = level
            fcst = self.prophet_model.predict(future)
        finally:
            self.prophet_model.interval_width = prior_level
        return (np.asarray(fcst["yhat_lower"].iloc[-horizon:].values, dtype=float),
                np.asarray(fcst["yhat_upper"].iloc[-horizon:].values, dtype=float))


# ============================================================================
# 5. LightGBM Model (Engineered Lag / Rolling / Calendar Features)
# ============================================================================
class LightGBMWrapper(BaseModelWrapper):
    """
    LightGBM gradient boosted regression with strictly backward-looking engineered features:
    lags (1, 2, 3, m), rolling mean/std on shifted data, calendar features, and recursive multi-step forecasting.
    """
    def __init__(self):
        super().__init__("LightGBM")
        self.model = None
        self.feature_names: List[str] = []
        self.dropped_features: List[str] = []
        self.seasonal_period = 1
        self.freq_str = "D"
        self.history_y: np.ndarray = np.array([])
        self.history_dates: pd.Series = pd.Series(dtype='datetime64[ns]')

    def _extract_calendar(self, dt: pd.Timestamp) -> Dict[str, float]:
        return {
            "month": float(dt.month),
            "quarter": float(dt.quarter),
            "dayofweek": float(dt.day_of_week),
            "is_month_end": 1.0 if dt.is_month_end else 0.0
        }

    def _create_feature_matrix(self, y: np.ndarray, dates: pd.Series, m: int) -> Tuple[pd.DataFrame, np.ndarray]:
        """
        Builds backward-looking features for each observation t:
        Lags 1, 2, 3, seasonal lag m.
        Rolling mean (window 3) and std (window 3) on shifted series (y_{t-1}, y_{t-2}, y_{t-3}).
        Calendar attributes and time index.
        """
        N = len(y)
        max_lag = max(3, m)
        rows = []
        targets = []

        for i in range(max_lag, N):
            dt = pd.to_datetime(dates.iloc[i])
            feats = {
                "lag_1": float(y[i - 1]),
                "lag_2": float(y[i - 2]),
                "lag_3": float(y[i - 3]),
                "lag_m": float(y[i - m]),
                "roll_mean_3": float(np.mean(y[i - 3:i])),
                "roll_std_3": float(np.std(y[i - 3:i])),
                "time_index": float(i)
            }
            feats.update(self._extract_calendar(dt))
            if getattr(self,"external",None) is not None:
                feats.update(self.external.loc[dt].to_dict())
            rows.append(feats)
            targets.append(y[i])

        X = pd.DataFrame(rows)
        Y = np.array(targets, dtype=float)
        return X, Y

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        import lightgbm as lgb

        y = np.asarray(series.values, dtype=float)
        self.seasonal_period = max(1, seasonal_period)
        self.freq_str = freq
        self.history_y = y.copy()
        self.history_dates = pd.to_datetime(dates).copy()

        m = self.seasonal_period
        X, Y = self._create_feature_matrix(y, dates, m)
        fixed=getattr(self,"fixed_configuration",{}) or {}
        self.feature_names=fixed.get("features_engineered") or [c for c in X if X[c].nunique(dropna=False)>1]
        if not self.feature_names or len(set(self.feature_names))!=len(self.feature_names) or not set(self.feature_names)<=set(X):
            raise ValueError("Cannot reproduce the selected feature schema")
        self.dropped_features=[name for name in X if name not in self.feature_names]
        X=X[self.feature_names]
        settings={k:fixed.get(k,v) for k,v in dict(n_estimators=100,learning_rate=.05,num_leaves=15,min_child_samples=5,random_state=42).items()}
        reg=lgb.LGBMRegressor(**settings,n_jobs=1,verbosity=-1)
        reg.fit(X, Y)
        self.model = reg
        self.model_artifact = reg

        # In-sample residuals for prediction interval estimation
        in_sample_preds = reg.predict(X)
        residuals = Y - in_sample_preds
        self.train_residuals = residuals
        self.train_std = float(np.std(residuals)) if len(residuals) > 0 else 1.0
        if self.train_std == 0.0:
            self.train_std = 1.0

        self.hyperparameters = {
            **settings,
            "features_engineered": self.feature_names,
            "dropped_constant_features": self.dropped_features,
            "feature_formulas": {"lag_k": "target at t-k", "roll_mean_3": "mean(target[t-3:t])", "roll_std_3": "std(target[t-3:t])", "time_index": "training-relative period index", "calendar": "known timestamp attributes"}
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        """
        Recursive multi-step forecast: each step feeds into the lag buffer
        without ever seeing actual future ground-truth.
        """
        if not self.is_fitted or self.model is None:
            raise RuntimeError("LightGBM model is not fitted")

        y_buffer = list(self.history_y)
        last_dt = self.history_dates.iloc[-1]
        freq = self.freq_str
        preds = []
        m = self.seasonal_period

        # Generate future dates
        future_dates = pd.date_range(start=last_dt, periods=horizon + 1, freq=freq)[1:]

        for step in range(horizon):
            dt = future_dates[step]
            curr_idx = len(y_buffer)

            row_feats = {
                "lag_1": float(y_buffer[-1]),
                "lag_2": float(y_buffer[-2]),
                "lag_3": float(y_buffer[-3]),
                "lag_m": float(y_buffer[-m]),
                "roll_mean_3": float(np.mean(y_buffer[-3:])),
                "roll_std_3": float(np.std(y_buffer[-3:])),
                "time_index": float(curr_idx)
            }
            row_feats.update(self._extract_calendar(dt))
            if getattr(self,"external",None) is not None:
                row_feats.update(self.external.loc[dt].to_dict())

            row_df = pd.DataFrame([row_feats])[self.feature_names]
            y_pred = float(self.model.predict(row_df)[0])
            preds.append(y_pred)
            y_buffer.append(y_pred)

        return np.array(preds, dtype=float)

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        # In-sample residuals are optimistic for recursive multi-step inference.
        return np.full(horizon, np.nan), np.full(horizon, np.nan)


# ============================================================================
# 6. Theta Model (statsmodels)
# ============================================================================
class ThetaWrapper(BaseModelWrapper):
    """
    Theta method time-series forecasting model from statsmodels.
    Decomposes series into dynamic theta lines; robust against seasonal noise.
    """
    def __init__(self):
        super().__init__("Theta")
        self.model_res = None
        self.seasonal_period = 1

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        from statsmodels.tsa.forecasting.theta import ThetaModel

        y = np.asarray(series.values, dtype=float)
        N = len(y)
        m = seasonal_period
        use_seasonal = (m > 1) and (N >= 2 * m)
        period = m if use_seasonal else 1

        mod = ThetaModel(y, period=period)
        self.model_res = mod.fit()
        self.seasonal_period = period
        self.model_artifact = self.model_res

        self.hyperparameters = {
            "period": period,
            "deseasonalize": use_seasonal
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        if not self.is_fitted or self.model_res is None:
            raise RuntimeError("Theta model is not fitted")
        fcst = self.model_res.forecast(horizon)
        return np.asarray(fcst, dtype=float)

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        if not self.is_fitted or self.model_res is None:
            raise RuntimeError("Theta model is not fitted")
        alpha = 1.0 - level
        intervals = self.model_res.prediction_intervals(steps=horizon, alpha=alpha)
        lower = np.asarray(intervals["lower"].values, dtype=float)
        upper = np.asarray(intervals["upper"].values, dtype=float)
        return lower, upper


class LSTMWrapper(BaseModelWrapper):
    """Univariate, chronological one-step LSTM with recursive multi-step inference."""

    def __init__(self, lookback: int = 24, hidden_size: int = 16,
                 epochs: int = 35, batch_size: int = 16, learning_rate: float = 0.01):
        super().__init__("LSTM")
        self.lookback = lookback
        self.hidden_size = hidden_size
        self.epochs = epochs
        self.batch_size = batch_size
        self.learning_rate = learning_rate
        self.scaler_mean = 0.0
        self.scaler_std = 1.0
        self.last_window = np.array([], dtype=np.float32)
        self.model = None

    @staticmethod
    def _make_sequences(values: np.ndarray, lookback: int) -> Tuple[np.ndarray, np.ndarray]:
        """Each target follows its input window; no future value enters an input."""
        windows = np.stack([values[i - lookback:i] for i in range(lookback, len(values))])
        targets = values[lookback:]
        return windows[:, :, None].astype(np.float32), targets[:, None].astype(np.float32)

    def fit(self, series: pd.Series, dates: pd.Series, freq: str, seasonal_period: int):
        t0 = time.time()
        import torch
        from torch import nn

        values = np.asarray(series, dtype=np.float64)
        if not np.all(np.isfinite(values)):
            raise ValueError("LSTM training series contains non-finite values")
        if self.lookback < 2 or len(values) < self.lookback + 12:
            raise ValueError(f"LSTM needs at least {self.lookback + 12} training observations")

        seed=getattr(self,"fixed_configuration",{}).get("seed",42)
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        torch.set_num_threads(1)

        # fit() receives only the chronological training slice during evaluation.
        self.scaler_mean = float(values.mean())
        raw_std = float(values.std())
        self.scaler_std = raw_std if raw_std > 1e-12 else 1.0
        scaled = ((values - self.scaler_mean) / self.scaler_std).astype(np.float32)
        x_array, y_array = self._make_sequences(scaled, self.lookback)
        x = torch.from_numpy(x_array)
        y = torch.from_numpy(y_array)

        class Network(nn.Module):
            def __init__(self, hidden_size: int):
                super().__init__()
                self.lstm = nn.LSTM(input_size=1, hidden_size=hidden_size, num_layers=1, batch_first=True)
                self.output = nn.Linear(hidden_size, 1)

            def forward(self, batch):
                sequence, _ = self.lstm(batch)
                return self.output(sequence[:, -1, :])

        self.model = Network(self.hidden_size).cpu()
        optimizer = torch.optim.Adam(self.model.parameters(), lr=self.learning_rate)
        loss_fn = nn.MSELoss()
        self.model.train()
        for _ in range(self.epochs):
            for start in range(0, len(x), self.batch_size):
                optimizer.zero_grad()
                loss = loss_fn(self.model(x[start:start + self.batch_size]), y[start:start + self.batch_size])
                if not torch.isfinite(loss):
                    raise ValueError("LSTM training produced a non-finite loss")
                loss.backward()
                optimizer.step()

        self.model.eval()
        with torch.no_grad():
            fitted = self.model(x).squeeze(1).numpy().astype(np.float64)
        self.train_residuals = (y_array[:, 0] - fitted) * self.scaler_std
        self.train_std = float(np.std(self.train_residuals))
        if not np.isfinite(self.train_std) or self.train_std <= 0:
            self.train_std = 1.0
        self.last_window = scaled[-self.lookback:].copy()
        self.hyperparameters = {
            "framework": "PyTorch", "seed":seed, "lookback": self.lookback, "hidden_size": self.hidden_size,
            "layers": 1, "epochs": self.epochs, "batch_size": self.batch_size,
            "optimizer": "Adam", "loss": "MSE", "learning_rate": self.learning_rate,
            "scaling": "training_series_standardization", "device": "cpu"
        }
        # The existing exporter writes this object to model.joblib for the winner.
        self.model_artifact = {
            "framework": "PyTorch", "model_name": self.name,
            "state_dict": {key: tensor.detach().cpu().numpy() for key, tensor in self.model.state_dict().items()},
            "hyperparameters": self.hyperparameters.copy(),
            "scaler_mean": self.scaler_mean, "scaler_std": self.scaler_std,
            "last_window": self.last_window.copy()
        }
        self.fit_time_seconds = time.time() - t0
        self.is_fitted = True

    def predict(self, horizon: int) -> np.ndarray:
        if not self.is_fitted or self.model is None:
            raise RuntimeError("LSTM model is not fitted")
        if horizon < 0:
            raise ValueError("Forecast horizon cannot be negative")
        import torch

        window = self.last_window.copy()
        predictions = []
        self.model.eval()
        with torch.no_grad():
            for _ in range(horizon):
                next_scaled = float(self.model(torch.from_numpy(window[None, :, None])).item())
                next_value = next_scaled * self.scaler_std + self.scaler_mean
                if not np.isfinite(next_value):
                    raise ValueError("LSTM generated a non-finite forecast")
                predictions.append(next_value)
                window = np.concatenate((window[1:], np.array([next_scaled], dtype=np.float32)))
        return np.asarray(predictions, dtype=float)

    def predict_interval(self, horizon: int, level: float) -> Tuple[np.ndarray, np.ndarray]:
        # No independent multi-step calibration sample is available.
        return np.full(horizon, np.nan), np.full(horizon, np.nan)
