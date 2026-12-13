# GlassBox-BI XAI implementation report

## Status

The authenticated, persisted XAI workflow is implemented and verified end to end. It explains preprocessing records, model ranking, native model evidence, evaluation decisions, observed-data seasonality, and uncertainty already available in the selected evaluation. It does **not** yet satisfy the full research method scope in the original request. Unsupported methods are reported as unavailable and no numeric Explanation Quality Index is fabricated.

## Architecture and integration

`agents/xai/service.py` is a localhost FastAPI service on port 8004. `agents/xai/pipeline.py` builds a versioned report from existing forecast, processed dataset, model metadata, and optional evaluation artifacts. The Express route at `server/routes/xai.js` authenticates users, checks ownership and forecast/evaluation/dataset relationships, validates IDs and managed paths, creates a database job, calls the service, and serves reports from the user's managed output directory. The service checks that incoming paths remain inside managed storage roots. No forecasting model is retrained. ETS, ARIMA, LightGBM and LSTM internal joblib artifacts are loaded only for compatible methods, after validating the model path is inside the internal `models` storage root. External uploads are never deserialized.

The standardized report has `contract_version: 1`, `methodology_version: xai-1.0`, source run IDs, method status, evidence, limitations, and a versioned BI handoff. The current forecasting system is univariate. Calendar and target-derived lag features are internal to LightGBM; the LSTM consumes a target sequence. No external regressors, hierarchical forecasts, or multi-series inputs are claimed.

## Files and database

New files: `agents/xai/pipeline.py`, `agents/xai/service.py`, `agents/xai/requirements.txt`, `agents/xai/test_pipeline.py`, `agents/xai/README.md`, `server/routes/xai.js`, `server/scripts/test-xai-gateway.js`, `public/agents/xai.html`, `public/js/xai.js`, `public/css/xai.css`, and this report.

Modified files: `server/server.js`, `server/db.js`, `server/scripts/schema.sql`, `server/scripts/startAll.js`, `server/scripts/runAllTests.js`, `server/scripts/test-sqlite-workflow.js`, `public/dashboard.html`, `package.json`, `README.md`, `.gitignore`.

The `xai_jobs` table is created for both SQLite and PostgreSQL. It stores user, dataset, forecast and optional evaluation IDs, status, configuration, methodology version, output directory, errors, and timestamps. Report artifacts are stored under `xai/<user id>/<run id>/`: `xai_report.json`, `xai_report.txt`, `method_selection_log.json`, `xai_handoff.json`, and any scenario JSON files. Existing agent artifacts are read without modification.

## API and frontend

Authenticated gateway endpoints under `/api/agents/xai`:

| Method and path | Purpose |
| --- | --- |
| `GET /health` | XAI service health |
| `GET /forecasts` | Owned completed forecasts |
| `GET /evaluations/:forecastId` | Matching completed evaluations |
| `GET /precheck/:forecastId` | Artifact eligibility |
| `POST /run` | Start explanation job; reuse an active run for the same forecast |
| `GET /jobs` | Owned run history |
| `GET /jobs/:id` | Job status |
| `GET /jobs/:id/report` | Completed JSON report |
| `GET /jobs/:id/download` | Download JSON report |
| `POST /jobs/:id/experiment` | Bounded Seasonal Naive hypothetical replay |

XAI Studio at `/agents/xai.html` lets users select a completed forecast and matching evaluation without reuploading data. It displays the ranking leaderboard, model construction, fitted evidence where verified, preprocessing transformations, evaluation reasons, method statuses, quality status, limitations, history, report download, and the Seasonal Naive scenario form. It is linked from the dashboard.

## Implemented explanation methods and compatibility

| Model | Native explanation | Verified forecast reproduction | Other applicable methods |
| --- | --- | --- | --- |
| Seasonal Naive | Seasonal period and observed reference date/value for each exported step | Checked against exported forecast with magnitude-scaled absolute tolerance; synthetic test and HTTP workflow passed | Exact bounded observation delta and desired forecast replay |
| ETS | Saved hyperparameters and fitted scalar parameters; exact additive level, trend, season components only when their sum reproduces exported points | Passed on an existing 12-step ETS run; maximum absolute replay error about `0.0000495` | Historical STL of observations when eligible |
| ARIMA / SARIMA | Saved order plus fitted coefficients if trusted artifact loads | Reproduction check implemented; no real ARIMA artifact verification executed | Coefficients explicitly distinguished from forecast contributions |
| Prophet | Saved configuration and ranking evidence | Not implemented | Component values unavailable |
| LightGBM | Saved engineered feature names, verified recursive forecast replay, and native TreeSHAP contributions per horizon | Synthetic trained model replay and contribution additivity test passed | LIME, permutation, PDP, ICE and ALE unavailable |
| Theta | Saved configuration and ranking evidence | Not implemented | Exact theta-line components unavailable |
| LSTM | Saved network and scaler reconstruction; horizon-specific Integrated Gradients against an observed training window | Synthetic trained network replay, gradient output and convergence tests passed | DeepLIFT, TimeSHAP, WindowSHAP and temporal occlusion unavailable |

