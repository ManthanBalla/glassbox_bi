# 9. The seven forecasting model wrappers

All seven models implement a common `fit`, `predict`, `predict_interval`, and metadata interface ([BaseModelWrapper](../../agents/forecasting/models.py#L20)). The pipeline makes eligibility decisions before fitting ([pipeline.py](../../agents/forecasting/pipeline.py#L279)); a model can still fail during fitting and be recorded as failed. The portfolio's source code uses existing libraries for six families and a custom Seasonal Naive wrapper.

| Model | Plain-language mechanism | Current configuration and eligibility | Main limitation |
|---|---|---|---|
| Seasonal Naive | Repeat the last `m` observations. | Always selected and eligible. [Code](../../agents/forecasting/models.py#L61) | Misses changing trend or new seasonal shape. |
| ETS | Smooth recent level, trend, and seasonality. | Tries additive trend+seasonality, seasonal only, trend only, then simple smoothing; seasonal when `m>1` and history covers two cycles. [Code](../../agents/forecasting/models.py#L132) | Smooth patterns can miss abrupt changes. |
| ARIMA/SARIMA | Model differenced values using autoregressive and past-error terms. | Searches six non-seasonal orders and up to three seasonal orders by minimum AIC; seasonal search when `m≤52` and two cycles exist. [Code](../../agents/forecasting/models.py#L239) | Small fixed grid is not exhaustive; fitting can fail. |
| Prophet | Fit trend and configured calendar seasonalities. | Needs at least 30 observations and two cycles when seasonal; weekly on daily frequency, yearly when two cycles, daily off. [Code](../../agents/forecasting/models.py#L333) | No holidays or external regressors are supplied here. |
| LightGBM | Fit boosted trees on prior target values and calendar features. | Needs at least 50 rows; 100 estimators, learning rate .05, 15 leaves. [Code](../../agents/forecasting/models.py#L415) | Recursive errors can accumulate; calendar and lags are engineered, not causal drivers. |
| Theta | Combine smoothing and trend through statsmodels Theta. | Needs at least 12 rows; seasonal period when two cycles exist. [Code](../../agents/forecasting/models.py#L564) | Library controls fitted internals; source does not export theta lines. |
| LSTM | Learn a one-step mapping from a sequence of prior targets. | Requires PyTorch and at least 36 training points; lookback 24, hidden size 16, one layer, 35 epochs, batch 16. [Code](../../agents/forecasting/models.py#L612) | Small data and recursive error can hurt; CPU training costs more. |

## Two small worked examples

**Seasonal Naive.** If quarterly observations are `[8, 10, 12, 14, 9, 11, 13, 15]` and `m=4`, the last cycle is `[9, 11, 13, 15]`. A six-step prediction is `[9, 11, 13, 15, 9, 11]`. The wrapper tiles this last cycle ([predict](../../agents/forecasting/models.py#L106)). No weights are trained.

**LightGBM feature row.** If recent targets are 10, 12, 14, its next training row has `lag_1=14`, `lag_2=12`, `lag_3=10`, `roll_mean_3=12`; `roll_std_3` uses NumPy's population standard deviation (about 1.63). Seasonal lag, time index, month, quarter, weekday, and month-end flag are added ([feature matrix](../../agents/forecasting/models.py#L437)). The tree ensemble learns a mapping from these columns to the next target. For future step two it uses step one's predicted value, not an unseen actual ([predict](../../agents/forecasting/models.py#L511)).

**LSTM shapes.** For `N` training points and lookback 24, `_make_sequences` produces `X` shape `(N−24, 24, 1)` and targets shape `(N−24, 1)`. The network's one-layer LSTM produces a hidden state of size 16 at each time step, and the final hidden state passes through a linear layer to one scaled prediction. Mean and standard deviation are fitted on the training slice; Adam minimizes mean squared error. The output is unscaled before reporting ([fit](../../agents/forecasting/models.py#L635)). Detailed gate equations and a numeric forward pass are still to be written.

**Model selection is empirical.** The model with the smallest configured holdout error wins, even when it is Seasonal Naive ([selection](../../agents/forecasting/pipeline.py#L608)). There is no claim that any model family is generally superior. Intervals from different wrappers use different methods; several are heuristic and need coverage validation ([evaluation diagnostics](../../agents/evaluation/diagnostics.py#L78)).
