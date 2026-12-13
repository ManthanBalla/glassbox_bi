# 6. Agent 1: data preprocessing

## Purpose and flow

The agent turns a raw CSV or spreadsheet into a standardized, dated numeric series and an audit trail. Its real ten-step order is `load → profile → standardize → detect columns → handle duplicates → handle missing values → handle outliers → align time series → assess readiness → export` ([run_pipeline](../../agents/preprocessing/pipeline.py#L793)). The FastAPI endpoints are `/sheets`, `/profile`, and `/process` ([service.py](../../agents/preprocessing/service.py#L61)). The Express gateway creates processing jobs and persists outputs ([routes/preprocessing.js](../../server/routes/preprocessing.js#L143)).

```mermaid
flowchart LR
 R[Raw file] --> L[Load and profile] --> S[Standardize]
 S --> C[Select date and target] --> D[Duplicates]
 D --> M[Missing values] --> O[Outliers]
 O --> T[Calendar alignment] --> Q[Quality and readiness]
 Q --> A[Cleaned CSV and audit artifacts]
```

The date and target may come from the user configuration or detection. If detection fails, `run_pipeline` falls back to the first column for date and the first numeric or second column for target ([pipeline.py](../../agents/preprocessing/pipeline.py#L804)); that fallback can choose a wrong business meaning. The code checks that the selected target has numeric values. Exact duplicate timestamps are aggregated according to `duplicate_aggregation`, default `sum` ([pipeline.py](../../agents/preprocessing/pipeline.py#L382), [L835](../../agents/preprocessing/pipeline.py#L835)). A sum is suitable for additive sales within one day, but can be wrong for stock levels or prices.

Missing-value handling and outlier handling are separate stages ([pipeline.py](../../agents/preprocessing/pipeline.py#L431), [L500](../../agents/preprocessing/pipeline.py#L500)). The top-level defaults are a 60% missing-column threshold, IQR outlier detection, and `flag` rather than automatic capping ([run_pipeline](../../agents/preprocessing/pipeline.py#L840)). **IQR** is the range between the 25th and 75th percentiles: `IQR = Q3 − Q1`; usual fences are `Q1 − 1.5×IQR` and `Q3 + 1.5×IQR`. For values 10, 12, 13, 14, 50, the high value may be flagged; it could still be a genuine promotion. The implementation details of each missing-value branch should be read at the cited functions before explaining a particular run.

The data-quality formula is exactly `clip(100 − P_missing − P_duplicate − P_constant − P_severe − P_dirty, 0, 100)` ([formulas.py](../../agents/preprocessing/formulas.py#L11)). `P_missing=min(40,40×missing_cells/all_cells)`; `P_duplicate=min(20,40×duplicate_rows/rows)`; `P_constant=min(15,25×constant_columns/columns)`; `P_severe=min(15,30×columns_over_50_percent_missing/columns)`; `P_dirty` adds 2.5 per detected dirty object column up to 10. For 100 cells with 10 missing cells and no other penalties, score is `100 − 40×0.10 = 96`. The score measures table condition, not forecast accuracy. Forecast readiness is a separate checklist implemented in [compute_forecast_readiness_score](../../agents/preprocessing/formulas.py#L90), including observation count and target/date integrity; its full weights remain to be documented.

After duplicate handling the agent saves an `evaluation_source` copy before imputation and capping ([pipeline.py](../../agents/preprocessing/pipeline.py#L838)). That distinction matters: forecasting can compare holdout predictions with observed target values rather than altered targets. The forecast pipeline fits training imputation and optional capping on training dates only when that source is present ([forecasting/pipeline.py](../../agents/forecasting/pipeline.py#L440)). Legacy processed data without that source has a documented leakage caveat. Output files include `cleaned_data.csv`, `evaluation_source.csv`, `report.json`, `data_contract.json`, `transformation_log.json`, quality and readiness JSON, and metadata ([pipeline.py](../../agents/preprocessing/pipeline.py#L704)).

**Viva answer:** “Preprocessing cleans and aligns the selected time series, records each transformation, and scores whether the data is usable. It also preserves observed values for fair holdout evaluation.”
