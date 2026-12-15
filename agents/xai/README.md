# GlassBox-BI XAI Agent

XAI Studio is at `/agents/xai.html`. Choose an existing completed forecast and, optionally, a completed evaluation for that same forecast. No dataset upload or model retraining occurs. The authenticated Express gateway checks ownership and run relationships before the local FastAPI XAI service reads saved artifacts. Jobs and status live in `xai_jobs` in PostgreSQL or SQLite. JSON, method selection, BI handoff, and text reports are written under `xai/<user id>/<run id>/`.

The forecasting pipeline is **univariate**. Its LightGBM and LSTM inputs are engineered from the historical target and calendar; external business regressors and multiple series are not passed to those models. The XAI report uses a versioned contract (`contract_version: 1`) and identifies the forecast, dataset, optional evaluation, method status, and limitations.

| Winning model | Current explanation | Attribution status |
| --- | --- | --- |
| Seasonal Naive | Exact historical seasonal references, validated against exported forecast; bounded observation scenario | Exact for the repeated reference when reproduction passes |
| ETS | Saved smoothing configuration; verified fitted parameters and exact additive components where the trusted internal artifact can be reconstructed | Multiplicative or unverified components unavailable |
| ARIMA / SARIMA | Saved orders; verified fitted coefficients where the trusted internal artifact can be reconstructed | Coefficients are not exact forecast contributions; impulse contributions unavailable |
| Prophet | Saved configuration and model selection evidence | Fitted trend and seasonal component values unavailable |
| LightGBM | Verified recursive forecast replay and native TreeSHAP contributions for each horizon, when the trusted artifact and feature metadata match | LIME, independent permutation, PDP, ICE and ALE unavailable |
| Theta | Saved configuration and model selection evidence | Exact theta-line decomposition unavailable |
| LSTM | Saved network and scaler reconstruction, verified recursive forecast replay, Integrated Gradients for selected horizons using an observed training window as reference | TimeSHAP, DeepLIFT and other temporal methods unavailable |

For suitable history, standard and advanced modes compute robust STL **of observed data**. This does not explain an individual future forecast. Forecast reliability comes only from a selected Evaluation Agent run. Explanation quality has no numeric score until a fidelity and stability method is validated. The report records unavailable methods and never substitutes a made-up value.

To run all services without activating a virtual environment in the terminal, set the interpreter for this command only:

```powershell
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run start:all
```

For a separate XAI service: `npm run agent:xai:start` (with an installed Python environment). The service binds to `127.0.0.1:8004`, configurable with `XAI_PORT`; the gateway uses `XAI_AGENT_URL` if it differs. Install XAI dependencies with `python -m pip install -r agents/xai/requirements.txt` using the interpreter you choose. Run XAI tests without activation using `.\.venv\Scripts\python.exe -m unittest discover -s agents/xai -p test_*.py`.

Gateway endpoints under `/api/agents/xai`: `GET /health`, `GET /forecasts`, `GET /evaluations/:forecastId`, `GET /precheck/:forecastId`, `POST /run`, `GET /jobs`, `GET /jobs/:id`, `GET /jobs/:id/report`, `GET /jobs/:id/download`, and `POST /jobs/:id/experiment`. The experiment endpoint supports only a reproduced Seasonal Naive forecast. It changes one referenced historical observation hypothetically and replays the exact seasonal rule. It does not claim causality or recalibrate intervals.

Next research work is stronger attribution fidelity and stability tests, and validated temporal methods before enabling LIME or a numeric Explanation Quality Index. The BI handoff currently carries the evaluation decision, eligibility, quality status, and limitations; it must not be treated as causal evidence.
