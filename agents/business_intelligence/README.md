# Business Intelligence and Decision Support Agent

Agent 5 runs on `127.0.0.1:8005` and is available through `/agents/bi.html`. The authenticated Express gateway selects an existing owned upload or processed dataset, and optionally attaches a compatible forecast, evaluation, and XAI run. Data analytics mode needs no forecast. Full DSS mode requires all three downstream runs. Agent 4 is XAI; stored IDs and historical artifacts are unchanged.

The current service analyzes CSV and XLSX files up to 50 MB, 250,000 rows and 100 columns. Legacy XLS requires the optional `xlrd` package. It profiles every column, provides per-column numerical or categorical summaries, bounded charts, pairwise numeric correlations or grouped comparisons, simple automated quality/anomaly/concentration findings, and a versioned JSON report. Business semantics and units are tentative until confirmed by a user. Important observed totals are exact within floating-point arithmetic; scatter plots sample at most 300 points and say so.

Ask GlassBox uses a deterministic, allowlisted planner. Supported patterns include row count, exact-column total or average, grouped aggregation, top categories by a numeric measure, column description, numeric relationship, forecast retrieval, evaluation reliability, and XAI model-selection retrieval. It does not generate SQL or execute user code. It returns a structured plan, evidence and limitations, or a clear unsupported answer. The previous successful measure and operation can be reused for a follow-up such as “Now group by region.” Question and result history is stored in `bi_events` per owned analysis run.

Custom KPIs allow only arithmetic and `SUM`, `MEAN`, `COUNT` or `DISTINCT(column)` over allowlisted columns. The scenario tool applies an explicit percentage to an observed numeric total and labels it hypothetical. Decision comparison uses user-supplied criteria, directions, weights and alternative values with min-max normalization or TOPSIS vector normalization. AHP derives criterion weights from a user-supplied reciprocal comparison matrix and reports its consistency ratio. Bounded Monte Carlo simulation accepts explicit independent normal or uniform inputs and a linear outcome formula. Linear optimization uses SciPy HiGHS with explicit continuous variables, coefficients, bounds and constraints. No missing cost, capacity, objective or unit is inferred.

The `bi_jobs` table works with SQLite or PostgreSQL and stores source run IDs, dataset hash, mode, status and methodology version. BI reports, semantic dictionaries, KPI results, executive summaries and evidence registries are stored under `bi/<user id>/<run id>/`. On-demand calculations compare the current dataset hash with the saved run to prevent stale answers. Forecast values are displayed only if the matching evaluation marks them suitable for downstream use. A rejected or absent evaluation never turns into an unrestricted predictive recommendation.

Completed or failed BI runs can be deleted from history. The gateway checks ownership and rejects deletion while an analysis is active.

From the project root, without activating a virtual environment:

```powershell
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run start:all
```

The BI service can also be started with `npm run agent:bi:start` using a Python interpreter with `agents/business_intelligence/requirements.txt` installed. Run tests with `.\.venv\Scripts\python.exe -m unittest discover -s agents/business_intelligence -p test_*.py` and `node --test server/scripts/test-bi-gateway.js`.

Current limitations: no general-purpose natural-language understanding, semantic model confirmation UI, causal diagnosis, time-aware hypothesis testing, dependent-input uncertainty model, integer optimization, sentiment analysis, clustering, cohort analysis, PDF/Excel export, or external LLM integration. Unsupported questions and methods must stay unavailable until verified. The current chart engine renders column histograms/category bars, numeric scatter plots and eligible saved forecasts; it does not claim every chart family in the project brief.
