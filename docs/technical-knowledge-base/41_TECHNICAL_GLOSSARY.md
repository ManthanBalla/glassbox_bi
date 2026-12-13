# 41. Working glossary

This is a **starter glossary** tied to the implemented flow; the requested complete alphabetical glossary remains open.

| Term | Plain meaning | Why it matters here |
|---|---|---|
| Agent | One named analytical service or module | Five services divide preparation, prediction, checking, explanation, and BI. |
| API | Application programming interface | Browser, gateway, and Python services exchange requests through endpoints. |
| Artifact | Saved file produced by a run | A CSV, JSON report, or fitted model lets later agents reuse evidence. |
| Baseline | Simple reference forecast | Seasonal Naive checks whether complexity actually helps. |
| Bias | Consistent overprediction or underprediction | Evaluation uses directional error in quality decisions. |
| Cross-validation | Repeating training and checking across several splits | Evaluation checks stability across chronological folds. |
| Data leakage | Future or test information influencing training | Training-only preprocessing and observed holdout targets reduce it. |
| DSS | Decision support system | BI compares choices based on explicit user weights and constraints. |
| Fold | One training-plus-validation split | Rolling validation needs at least two successful folds. |
| Forecast horizon | Number of future periods predicted | Default request horizon is 12 periods. |
| Holdout | Last observed segment reserved for checking | Forecasting ranks models by error on this segment. |
| Hyperparameter | Setting chosen before fitting, such as tree count | LightGBM uses 100 estimators; LSTM uses 35 epochs by default. |
| IQR | Interquartile range, `Q3−Q1` | Flags unusually distant observed numeric values. |
| Job | Persisted run record with status and ownership | Lets the browser reopen prior results. |
| KPI | Key performance indicator | BI calculates basic counts and user-defined aggregate expressions. |
| Lag | Earlier value at a fixed distance | LightGBM uses past target lags to predict a later target. |
| MASE | Mean absolute scaled error | Compares error with a training naive scale. |
| Prediction interval | Range intended to cover an unseen outcome at a stated rate | Evaluation checks historical coverage when possible. |
| Residual | Actual minus predicted value | Patterns suggest a forecast has missed structure. |
| RMSE | Root mean squared error | Default forecast ranking measure; emphasizes large misses. |
| Semantic role | Tentative meaning assigned to a column | BI labels measures, dimensions, and possible identifiers, but user confirmation is needed. |
| Time series | Values ordered by time | Required for the forecasting agent. |
| XAI | Explainable artificial intelligence | Reads a saved fit and reports model-specific evidence and limits. |