The method selector records applicability, availability, selection, success, reason, and limitations. Quick mode runs native evidence, including validated LightGBM tree contributions. Standard and advanced modes additionally attempt robust STL when at least two seasonal cycles exist and run LSTM Integrated Gradients where model replay passes. Standard mode attributes the first and final horizons with 32 integration steps. Advanced mode attributes up to 12 horizons with 64 steps. Methods without validated implementations remain unavailable. No method is shown as successful merely because it is listed.

## Decision explanations, scenarios, and quality

Model selection is traced to the stored holdout ranking metric, leaderboard, eligibility decisions, and chronological split. Preprocessing is traced to recorded quality scores, transformation log, and data contract; no causal accuracy claim is made for individual cleaning steps. Evaluation decision, reasons, corrective actions, reliability breakdown, diagnostics, and interval calibration come from the selected matching evaluation report. Future intervals are not treated as calibrated by future actuals.

The Seasonal Naive experiment changes only the historical observation referenced by a selected horizon step and replays the saved repetition rule. It uses a verified base forecast and bounds the change to ten times the larger of one or the original magnitude. It is hypothetical, not a causal effect. Prediction intervals are not recalibrated. Other model families have no scenario endpoint because an exact inference path has not been validated.

Explanation quality is `not_scored` with a null score. Evidence binding checks and supported model reproduction results are reported separately. LightGBM tree contributions pass an additivity check and LSTM Integrated Gradients report a convergence delta. Faithfulness under perturbation, stability, robustness, surrogate fidelity, and an Explanation Quality Index have not been measured. The BI handoff carries forecast ID, evaluation decision, downstream eligibility from the Evaluation Agent, quality status, limitations, and the prohibition on unsupported causal claims. It is an initial handoff, not a complete BI Agent contract.

## Performance and verification

One saved ETS forecast with 143 historical observations, 12 future points, and a matching evaluation took **1.351 seconds** inside the XAI pipeline on this local machine. The fitted ETS artifact replayed all 12 points; its largest absolute difference from the exported CSV was about `0.0000495`. This is one local measurement, not a throughput benchmark. The full isolated SQLite HTTP workflow took about 16.7 seconds, including service startup, registration, preprocessing, forecasting, evaluation, XAI, scenario, and download.

`npm run test:all` passed after the final LightGBM and LSTM additions: 69 Python unit tests across preprocessing, forecasting, evaluation, and XAI; 15 Node tests across SQLite adapter, evaluation gateway, and XAI gateway; plus the isolated SQLite HTTP workflow. The XAI-specific tests comprise 6 pipeline tests and 6 gateway tests. The XAI pipeline was also run against a saved ETS forecast and its matching evaluation report. Existing evaluation generalization tests passed for diverse targets and frequencies, but the XAI service itself has not been independently tested across all seven saved winner types or multiple industry datasets.

Security checks verified anonymous rejection, invalid ID rejection, forecast ownership, report ownership, invalid settings, and rejection of an evaluation from another forecast. CSRF protection is inherited from the main Express app; the isolated gateway unit app omits that middleware. The real HTTP workflow exercised the main app with CSRF headers. No penetration test or external security audit was performed.

## Dependencies and run commands

The XAI service uses FastAPI, Uvicorn, pandas, NumPy, statsmodels, PyTorch, LightGBM and joblib. LightGBM's native tree contribution interface supplies TreeSHAP values, while Integrated Gradients uses PyTorch autograd. No SHAP, LIME, Captum, or research library was added because their other methods are not enabled.

From the project root, without activating a virtual environment in the terminal:

```powershell
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run start:all
```

Open `http://localhost:3000/agents/xai.html`, log in, select a completed forecast, optionally select its matching evaluation, and start an explanation. Reopen the run from history, download its JSON report, and for Seasonal Naive try a bounded scenario. To run just XAI tests without activation: `.\.venv\Scripts\python.exe -m unittest discover -s agents/xai -p test_*.py` and `node --test server/scripts/test-xai-gateway.js`.

## Remaining work before a complete XAI and BI handoff

Add stronger LightGBM attribution fidelity and training-only reference validation, temporally valid perturbations, and compatible LIME, permutation importance, PDP, ICE, or ALE. Add LSTM attribution stability and verified temporal occlusion, TimeSHAP, or DeepLIFT where suitable. Add verified Prophet and Theta fitted-component extraction, ARIMA impulse response, and other compatible native diagnostics. Implement broader counterfactual and sensitivity engines only for models with validated replay. Add quantitative faithfulness, stability, robustness, temporal coherence, and completeness tests before reporting a numeric Explanation Quality Index. Add richer visualization, cancellation and deletion, broader computational budgets, artifact version hashes, and independent cross-domain XAI generalization tests. The future BI Agent should consume only evidence classes and eligibility that are explicitly represented in a strengthened handoff contract.
