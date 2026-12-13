# GlassBox-BI Agent 5 implementation report

## Status and agent numbering

Agent 4 is Explainable AI and Agent 5 is Business Intelligence and Decision Support in the dashboard, studio headings, and current architecture documentation. Stored run IDs, routes, and historical artifacts were not renumbered. The BI Agent has a verified end-to-end path for data-only analysis and a full handoff with Agents 1–4. The original request's complete research and advanced analytics scope is **not** fully implemented; unsupported methods are listed below.

## Architecture, files, and persistence

The new Python service at `agents/business_intelligence/service.py` runs on `127.0.0.1:8005`. `analysis.py` performs bounded dataset profiling, on-demand column and relationship analysis, automated descriptive findings, report creation, and dataset hashing. `questions.py` provides a deterministic, allowlisted analytical planner and executor. `decisions.py` provides safe aggregate KPI expressions, arithmetic scenarios, weighted scoring, AHP, TOPSIS, explicit-input Monte Carlo simulation, and continuous linear optimization. The Express route `server/routes/businessIntelligence.js` owns authentication, dataset/run binding, job status, artifact access, and event persistence.

New files: the four Python modules, `agents/business_intelligence/requirements.txt`, `agents/business_intelligence/test_analysis.py`, `agents/business_intelligence/README.md`, the BI gateway route and `server/scripts/test-bi-gateway.js`, `public/agents/bi.html`, `public/js/bi.js`, `public/css/bi.css`, and this report.

Modified files: `server/db.js`, `server/scripts/schema.sql`, `server/server.js`, `server/scripts/startAll.js`, `server/scripts/runAllTests.js`, `server/scripts/test-sqlite-workflow.js`, `package.json`, `public/dashboard.html`, `public/js/dashboard.js`, `README.md`, and `.gitignore`.

`bi_jobs` stores owner, original dataset ID, optional processed/forecast/evaluation/XAI IDs, selected source and mode, job status, dataset SHA-256, methodology version, errors and timestamps. `bi_events` stores each owned on-demand question, column analysis, relationship, KPI, scenario, decision, or optimization request and its result. Both tables are created by PostgreSQL and SQLite initialization. Artifacts under `bi/<user id>/<run id>/` are `bi_report.json`, `semantic_dictionary.json`, `insights.json`, `kpi_results.json`, `executive_summary.json`, and `evidence_registry.json`. Existing artifacts are read without modification.

## API and supported dataset types

All endpoints are authenticated under `/api/agents/bi`: `GET /health`, `GET /datasets`, `GET /options/:datasetId`, `POST /run`, `GET /jobs`, `GET /jobs/:id`, `GET /jobs/:id/report`, `GET /jobs/:id/download`, `GET /jobs/:id/events`, `DELETE /jobs/:id`, and `POST /jobs/:id/{column,relationship,question,scenario,kpi,decision,ahp,topsis,simulate,optimize}`. The gateway checks dataset ownership and every selected processed, forecast, evaluation and XAI run relationship before starting a job. On-demand data operations compare the file's hash with the saved run hash.

CSV and XLSX are supported. Legacy XLS requires optional `xlrd`. The service enforces 50 MB, 250,000 rows and 100 columns per file. Numeric, categorical, boolean, date-like and high-cardinality text/identifier columns are profiled. Data-only mode supports non-time-series datasets and does not require preprocessing. Predictive mode can attach compatible saved runs. Full mode requires compatible forecast, evaluation and XAI runs. Unsupported binary, image, nested JSON and arbitrary unstructured documents are rejected.

## Analytics, KPIs, charts, and insights

Every column receives a physical type, tentative semantic type and role, missing/unique counts, and a limitation that business definitions and units need user confirmation. Numeric column analysis computes count, mean, median, min/max, quartiles, variance, standard deviation, arithmetic sum and IQR outlier count. Categorical analysis returns top frequencies and fractions. Date-like analysis returns observed range. Pairwise numeric analysis computes Pearson and Spearman coefficients and p-values for at least eight varying pairs; grouped descriptive comparison is available for numeric versus categorical columns. Results say that association is not causation and temporal dependence can invalidate standard p-values.

Automatically created KPIs are row count and missing-cell count. User KPI formulas use a restricted AST with arithmetic and `SUM`, `MEAN`, `COUNT`, `DISTINCT` over dataset columns. Arbitrary Python, JavaScript and SQL are never executed. Numeric sums are labelled arithmetic because additivity, units and financial meaning are unconfirmed. The frontend renders bounded histogram and category bar charts, up to 300 sampled scatter points, and eligible saved forecast lines with 80% bounds. Underlying totals use all rows; scatter sampling is labelled. Chart specifications contain observed values only.

Automated findings currently cover at least 10% missing values, 1.5×IQR unusual numeric observations, and categories representing at least half of rows. They contain the underlying counts, columns and limitations. They do not diagnose causes, fraud, or business benefit. This is an initial insight engine, not a comprehensive business ontology.

