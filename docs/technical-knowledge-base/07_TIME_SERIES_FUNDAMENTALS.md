# 7. Time-series fundamentals

A **time series** is a sequence of measurements ordered by timestamp. In GlassBox-BI the user selects a date column and a numeric **target** (the value to forecast). A monthly sales row is one **observation**. **Frequency** is the spacing of observations: daily, weekly, monthly, quarterly, or yearly. Agent 1 aligns dates to a calendar; Agent 2 checks the result ([preprocessing alignment](../../agents/preprocessing/pipeline.py#L569), [forecast validation](../../agents/forecasting/pipeline.py#L173)).

| Term | Simple meaning | GlassBox-BI example |
|---|---|---|
| Horizon | Number of future steps requested | Horizon 12 on monthly data means 12 months. |
| Lag `k` | Value `k` periods earlier | LightGBM's `lag_1` is last period's target. |
| Rolling window | Recent block of values | LightGBM uses the past three values' mean and standard deviation. |
| Trend | Longer-run direction | ETS may fit additive trend. |
| Seasonality | Pattern repeating at a regular period `m` | Monthly series may use `m=12`; daily may use `m=7`. |
| Residual | Observed minus fitted/predicted | A run of positive residuals indicates underprediction. |
| Stationarity | Statistical behavior roughly stable over time | ARIMA differencing can help with changing level. |
| Autocorrelation | Relationship between a series and its own past | Residual autocorrelation suggests missed pattern. |
| Differencing | Subtracting a past value, such as `yₜ−yₜ₋₁` | SARIMA candidates include differencing order `d=1`. |
| Holdout | Final known dates reserved for scoring | Same holdout dates compare all eligible candidates. |
| Rolling-origin validation | Several expanding or sliding chronological splits | Evaluation retrains the selected model in multiple folds. |
| Recursive forecast | Feed a predicted value back into later inputs | LightGBM and LSTM predict multiple steps this way. |
| Baseline | Simple comparison method | Seasonal Naive repeats the latest cycle. |
| Exogenous variable | External predictor known for forecast dates | Current forecast wrappers use only the target history; no external regressors are passed. |
| Prediction interval | Range associated with a nominal coverage level | Agent 2 exports 80% and 95% bounds by default. |

**Why chronological splitting?** Suppose sales for January–December are known and July–December are the holdout. A random split could train on December and test on July, making a future-informed test. A chronological split trains on earlier dates and predicts later ones. The exact current split is in [step5_split](../../agents/forecasting/pipeline.py#L440).

**Overfitting** means fitting training idiosyncrasies that do not repeat; **underfitting** means missing a meaningful pattern. More parameters can increase flexibility and training cost, but neither complexity nor simplicity guarantees better future accuracy. This is why the system compares a baseline and later repeats validation. The current forecast service does not run a general hyperparameter-tuning search; SARIMA searches a small fixed order grid by AIC, and the whole portfolio ranks by holdout error ([ARIMA fit](../../agents/forecasting/models.py#L249), [winner selection](../../agents/forecasting/pipeline.py#L608)).

This chapter is introductory. A full term-by-term worked treatment of stationarity tests, ACF/PACF, structural breaks, uncertainty, direct versus recursive forecasting, and all mathematical assumptions remains open.
