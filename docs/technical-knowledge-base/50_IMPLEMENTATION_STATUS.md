# 50. Implementation status and limits

Status below means source presence, not successful end-to-end execution in this environment. See [progress](PROGRESS.md) and [test results](test_verification_results.csv).

| Area | Source evidence | Current classification | Important limit |
|---|---|---|---|
| Shared application | [server.js](../../server/server.js#L60), [db.js](../../server/db.js) | Implemented but not verified | Gateway and database paths not run here. |
| Authentication | [auth routes](../../server/routes/auth.js#L34), [JWT middleware](../../server/middleware/auth.js#L5) | Implemented but not verified | Development secret fallback; production configuration needed. |
| Agent 1 | [run_pipeline](../../agents/preprocessing/pipeline.py#L793) | Implemented but not verified | Full transformation-branch audit and execution pending. |
| Agent 2 | [run](../../agents/forecasting/pipeline.py#L898) | Implemented but not verified | Seven wrappers exist; optional libraries and models not executed here. |
| Agent 3 | [evaluate](../../agents/evaluation/pipeline.py#L355) | Implemented but not verified | Gateway security tests passed; Python validation can be unavailable without original source or sufficient folds. |
| Agent 4 | [explain](../../agents/xai/pipeline.py#L300) | Partially implemented | Gateway security tests passed. LIME, TimeSHAP, temporal occlusion unavailable; explanation quality unscored. |
| Agent 5 | [service operations](../../agents/business_intelligence/service.py#L147) | Implemented but not verified | Gateway security tests passed. Questions are allowlisted; scenarios depend on supplied assumptions. |

## Known mismatches to explain in a viva

1. The five-agent flow is available, but BI can operate independently; it is not a rigid chain. [BI analysis](../../agents/business_intelligence/analysis.py#L183).
2. Forecasting selects by a single holdout. Cross-validation is a later evaluation stage, not the primary winner-selection criterion. [selection](../../agents/forecasting/pipeline.py#L608), [cross-validation](../../agents/evaluation/pipeline.py#L41).
3. The reliability score is a weighted engineering index with evidence gates, not a calibrated probability. [score](../../agents/evaluation/pipeline.py#L154).
4. XAI lists several methods as unavailable, and its explanation quality is not scored. [methods_for](../../agents/xai/pipeline.py#L286), [quality](../../agents/xai/pipeline.py#L391).
5. BI's Ask GlassBox uses fixed intent rules, and scenarios are arithmetic or assumption-driven. [questions](../../agents/business_intelligence/questions.py#L15), [decisions](../../agents/business_intelligence/decisions.py#L53).

## Verification performed

`python docs/technical-knowledge-base/build_inventories.py` succeeded. Four Node test commands passed 21 cases in total with zero failures (SQLite adapter 4, BI gateway 6, Evaluation gateway 5, XAI gateway 6). `python -m unittest discover -s agents/business_intelligence -p 'test_*.py'` failed at import because this Python 3.14 environment lacks `pandas`; no BI test body ran. No application source or existing datasets were changed.