## Ask GlassBox and natural-language benchmarks

Ask GlassBox recognizes supported patterns for row count, total or average of an explicitly named numeric column, grouping, top-N ranking, column description, numeric relationship, saved forecast retrieval, evaluation reliability, and saved XAI model evidence. A previous successful measure and operation can support a follow-up such as “Now group by region.” Each answer includes an execution plan, actual calculated or retrieved evidence, evidence class, and limitations. Unsupported or ambiguous questions return a clear unsupported response. No paid or external LLM is required or used, and company data is not sent to an external provider.

The Python tests verify exact row count, total, grouped follow-up, correlation on a known linear relationship, and unsupported command handling. The HTTP workflow verifies a row-count answer on an uploaded dataset, a reliability answer grounded in the selected evaluation, and an exact total on a non-date dataset. These are limited benchmarks; no broad intent or numerical accuracy percentage is claimed.

## Predictive BI, scenario, and decision support

Saved forecast points are included only if the matching Evaluation Agent decision has `downstream_suitable: true`. Otherwise predictive output is marked restricted and its reasons are preserved. The selected XAI report contributes model name, explanation quality status and limitations. No new forecast model is trained.

The arithmetic scenario applies an explicit percentage to a selected observed numeric total and returns baseline, hypothetical total, difference, formula and limitations. It is not a forecast or causal effect. Weighted decision scoring uses user-supplied benefit/cost criteria and weights summing to one; min-max normalized scores are relative to the supplied alternatives. AHP accepts a reciprocal pairwise comparison matrix and reports criterion weights and a consistency ratio. TOPSIS ranks alternatives relative to user-supplied criterion values, weights and directions. Monte Carlo draws from explicit, independent normal or uniform inputs with a linear outcome; its quantiles depend entirely on those assumptions. The linear optimizer uses SciPy HiGHS with explicit continuous variables, objective coefficients, bounds and linear constraints; infeasible problems return a non-optimal status. The agent does not invent missing costs, budgets, capacities or preferences. It does not autonomously execute recommendations.

## Security and verification

The service reads only paths under managed upload, processed, forecast, evaluation, XAI and BI roots. The Express gateway checks authentication and user ownership before choosing those paths. User questions are parsed into allowlisted operations; custom KPI expressions cannot import modules or call arbitrary functions. On-demand requests are size bounded, file versions are checked, and chart point counts are capped. The existing main-app CSRF middleware protects mutations. No external LLM API receives business data.

The final `npm run test:all` run passed **75 Python tests and 21 Node tests**, plus the isolated SQLite HTTP workflow. The BI-specific suites passed 6 Python tests and 6 gateway tests. The HTTP workflow started all six services, tested registration, upload, preprocessing, forecasting, evaluation, XAI, standalone BI analysis, full BI handoff, question, observed monthly trend, column, scenario, decision, AHP, explicit-input simulation, report download, owned run deletion, and a separate non-time-series dataset without forecasting. No PostgreSQL end-to-end run, external security audit, or browser automation was executed.

On this machine, loading and profiling the 52-row, 6-column `messy_ecommerce.csv` sample took **0.0252 seconds** inside the BI analysis functions. The isolated six-service HTTP workflow took about **19.8 seconds**, including service startup and all agent jobs. These are local measurements, not scalability benchmarks.

## Unsupported and deferred functionality

This implementation does not yet provide a universal natural-language assistant, user-confirmed semantic dictionary editor, advanced temporal comparisons, time-aware hypothesis tests, categorical chi-square, clustering, RFM/cohorts, market basket analysis, anomaly models beyond IQR, broad diagnostic decomposition, causal inference, dependent-input Monte Carlo, integer programming, PDF/Excel report export, or automatic business recommendations with quantified benefits. Only JSON reports are downloadable. Grouped and relationship charts are limited to implemented types. No claim of universal industry coverage is made from the current sample tests.

## Run and manual verification

From the project root, without activating a virtual environment in the terminal:

```powershell
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run start:all
```

Open `http://localhost:3000/agents/bi.html`, log in, select an uploaded dataset, choose **Original uploaded data** and **Data analytics**, and run analysis. Inspect its dictionary, a column chart and statistics, a relationship, and a supported Ask GlassBox question. Try a safe KPI formula such as `SUM(measure)` using a real column name, a bounded arithmetic scenario, and a weighted decision comparison with your own criteria. Download the JSON report and reopen the run from history. If compatible forecast, evaluation and XAI runs exist, choose them with their processed dataset and run **Full DSS evidence**; verify rejected forecasts remain restricted. Use `npm run test:all` for the complete local test suite.

## Subsequent verification

An observed monthly mean relationship for date and numeric columns is implemented. It is descriptive, limits output to 60 months, and warns that partial months and changing counts affect comparisons. The final full regression command includes its unit test, the deletion ownership test, and the six-service HTTP workflow.
