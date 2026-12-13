# 48. Viva questions: verified starter set

This is a starter bank, not the requested comprehensive beginner-to-advanced bank. Each short answer is grounded in the cited implementation.

1. **What are the five agents?** Preprocessing, forecasting, evaluation, XAI, and BI/decision support. They are separate analytical services coordinated by Express, not autonomous planners. [Gateway mounts](../../server/server.js#L60).
2. **Why use a seasonal baseline?** It repeats the latest seasonal cycle and gives complex models a simple competitor. The pipeline always includes it. [Forecast configuration](../../agents/forecasting/pipeline.py#L36).
3. **Why not random train/test splitting?** Random splits can train on dates later than test dates. The pipeline reserves the last observations as holdout. [Split](../../agents/forecasting/pipeline.py#L440).
4. **What is data leakage?** Information from the holdout or future influences model preparation. The current forecast path can fit imputation and outlier bounds on training dates when `evaluation_source.csv` exists. [Split](../../agents/forecasting/pipeline.py#L440).
5. **Why evaluate after choosing the best model?** One holdout ranking says which candidate won once; the Evaluation Agent checks repeated folds, bias, residuals, and intervals. [Validation](../../agents/evaluation/pipeline.py#L41).
6. **Is the reliability score a probability?** No. It is a weighted engineering index with missing-evidence gates. [Score](../../agents/evaluation/pipeline.py#L154).
7. **What if cross-validation cannot run?** The evaluation can return insufficient evidence and restrict downstream predictive use. [Cross-validation](../../agents/evaluation/pipeline.py#L41), [decision](../../agents/evaluation/pipeline.py#L242).
8. **Why can a simpler model beat LSTM?** The winner is chosen by observed holdout error, not model complexity. A short or regular series may favor Seasonal Naive or ETS. This is a general explanation, not a measured result for a particular dataset. [Selection](../../agents/forecasting/pipeline.py#L608).
9. **What is RMSE?** Square root of mean squared errors; it penalizes large misses more strongly. [Metric](../../agents/forecasting/metrics.py#L14).
10. **Why is MAPE sometimes unavailable?** A zero actual would require dividing by zero, so the implementation returns no MAPE. [Metric](../../agents/evaluation/metrics.py#L9).
11. **What is a prediction interval?** A lower and upper bound for future values; coverage must be checked on observed periods. The project uses model-specific interval methods and later checks observed coverage. [Forecast interval](../../agents/forecasting/models.py#L550), [diagnostics](../../agents/evaluation/diagnostics.py#L78).
12. **Does XAI make forecasts more accurate?** No accuracy improvement is performed in the XAI path; it reads saved runs and reports evidence. [Explain](../../agents/xai/pipeline.py#L300).
13. **Does XAI support LIME?** The method is listed but marked unavailable in the current registry. [Method registry](../../agents/xai/pipeline.py#L286).
14. **Is explanation quality scored?** No; the report says `not_scored` and records evidence checks. [Quality field](../../agents/xai/pipeline.py#L391).
15. **Can Ask GlassBox answer any question?** No. It handles a fixed set of intents and returns unsupported otherwise. [Question executor](../../agents/business_intelligence/questions.py#L15).
16. **Does correlation prove causation?** No; the relationship method explicitly reports that limit. [Relationship](../../agents/business_intelligence/analysis.py#L132).
17. **Where do BI recommendations get their preferences?** Weights, criteria, constraints, and input distributions are supplied by the user. [Decision operations](../../agents/business_intelligence/decisions.py#L70).
18. **Can the optimizer make integer choices?** No. It uses continuous linear optimization through `scipy.optimize.linprog`. [Optimization](../../agents/business_intelligence/decisions.py#L102).
19. **How are runs reopened?** SQL job records store ownership/status and file paths; report endpoints read the saved artifacts. [Schema](../../server/scripts/schema.sql#L39), [forecast report route](../../server/routes/forecasting.js#L442).
20. **What is the project's genuine contribution?** The source demonstrates integrated orchestration, audit artifacts, quality rules, and decision calculations around standard forecasting methods. It does not claim to invent those methods. [Forecast pipeline](../../agents/forecasting/pipeline.py#L35), [evaluation policy](../../agents/evaluation/policy.py#L2).
