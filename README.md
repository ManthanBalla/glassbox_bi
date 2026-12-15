# GlassBox-BI — Enterprise Analytics Platform

**Multi-Agent Explainable AI Framework for Business Analytics, Forecasting, and Decision Intelligence**

The current XAI Agent implementation, run commands, API and scientific limitations are documented in [agents/xai/README.md](agents/xai/README.md).

Agent order: 1 Data Preprocessing, 2 Forecasting, 3 Evaluation, 4 Explainable AI, 5 Business Intelligence and Decision Support. The current Agent 5 implementation and limitations are documented in [agents/business_intelligence/README.md](agents/business_intelligence/README.md).

---

## 🚀 Overview

GlassBox-BI provides five connected agents: data preprocessing, forecasting, evaluation, explainability, and business intelligence. The BI Studio can also analyze an uploaded tabular dataset without a forecast. Authentication, ownership checks, CSRF protection, PostgreSQL or SQLite persistence, and saved agent reports support the workflow.

---

## 🏛️ System Architecture & Data Flow

```mermaid
graph TD
    subgraph Client ["Client Presentation Layer (HTML5 / Vanilla CSS / ES6 / Chart.js)"]
        UI_AUTH["Auth Pages (/login, /register, /forgot-password, /reset-password)"]
        UI_DASH["Dashboard Shell (/dashboard.html)"]
        UI_PREP["Preprocessing Studio (/agents/preprocessing.html)"]
        UI_FC["Forecasting Studio (/agents/forecasting.html)"]
        UI_EVAL["Evaluation Studio (/agents/evaluation.html)"]
        UI_XAI["Agent 4 XAI Studio (/agents/xai.html)"]
        UI_BI["Agent 5 BI Studio (/agents/bi.html)"]
    end

    subgraph Security ["Security & Guardrail Middleware"]
        RATE["Rate Limiters (Auth, Precheck, Run)"]
        CSRF["Double-Submit CSRF Verification (X-CSRF-Token)"]
        JWT_GUARD["JWT Session Guard (httpOnly auth_token)"]
        OWNER_GUARD["Resource Ownership Guard (User ID verification)"]
    end

    subgraph Gateway ["Express API Gateway (:3000)"]
        AUTH_ROUTER["Auth Controller (/api/auth/*)"]
        DATA_ROUTER["Dataset Controller (/api/datasets/*)"]
        PREP_ROUTER["Preprocessing Agent Controller (/api/agents/preprocessing/*)"]
        FC_ROUTER["Forecasting Agent Controller (/api/agents/forecasting/*)"]
        EVAL_ROUTER["Evaluation Agent Controller (/api/agents/evaluation/*)"]
        XAI_ROUTER["XAI Agent Controller (/api/agents/xai/*)"]
        BI_ROUTER["BI Agent Controller (/api/agents/bi/*)"]
        ASYNC_WORKER["Async Job Dispatcher & Status Tracker"]
    end

    subgraph PrepAgentMicroservice ["Data Preprocessing Microservice (FastAPI on :8001)"]
        PREP_FASTAPI["FastAPI Service (service.py)"]
        PREP_PIPELINE["10-Step Time-Series Preprocessing Engine (pipeline.py)"]
        PREP_SCORING["Quality & Readiness Scoring Module (formulas.py)"]
    end

    subgraph ForecastingAgentMicroservice ["Forecasting Microservice (FastAPI on :8002)"]
        FC_FASTAPI["FastAPI Service (service.py)"]
        FC_PIPELINE["10-Step Pipeline Engine (pipeline.py)"]
        FC_MODELS["7 Model Wrappers (Naive, ETS, ARIMA, Prophet, LightGBM, Theta, LSTM)"]
        FC_METRICS["Metrics Engine (metrics.py: MAE, RMSE, sMAPE, MASE)"]
    end

    EVAL_SERVICE["Agent 3 Evaluation FastAPI (:8003)"]
    XAI_SERVICE["Agent 4 XAI FastAPI (:8004)"]
    BI_SERVICE["Agent 5 BI FastAPI (:8005)"]

    subgraph External ["Third-Party External Services"]
        GOOGLE["Google Identity Platform (OAuth 2.0 / OIDC)"]
        GMAIL["Gmail SMTP Server (smtp.gmail.com:587)"]
    end

    subgraph Storage ["Persistence Layer (PostgreSQL or SQLite)"]
        PG_POOL["pg Connection Pool"]
        TBL_USERS[("users")]
        TBL_TOKENS[("password_reset_tokens")]
        TBL_DATASETS[("uploaded_datasets")]
        TBL_JOBS[("processing_jobs")]
        TBL_PROCESSED[("processed_datasets")]
        TBL_ACTIONS[("cleaning_actions (Audit Log)")]
        TBL_FC_JOBS[("forecast_jobs")]
        TBL_FC_MODELS[("forecast_model_results")]
        TBL_FC_POINTS[("forecast_points")]
        TBL_FC_ACTIONS[("forecast_actions (Audit Log)")]
        TBL_EVAL[("evaluation_jobs")]
        TBL_XAI[("xai_jobs")]
        TBL_BI[("bi_jobs and bi_events")]
    end

    UI_AUTH -->|Credentials & Tokens| RATE
    RATE --> CSRF
    CSRF --> AUTH_ROUTER

    UI_DASH -->|API Queries & File Uploads| JWT_GUARD
    UI_PREP -->|Profile, Config & Execution| JWT_GUARD
    UI_FC -->|Precheck, Run & Visualizations| JWT_GUARD
    UI_EVAL --> JWT_GUARD
    UI_XAI --> JWT_GUARD
    UI_BI --> JWT_GUARD
    JWT_GUARD --> CSRF
    CSRF --> OWNER_GUARD
    OWNER_GUARD --> DATA_ROUTER
    OWNER_GUARD --> PREP_ROUTER
    OWNER_GUARD --> FC_ROUTER
    OWNER_GUARD --> EVAL_ROUTER
    OWNER_GUARD --> XAI_ROUTER
    OWNER_GUARD --> BI_ROUTER

    AUTH_ROUTER <-->|OAuth Handshake| GOOGLE
    AUTH_ROUTER -->|Password Reset Dispatch| GMAIL

    PREP_ROUTER --> ASYNC_WORKER
    FC_ROUTER --> ASYNC_WORKER
    EVAL_ROUTER --> ASYNC_WORKER
    XAI_ROUTER --> ASYNC_WORKER
    BI_ROUTER --> ASYNC_WORKER
    ASYNC_WORKER -->|Internal HTTP JSON| PREP_FASTAPI
    ASYNC_WORKER -->|Internal HTTP JSON| FC_FASTAPI
    ASYNC_WORKER --> EVAL_SERVICE
    ASYNC_WORKER --> XAI_SERVICE
    ASYNC_WORKER --> BI_SERVICE

    PREP_FASTAPI --> PREP_PIPELINE
    PREP_PIPELINE --> PREP_SCORING

    FC_FASTAPI --> FC_PIPELINE
    FC_PIPELINE --> FC_MODELS
    FC_MODELS --> FC_METRICS

    AUTH_ROUTER --> PG_POOL
    DATA_ROUTER --> PG_POOL
    ASYNC_WORKER --> PG_POOL

    PG_POOL --> TBL_USERS
    PG_POOL --> TBL_TOKENS
    PG_POOL --> TBL_DATASETS
    PG_POOL --> TBL_JOBS
    PG_POOL --> TBL_PROCESSED
    PG_POOL --> TBL_ACTIONS
    PG_POOL --> TBL_FC_JOBS
    PG_POOL --> TBL_FC_MODELS
    PG_POOL --> TBL_FC_POINTS
    PG_POOL --> TBL_FC_ACTIONS
    PG_POOL --> TBL_EVAL
    PG_POOL --> TBL_XAI
    PG_POOL --> TBL_BI
```

---

## 🤖 Data Preprocessing Agent

The **Data Preprocessing Agent** transforms raw tabular datasets into clean, continuous, gap-free time-series data ready for statistical and machine-learning forecasting.

### Key Architectural Tenets:
1. **Explainability**: Every action produces an entry in an immutable audit trail (`cleaning_actions`) with the step name, column affected, method used, rows/cells affected, and a human-readable sentence.
2. **Time-Series Aware**: Automatically detects chronological indices, infers calendar frequencies (`D`, `W`, `M`, `Q`, `Y`), aggregates duplicate timestamps, and interpolates period gaps.
3. **No Scaling / Normalization Guarantee**: The agent strictly avoids normalization, standardization (z-score scaling), or min-max scaling to prevent data leakage across train/validation splits (scaling is deferred to the Forecasting Agent).
4. **Internal Microservice Isolation**: Built with Python FastAPI, `pandas`, and `numpy`. Operates internally on port `8001` and is never exposed directly to the public browser; the Express API Gateway handles all authentication and dataset ownership before proxying requests.

### 10-Step Transformation Pipeline (Sequential Execution):
1. **LOAD**: Reads `.csv`, `.xls`, or `.xlsx`. Sniffs delimiter and encoding (`utf-8`, `latin-1`, etc.). For Excel files, supports multi-sheet selection (defaulting to the first sheet). Enforces maximum row processing limits.
2. **PROFILE (Before Cleaning)**: Profiles row/column counts, data types, missing value percentages, duplicate rows, constant columns, and numeric distributions. Calculates the initial **Data Quality Score (Before)** (0–100).
3. **STANDARDIZE**: Trims whitespace, standardizes column headers to clean `snake_case`, converts string placeholders (`"n/a"`, `"null"`, `"-"`, `"?"`) to `NaN`, strips currency symbols and percentage signs from numeric candidates, and parses dates robustly.
4. **DETECT COLUMNS**: Auto-detects the date/time column and suggests the primary forecast target column based on token scoring, variance, and completeness.
5. **DUPLICATES**: Removes exact duplicate rows. For duplicate timestamps sharing the same date, aggregates values using configurable strategies (default: `sum` for target column, `mean` for other numeric columns).
6. **MISSING VALUES**: Drops columns exceeding the sparse threshold (default 60% missing). For the target column, applies time-series linear interpolation followed by forward/backward fill for boundary edges. Other numeric columns are imputed using medians; categorical columns use the mode or `"Unknown"`.
7. **OUTLIERS**: Identifies extreme anomalies using IQR (1.5x) or Z-score (3.0x). Default action is **Cap (Winsorize)** to statistical boundaries—never silently deleting rows.
8. **TIME-SERIES ALIGNMENT**: Sorts chronologically, infers uniform frequency, constructs a complete calendar index, and interpolates the target across inserted missing periods.
9. **VALIDATE READINESS**: Checks observation thresholds ($\ge 50$ recommended, $< 30$ fails), non-zero target variance, monotonicity, and continuity. Calculates the **Forecast Readiness Score** (0–100) and **Data Quality Score (After)**.
10. **EXPORT**: Persists cleaned CSV to `/processed/{user_id}/{job_id}/cleaned_data.csv` and writes a machine-readable JSON report with sample previews and the audit log.

---

## 🗄️ Database Architecture (PostgreSQL 18)

All operations are backed by PostgreSQL (port `5433` or `5432`) with an embedded SQLite fallback:

```sql
-- 1. Users Table
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(255) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255),
    auth_provider VARCHAR(50) DEFAULT 'local',
    google_id VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 2. Password Reset Tokens
CREATE TABLE password_reset_tokens (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token VARCHAR(255) UNIQUE NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    used BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 3. Uploaded Datasets
CREATE TABLE uploaded_datasets (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_name VARCHAR(255) NOT NULL,
    file_type VARCHAR(100) NOT NULL,
    file_size BIGINT NOT NULL,
    storage_path TEXT NOT NULL,
    uploaded_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR(50) DEFAULT 'ready'
);

-- 4. Preprocessing Jobs
CREATE TABLE processing_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dataset_id INTEGER NOT NULL REFERENCES uploaded_datasets(id) ON DELETE CASCADE,
    status VARCHAR(50) DEFAULT 'queued',
    config_json JSONB,
    error_message TEXT,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 5. Processed Datasets
CREATE TABLE processed_datasets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_dataset_id INTEGER NOT NULL REFERENCES uploaded_datasets(id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    rows_before INTEGER,
    rows_after INTEGER,
    columns_before INTEGER,
    columns_after INTEGER,
    date_column VARCHAR(255),
    target_column VARCHAR(255),
    frequency VARCHAR(50),
    quality_score_before NUMERIC(5,2),
    quality_score_after NUMERIC(5,2),
    readiness_score NUMERIC(5,2),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 6. Explainability Audit Log Actions
CREATE TABLE cleaning_actions (
    id SERIAL PRIMARY KEY,
    job_id UUID NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE,
    step_order INTEGER,
    step_name VARCHAR(100),
    column_name VARCHAR(255),
    action VARCHAR(100),
    method VARCHAR(100),
    rows_affected INTEGER,
    description TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
```

---

## 📡 API Reference

### Preprocessing Agent Endpoints (`/api/agents/preprocessing`)
| Method | Endpoint | Description | Auth Required |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/agents/preprocessing/profile` | Inspect dataset health (Steps 1–4) & return suggestions | **Yes (JWT + CSRF)** |
| `POST` | `/api/agents/preprocessing/run` | Dispatch full 10-step asynchronous pipeline run | **Yes (JWT + CSRF)** |
| `GET` | `/api/agents/preprocessing/jobs/:jobId` | Poll job execution status (`queued`, `running`, `completed`) | **Yes (JWT)** |
| `GET` | `/api/agents/preprocessing/jobs/:jobId/report` | Fetch full results, before/after scores, checklist, & audit trail | **Yes (JWT)** |
| `GET` | `/api/agents/preprocessing/jobs/:jobId/preview` | Preview first 50 rows of cleaned time-series data | **Yes (JWT)** |
| `GET` | `/api/agents/preprocessing/jobs/:jobId/download`| Stream and download cleaned `.csv` file | **Yes (JWT)** |
| `GET` | `/api/agents/preprocessing/jobs` | Retrieve user's historical preprocessing jobs | **Yes (JWT)** |

### Core Authentication & Dataset Endpoints
| Method | Endpoint | Description | Auth Required |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/register` | Register new user account | No (CSRF) |
| `POST` | `/api/auth/login` | Login with credentials (Rate-limited) | No (CSRF) |
| `GET` | `/api/auth/me` | Fetch authenticated user profile | **Yes (JWT)** |
| `POST` | `/api/auth/logout` | Invalidate session cookies | **Yes (JWT)** |
| `POST` | `/api/auth/forgot-password` | Dispatch reset link via Gmail SMTP | No (CSRF) |
| `POST` | `/api/auth/reset-password` | Apply new password using single-use SHA-256 token | No (CSRF) |
| `GET` | `/api/auth/google` | Initiate Google OAuth 2.0 handshake | No |
| `GET` | `/api/auth/google/callback`| Complete Google OAuth handshake | No |
| `POST` | `/api/datasets/upload` | Upload `.csv`, `.xls`, `.xlsx` file (max 50MB) | **Yes (JWT + CSRF)** |
| `GET` | `/api/datasets` | List user's ingested datasets | **Yes (JWT)** |
| `DELETE`| `/api/datasets/:id` | Remove dataset record and storage file | **Yes (JWT + CSRF)** |
| `GET` | `/api/health` | System diagnostics & PostgreSQL engine status | No |

---

## ⚙️ Configuration & Environment Variables

Copy `.env.example` to `.env` and set your credentials:

```env
# Application Port & URLs
PORT=3000
NODE_ENV=development
APP_URL=http://localhost:3000

# Security Secrets
JWT_SECRET=your_jwt_secret_key_here
CSRF_SECRET=your_csrf_secret_key_here

# PostgreSQL Database Configuration
DB_TYPE=postgres
PGHOST=localhost
PGPORT=5433
PGUSER=postgres
PGPASSWORD=your_postgres_password
PGDATABASE=glassbox_bi

# Google OAuth 2.0 Credentials
GOOGLE_CLIENT_ID=your_google_client_id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your_google_client_secret
GOOGLE_CALLBACK_URL=http://localhost:3000/api/auth/google/callback

# SMTP / Email Configuration (Gmail App Password)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SECURE=false
SMTP_USER=your_email@gmail.com
SMTP_PASS=your_gmail_app_password
EMAIL_FROM="GlassBox-BI Security" <no-reply@glassbox-bi.ai>

# Preprocessing Agent Microservice
AGENT_SERVICE_URL=http://127.0.0.1:8001
AGENT_PORT=8001

# Forecasting Agent Microservice
FORECASTING_AGENT_URL=http://127.0.0.1:8002
FORECASTING_PORT=8002
```

---

## 📈 Forecasting Agent

The **Forecasting Agent** consumes the clean, forecast-ready time-series dataset produced by the Preprocessing Agent (`processed_datasets`), trains a portfolio of competitive forecasting models on a chronological training set, evaluates them on an out-of-sample holdout without data leakage, objectively ranks them, refits the winning model on all data, and generates multi-step future forecasts with 80% and 95% confidence intervals.

### Model Portfolio (Common Interface: `fit`, `predict`, `predict_interval`, `get_metadata`):
1. **Seasonal Naive** (Baseline, always runs): Repeats the preceding seasonal cycle values based on dataset frequency.
2. **ETS / Exponential Smoothing** (`statsmodels`): Automatic additive/multiplicative trend and seasonality order selection.
3. **ARIMA / SARIMA** (`statsmodels`): Autoregressive integrated moving average with AIC-driven grid search.
4. **Prophet** (`prophet`): Additive/multiplicative Bayesian generalized additive model for trend and calendar seasonality.
5. **LightGBM** (`lightgbm`): Gradient boosted decision trees using strictly backward-looking lag, rolling, and calendar features with recursive multi-step forecasting.
6. **Theta** (`statsmodels`): Theta method decomposing the series into dual curvature and trend lines.

### 10-Step Pipeline Sequence:
1. **LOAD**: Reads cleaned time-series data using stored date, target column, and frequency metadata.
2. **TIME-SERIES VALIDATION**: Verifies sorted, monotonic dates, zero target nulls, non-constant values, and minimum observation limits (fails below 24, warns below 50).
3. **MODEL ELIGIBILITY CHECK**: Evaluates length constraints and seasonal cycles per model with logged reasons.
4. **FEATURE ENGINEERING** (LightGBM): Generates lag features (1, 2, 3, seasonal), rolling window statistics (shifted backward), and calendar features.
5. **CHRONOLOGICAL SPLIT**: Holds out the last $H = \min(\text{horizon}, 0.20 \times N)$ observations (minimum 3) without shuffling.
6. **TRAIN & PREDICT HOLDOUT**: Fits models on train split only; generates out-of-sample predictions (recursive for LightGBM).
7. **EVALUATION & BENCHMARKING**: Computes holdout MAE, RMSE, MAPE (handles zero actuals safely), sMAPE, and MASE against the Seasonal Naive baseline.
8. **MODEL SELECTION**: Ranks models by RMSE (or MAE / sMAPE). Flags whether models beat baseline and selects the objective winner.
9. **REFIT & FORECAST**: Refits the winning model on all $N$ observations and forecasts the target horizon with 80% and 95% prediction intervals.
10. **EXPORT & XAI ARTIFACTS**: Exports `forecast.csv`, `holdout_predictions.csv`, `report.json`, model binary (`model.joblib`), and feature metadata (`metadata.json`) for downstream Explainable AI (XAI) analysis.

### Database Tables (PostgreSQL):
- `forecast_jobs`: UUID primary key, user ID, processed dataset ID, status, config JSONB, horizon, selected metric, winner model, error message, execution timestamps.
- `forecast_model_results`: Per-model evaluations (MAE, RMSE, MAPE, sMAPE, MASE, beats_baseline flag, rank, hyperparameters JSONB, training duration, skip reasons).
- `forecast_points`: Predicted future timestamps, point forecasts, and 80%/95% prediction interval bands.
- `forecast_actions`: Granular explainability audit trail logging each pipeline step and decision.

### Express API Endpoints (`/api/agents/forecasting/*`):
- `GET /api/agents/forecasting/datasets`: Lists user's completed preprocessed datasets.
- `POST /api/agents/forecasting/precheck`: Pre-validates series and determines model eligibility with plain-English rationales.
- `POST /api/agents/forecasting/run`: Asynchronously launches the 10-step forecasting pipeline.
- `GET /api/agents/forecasting/jobs/:jobId`: Returns job status for real-time polling.
- `GET /api/agents/forecasting/jobs/:jobId/report`: Full report with winner banner, leaderboard, and audit log.
- `GET /api/agents/forecasting/jobs/:jobId/forecast`: Historical actuals, holdout predictions, and future forecasts with confidence intervals.
- `GET /api/agents/forecasting/jobs/:jobId/download`: Downloads `forecast.csv`.
- `GET /api/agents/forecasting/jobs`: User's historical forecasting runs.

---

## 🏃 Running the Platform

### 1. Install Dependencies
```bash
# Install Node.js backend packages
npm install

# Install Python Preprocessing & Forecasting microservice requirements
pip install -r agents/preprocessing/requirements.txt
pip install -r agents/forecasting/requirements.txt
```

> **Python Compatibility Note**: Compatible with Python 3.11, 3.12, 3.13, and 3.14. All core forecasting libraries (`statsmodels`, `prophet`, `lightgbm`, `fastapi`, `uvicorn`, `scipy`, `pandas`, `numpy`, `joblib`, `scikit-learn`) are verified. Each model wrapper is isolated and fails gracefully if an optional dependency is missing.

### 2. Initialize Database Schema
```bash
npm run db:init
```

### 3. Start All Services Concurrently
```bash
npm run start:all
```
*This command starts all four services simultaneously:*
- **Express Backend API Gateway**: `http://localhost:3000`
- **Data Preprocessing Agent Microservice**: `http://127.0.0.1:8001`
- **Forecasting Agent Microservice**: `http://127.0.0.1:8002`
- **Evaluation Agent Microservice**: `http://127.0.0.1:8003`

To start services individually:
```bash
# Terminal 1: Python Preprocessing Microservice (port 8001)
npm run agent:preprocessing:start

# Terminal 2: Python Forecasting Microservice (port 8002)
npm run agent:forecasting:start

# Terminal 3: Python Evaluation Microservice (port 8003)
npm run agent:evaluation:start

# Terminal 4: Express Backend Gateway (port 3000)
npm start
```

### 4. Running Tests
```bash
# Run local suites and an isolated SQLite end-to-end workflow
npm run test:all

# Run the PostgreSQL-specific API suites when DB_TYPE=postgres and services are running
npm run test:postgres

# Run Core Auth & Database Tests
npm test

# Run Preprocessing Agent E2E Tests
npm run test:preprocessing

# Run Forecasting Agent E2E Tests
npm run test:forecasting

# Run Python Unit Tests
npm run agent:preprocessing:test
npm run agent:forecasting:test
npm run test:evaluation
npm run test:evaluation:generalization
npm run test:evaluation:gateway
npm run test:sqlite-adapter
npm run test:sqlite-workflow
```

`test:sqlite-workflow` starts all four services on temporary ports with a temporary SQLite database. It registers a test user, uploads the sample monthly sales dataset, runs preprocessing, forecasting, and evaluation, verifies report reopening and download, then removes its test artifacts. It requires the project `.venv` on Windows. To use a separate SQLite database for other isolated runs, set `SQLITE_DB_PATH` to its absolute path while `DB_TYPE=sqlite`.

### Evaluation Agent (Agent 3)

Open `/agents/evaluation.html` after signing in. Select a dataset and one of its completed forecast runs, inspect the saved split and evidence, choose expanding or rolling validation, and run the evaluation. A run uses the existing `report.json`, `holdout_predictions.csv`, `forecast.csv`, and, when present, preprocessing `evaluation_source.csv`. It never asks for another upload. Saved evaluations can be reopened and downloaded as JSON.

Install the Python dependencies in the active virtual environment with `pip install -r agents/evaluation/requirements.txt`. The evaluation service reuses forecasting model wrappers; install `agents/forecasting/requirements.txt` for all supported cross-validation models. `npm run start:all` starts the evaluation service along with the existing services. If running services separately, launch `npm run agent:evaluation:start` before starting a new evaluation. The default internal URL is `http://127.0.0.1:8003`; override it with `EVALUATION_AGENT_URL` and `EVALUATION_PORT` when needed.

The authenticated gateway exposes `GET /api/agents/evaluation/health`, `GET /forecasts`, `GET /precheck/:forecastId`, `POST /run`, `GET /jobs`, `GET /jobs/:id`, `GET /jobs/:id/report`, `GET /jobs/:id/download`, and `DELETE /jobs/:id` under `/api/agents/evaluation`. All forecast and evaluation lookups are scoped to the signed-in user. Job records live in `evaluation_jobs` on PostgreSQL or SQLite. Output files are stored under `evaluations/<user>/<evaluation-id>/`. PostgreSQL installs the table from `server/scripts/schema.sql` at startup; an equivalent standalone migration is `server/scripts/migrations/004_evaluation_agent.sql`.

The versioned reliability index uses weighted holdout accuracy (25), chronological cross-validation (20), fold stability (15), residual diagnostics (10), historical interval calibration (10), baseline comparison (10), bias (5), and available integrity checks (5). Missing components add zero and lower evidence completeness. A score requires at least three observed holdout points and 60% weighted evidence completeness. Confirmed validation overlap forces `REJECT`. The score is an engineering quality index, not a probability or prediction confidence. New decisions and score components are saved with methodology version `evaluation-2.0`; earlier saved reports remain readable.

For leakage-safe cross-validation, the agent requires preprocessing `evaluation_source.csv` and retrains the selected model on earlier dates only, fitting imputation and capping within each training fold. Seasonal Naive, ETS, ARIMA/SARIMA, Prophet, LightGBM, Theta and LSTM have retraining adapters in `agents/evaluation/model_registry.py`. Expensive models default to two folds; the advanced fit budget permits two to five. The number of folds, validation horizon, minimum training length, and seasonal period are chosen from available training history, requested forecast horizon, model needs, and measured seasonality. Explicitly requested folds and horizons are respected when feasible; otherwise validation is reported unavailable. Both selected model and baseline are compared on the same validation dates. LSTM requires PyTorch and sufficient history.

The default business policy sets acceptable WAPE to 25%, minimum baseline improvement to 0%, maximum absolute bias to 10%, maximum normalized fold variation to 0.5, minimum observed 80%/95% interval coverage to 65%/80%, minimum evidence completeness to 60%, and risk tolerance to balanced. These are configurable engineering defaults, not universal statistical rules. Advanced settings in Evaluation Studio also allow custom score weights and reliability category thresholds. The report records the applied policy, component formulas, evidence, reasons, and expected purpose for each recommendation. Score comparisons use percentages, baseline ratios, or fold errors normalized by target magnitude, so absolute target units do not determine reliability.

Supported inputs include regular hourly, daily, weekly, monthly, quarterly, and other pandas-recognized time indexes with observed numeric targets; positive, negative, zero-heavy and intermittent series are handled with undefined metrics shown as unavailable. Irregular or invalid timestamps, effectively constant targets, insufficient history, missing original evaluation source, unavailable model dependencies, and failed fold retraining can prevent reliable cross-validation and lead to `INSUFFICIENT EVIDENCE`. Historical forecast runs lacking original evaluation source can still show holdout and baseline metrics. Historical intervals are scored only with observed validation values and at least ten interval observations; future intervals never count as empirical coverage. Stored artifacts cannot prove every feature operation was leakage-free. Model selection on the original holdout may also influence its reported error; independent chronological folds provide additional evidence.

`npm run test:evaluation:generalization` exercises five frequencies, zero-heavy and negative targets, volatility and structural changes, short and irregular series, all seven retraining adapters, distinct saved model winners, all five decision outcomes, and scale and column-name invariance. The isolated SQLite workflow remains the full application smoke test.

The hourly regression tests also verify that holdout and future forecast timestamps retain their time component and fractional targets and predictions retain full numeric precision.

Generalization checks executed on 10 December 2026 with the project virtual environment:

| Check | Actual result |
|---|---|
| Hourly, daily, weekly, monthly, quarterly profiles | 5 of 5 supported and correctly recognized as regular |
| Hourly forecast and evaluation handoff with fractional targets | Holdout and future timestamps remained unique, holdout values matched the original observations, nonzero future predictions retained precision, and validation completed |
| Seasonal, volatile, negative, intermittent, structural-change, and trend targets | 6 of 6 produced chronological validation folds |
| Irregular and constant training series | Both reported validation unavailable; no invented fold scores |
| Seasonal Naive, ETS, ARIMA/SARIMA, Prophet, LightGBM, LSTM, Theta adapters | 7 of 7 produced at least two successful folds in the installed environment |
| Target multipliers `1e-9`, `1e-3`, `1`, `1e9` and renamed target columns | Same decision in all four runs; reliability-score spread below 0.2 points and WAPE spread below `1e-6` |
| Rule cases for ACCEPT, ACCEPT WITH CAUTION, RETRAIN, REJECT, INSUFFICIENT EVIDENCE | 5 of 5 matched the expected decision |
| Balanced versus conservative risk policy | Balanced accepted the controlled case; conservative returned caution |
| Isolated SQLite HTTP workflow | Registration, upload, preprocessing, forecasting, standard and advanced evaluation, report reopen and download passed |

These are controlled regression cases, not proof of accuracy on every industry or future dataset. PostgreSQL deployments, very long series, unsupported irregular indexes and optional dependency combinations require separate validation in their target environments.

To verify manually: sign in, create or select a completed forecast, open Evaluation Studio, select its dataset and run, inspect the precheck, start evaluation, wait for the saved job to complete, review the charts and limitations, download the JSON report, refresh, then reopen it from history. Also check a short or older forecast to confirm unavailable diagnostics are labeled rather than populated with invented values.

### 5. Accessing in Browser
- **Dashboard**: [http://localhost:3000/dashboard.html](http://localhost:3000/dashboard.html)
- **Data Preprocessing Agent**: [http://localhost:3000/agents/preprocessing.html](http://localhost:3000/agents/preprocessing.html)
- **Forecasting Agent**: [http://localhost:3000/agents/forecasting.html](http://localhost:3000/agents/forecasting.html)
- **Login / Register**: [http://localhost:3000/login.html](http://localhost:3000/login.html)
- **System Health Diagnostics**: [http://localhost:3000/api/health](http://localhost:3000/api/health)


## Phase 3 evaluation changes (15 December 2026)

Status: partially implemented. Phase 3 is not complete.

### Implemented evidence corrections

- Evaluation uses the forecasting seasonal period rather than redetecting the selected structure within each fold. Fixed ETS fits cannot silently fall back to another trend or seasonal structure. Fixed SARIMA searches use the saved orders without fallback. Prophet preserves saved yearly/weekly components and changepoint prior.
- Model metadata includes a specification version and SHA-256 fingerprint. Evaluation records a reconstructed specification fingerprint and rejects a conflicting forecast job identity. Legacy artifacts lacking hyperparameters have unavailable mandatory specification evidence.
- Percentage metrics exclude zero actuals for MAPE; zero/zero sMAPE terms contribute zero. Nonfinite predictions at observed targets fail evaluation. Undefined denominators remain null.
- Manual fold requests exceeding history or fit budgets return unavailable rather than being reduced. Automatic horizon reductions are exposed and cannot establish deployment horizon reliability.
- Existing expanding and rolling windows remain chronological. Preprocessing is fitted within each training slice. Historical validation excludes the forecasting selection holdout, but still reuses selection training history and is not an untouched final test.
- Pooled RMSE is sqrt(mean of all squared validation errors), not mean fold RMSE. Pooled WAPE combines absolute-error and absolute-actual totals. Per-lead metrics carry observation counts. Pooled MASE is unavailable because fold-specific scales differ.
- Baseline improvement is 100*(baseline error-model error)/baseline error on matched observations; zero baseline error gives unavailable percentage improvement.
- Residual convention is actual minus predicted. Bias is 100*sum(residual)/sum(abs(actual)); positive means underprediction. Fold variation uses population standard deviation of fold RMSE divided by mean fold RMSE, with its formula and threshold persisted.
- Historical interval coverage is 100*inside/valid observed bounds. Missing bounds are unavailable. Median width, missing/invalid counts, and upper/lower misses are recorded.
- Mandatory requirement gates prevent acceptance when specifications, deployment horizon evidence, intervals, or other mandatory measures are unavailable. Failed numeric requirements reject; integrity failures reject. The existing heuristic score remains explicitly provisional and cannot override these gates.
- Risk profiles set minimum evidence defaults (conservative 80, balanced 60, flexible 50); explicit policy overrides take precedence. Other thresholds retain their documented defaults.
- Downstream evidence includes requirements, validation details, fingerprint, and descriptive BI permission. Predictive future points are withheld for unsuitable decisions.
- Evaluation Studio shows business requirements, an unsaved fold-variation simulator, multicolor charts and cards, and mobile grid rules. The simulator is conservative and does not reproduce every original decision heuristic.

### Verification

- Evaluation: 31 tests passed before the final minor metadata changes; final rerun recorded in the implementation response.
- Forecasting: 23 tests passed. Preprocessing: 28 tests passed.
- Python compilation and Evaluation JavaScript syntax checks passed.
- Saved Walmart Phase 2 artifacts were used, not an old ETS report. Prophet, W-FRI, period 52; two 5-week folds fit within 114 pre-holdout observations. Pooled RMSE 2,698,346.6206; fold RMSE variation 0.36094. Decision: INSUFFICIENT EVIDENCE for a 12-week deployment horizon. The heuristic score was 77.8 before provisional labelling. These folds do not verify a 12-week forecast.
- Browser inventory returned no browsers and native pipe error: system cannot find the file specified. No rendered verification or screenshots at 375/768/1024/1440 were possible.

### Remaining backlog and practical limits

- Phase 1 and Phase 2 grouped forecasting and external feature forecasting remain unsupported.
- Fixed LightGBM and LSTM reconstruction adapters are intentionally unavailable for saved specifications; no silent retuning is accepted.
- Full structural fingerprint comparison across every model, dataset/processing identity validation, and complete transformation provenance remain unfinished.
- Configurable overlapping fold steps, nested final testing, model timeouts, cancellation, and fold progress reporting remain unfinished.
- Full seasonal regime diagnostics, additional charts, accessible tab navigation, and the complete dashboard redesign remain unfinished.
- Evidence completeness remains the sum of available scoring weights; it is not an independent census of required evidence. Heuristic dimensions are correlated. Mandatory requirement gates are evaluated separately.
- Unsupported or very small interval samples require further policy refinement. Approximate ETS/naive intervals are not independently calibrated.
- Existing direct callers of the legacy decision helper retain legacy categories; exported evaluations apply the additional mandatory gates. A shared server simulator and unified decision helper remain unfinished.
- Forecast specification metadata is additive; regenerate legacy forecasts for verified reconstruction. Restart Python services to load changed code. No database migration is introduced.

### Manual verification

1. Run the application and its forecasting/evaluation services using the existing startup instructions.
2. Create a new forecast to persist current model metadata; open Evaluation Studio and select that completed run.
3. Choose expanding or rolling validation. Request a manual fold count beyond available history and confirm evidence is unavailable rather than silently reduced.
4. Run evaluation and inspect effective horizon, saved seasonal period, fold dates, observed counts, pooled errors, interval counts, requirements, and downstream permission.
5. Change the simulator fold threshold; confirm the original decision and historical metrics remain unchanged.
6. Inspect exports and repeat at 375, 768, 1024 and 1440 pixels when browser automation is restored.

## Phase 4 XAI implementation report (15 December 2026)

Status: partially implemented. Important Phase 4 acceptance criteria remain open.

1. **Confirmed defects:** Prophet previously exposed only generic descriptions; ETS expected a wrapper while Forecasting saved a raw fitted result; ARIMA explanation clipped forecasts despite Phase 2 removing clipping; native methods claimed success without replay verification; Seasonal Naive references stopped at 24 steps.
2. **Unconfirmed issues:** No causal business event explanations or fabricated SHAP values were reproduced in the inspected implementation. This was a source review, not exhaustive production verification.
3. **Changes:** Added fitted native explanations, fingerprint and chronology checks, method statuses, quality evidence, structured downstream evidence, local explorer and component charts.
4. **Files:** agents/xai/fitted.py, pipeline.py, test_pipeline.py, test_phase4.py; public/agents/xai.html, public/js/xai.js, public/css/xai.css; this README.
5. **Architecture:** Existing authenticated Express gateway -> local XAI service -> artifact checks -> native/model-specific method -> numerical replay -> evidence report -> restricted DSS handoff. No replacement model is trained.
6. **Pipeline:** Validate metadata and requested evaluation, check forecast dates and frequency, replay fitted predictions, extract components/attributions, verify numerical relationships, retain Evaluation decision, export JSON/CSV/text.
7. **Identity:** Checks forecast job, preprocessing job, Evaluation forecast/dataset/model, target, frequency, seasonal period and supplied model fingerprints. SHA-256 identifies the model file. Missing fingerprints remain legacy limitations; complete processing/dataset lineage and evaluation-run identity proof are unfinished.
8. **Model support:** Seasonal Naive historical references; ETS additive fitted state components including damping; SARIMA coefficients/configuration/convergence; Prophet genuine components; LightGBM recursive TreeSHAP and approximate local surrogate; LSTM saved-network replay and Integrated Gradients; Theta fitted parameters and forecast replay. Some methods expose fewer components than others.
9. **Equations:** Prophet yhat=trend*(1+multiplicative_terms)+additive_terms. Additive ETS yhat=level+trend*sum(phi^k,k=1..h)+seasonal. Seasonal Naive repeats the last m targets using step modulo m. Equations are checked against saved predictions.
10. **SHAP:** Existing native LightGBM TreeSHAP checks exact feature order, recursive replay and bias+sum(contributions)=prediction. Importance is mean absolute contribution across explained future horizons, not a causal percentage or population-global score.
11. **Local surrogate:** Added LIME-style kernel-weighted Ridge on up to the last 256 contiguous historical windows. Lag and rolling features are rebuilt together; calendar and forecast time index stay fixed. Chronological 80/20 surrogate train/test split reports model-output fidelity R-squared. This is approximate, first-step only, and not the lime package implementation. Calendar coefficients may be unidentifiable because those inputs stay fixed.
12. **Other methods:** Historical STL remains distinct from fitted-model attribution. Constrained permutation importance, PDP/ICE and temporal occlusion remain unavailable; no mock values are emitted.
13. **Global evidence:** Native fitted configuration, seasonalities, coefficients and future-horizon SHAP summaries. Representative historical global sampling remains unfinished.
14. **Local evidence:** Future timestamp explorer displays verified components, TreeSHAP rows or historical references. Holdout-model attribution is explicitly unfinished; all current artifact explanations concern the final refit model.
15. **Sensitivity:** Existing Seasonal Naive scenario replay retained; this is hypothetical model response, not a causal intervention. Other-model scenarios are unfinished.
16. **Quality:** Prediction replay maximum absolute error and tolerance, component reconstruction error, TreeSHAP additivity error, Integrated Gradients convergence delta, and surrogate held-out fidelity. No fabricated composite quality score; replay success does not certify attribution stability or forecast accuracy.
17. **Evaluation:** Linked decision, reasons, metrics and usage limits are retained. Downstream eligibility requires ACCEPT/ACCEPT WITH CAUTION, downstream permission, and successful prediction replay. REJECT/INSUFFICIENT EVIDENCE cannot be overridden by a contradictory downstream flag.
18. **Language:** Deterministic insights cite stored selection metrics and verified numerical components. No holiday, promotion, weather or customer causation is inferred from annual seasonality.
19. **DSS contract:** Adds artifact identity, specification fingerprint, processing/forecast/evaluation/explanation identifiers, local explanations, quality, selection evidence, Evaluation evidence, error observations and restrictions. Descriptive historical BI remains permitted.
20. **UI:** Multicolor KPI cards, future prediction selector, component bar chart, transparent method availability, responsive grids and scoped explanatory text. Full tabbed dashboard and all requested chart types remain unfinished.
21. **Browser verification:** No browsers/apps exposed. Native computer-use pipe returned system cannot find the file specified. No screenshots or rendered checks at 375/768/1024/1440 were possible. CSS and JavaScript checks do not establish visual correctness.
22. **Tests:** XAI initially 23 test executions passed (includes inherited regression fixtures); final rerun reported in the task response. Regression suites: Forecasting 23, Evaluation 31, Preprocessing 28. New fixtures cover raw ETS artifact reconstruction, Prophet component reconstruction, missing requested evaluation, seasonal mismatch and insufficient-evidence restrictions.
23. **Walmart:** Used the saved Phase 2 Prophet model.joblib and 12 forecasts. Prediction replay maximum absolute error=0; component reconstruction error=0; all dates Friday; no external regressors. Linked Evaluation decision remains INSUFFICIENT EVIDENCE. This tested native artifact replay and linked restriction evidence, not an authenticated application workflow or complete production lineage chain.
24. **Other fixtures:** Genuine fitted LightGBM recursive contributions and LSTM network replay; synthetic daily Prophet and additive seasonal ETS; Seasonal Naive historical references and scenarios.
25. **Performance:** Initial expanded XAI test execution took 16.82 seconds in this environment. Sample sizes for the local surrogate are explicitly disclosed. Full benchmark, cache, cancellation and timeout management remain unfinished.
26. **Limitations:** Holdout attribution; exhaustive artifact-type verification; complete lineage; attribution stability; complete method registry resource metadata; faithful LIME package parity; constrained permutation/PDP/ICE; comprehensive model-specific charts; full responsive dashboard; authenticated end-to-end testing.
27. **Persistent backlog:** Previous grouped/external feature forecasting, calibrated intervals, Evaluation LightGBM/LSTM reconstruction, full lineage, execution management, full dashboards, responsive verification and large-data DSS support remain open. Phase 4 does not mark these complete.
28. **Compatibility:** XAI report contract version 2 adds fields while retaining existing report fields. Existing models remain loadable where supported. Restart XAI service; no database migration. Artifact files must remain inside managed model storage through the gateway. Legacy missing metadata limits verification.
29. **Manual checks:** Start the existing application services; create a new forecast; evaluate it; select the forecast and linked evaluation in XAI Studio; run explanation; inspect prediction replay, method statuses, local timestamps and component chart; download JSON and verify IDs/decision/eligibility. Repeat with LightGBM to inspect TreeSHAP and approximate local fidelity, and with Seasonal Naive for scenarios. Attempt mismatched artifacts to confirm rejection. Verify mobile layouts once browser access is restored.

Phase 4 tracking correction: anchored .gitignore /xai/ to the root generated output directory, so agents/xai Python source and tests are no longer accidentally ignored. Final XAI rerun: 23 test executions passed in 12.339 seconds. Python compilation, Node syntax checks and diff whitespace checks passed.
## Phase 5 implementation report

**Status — partially implemented and tested.** Historical BI, linked evidence, a guided explorer and a bounded question language work. Full acceptance remains open. This section supersedes earlier BI limits and test counts.

### Findings, architecture and changes

The previous 250,000-row ceiling excluded the original 421,570-row upload. The gateway could substitute forecasting data when the detailed file was missing. Numeric dimension codes could become measures, the original question parser depended on literal names, and a generic mean initially missed the holiday flag. A narrower test detected that last error. The original code already supported standalone data, ownership checks, statistical comparisons, arithmetic scenarios and explicit decision solvers. The existing BI tests passed. No cross-user leak was demonstrated.

The authenticated Express gateway resolves ownership of the upload, processed dataset and linked jobs. FastAPI reads an original CSV or workbook, or the processed run's business_data.csv. Missing detailed files require the original upload or reprocessing. Historical exploration works without model files. Forecast points remain separate. A two-entry in-process cache uses the resolved path and SHA-256. Files are limited to 50 MiB, 1,500,000 rows and 100 columns. Workbook expansion can consume more memory. Numerical calculations use complete eligible observations with floating-point arithmetic. Charts and record pages are bounded.

| Files | Responsibility |
| --- | --- |
| agents/business_intelligence/analysis.py, analytics_engine.py, decisions.py | Loading, semantics, profiles, comparisons, KPIs, grouped calculations, rules and scenario guards |
| agents/business_intelligence/planner.py, questions.py, service.py | Question interpretation, validated operations, evidence and artifact checks |
| server/routes/businessIntelligence.js, server/server.js, package.json, package-lock.json | Authenticated routing, evidence registry checks and locally served Chart.js |
| public/agents/bi.html, public/js/bi.js, public/css/bi.css | Nine views, guided queries, linked results, charts and downloads |
| agents/business_intelligence/test_phase5.py, benchmark.py, browser_smoke.py | Regression, performance and offline Chrome tests |
| server/scripts/test-bi-gateway.js, test-sqlite-workflow.js, startAll.js | Gateway tests, updated report contracts, authenticated integration and child-process shutdown |
| Root and BI agent README files | Operating instructions, results and open work |

### Implemented behavior

- Semantic detection uses column names, types, up to 512 initial rows for hints, and full-column missing and distinct counts. Inferred roles remain tentative. Recognized identifier columns in CSV retain leading zeros. Recognized rates, balances, stock and similar measures suppress automatic sums. Units, grain and definitions require business review.
- Profiles cover missingness, uniqueness, extrema, quartiles, selected percentiles, dispersion, skew, kurtosis, negative and zero counts, frequency tables, Boolean counts and date coverage. Automated findings include missingness of at least 10%, unusual observations using 1.5 IQR fences and categorical concentration. These review criteria do not establish cause.
- Relationships include Pearson and Spearman for varying numeric pairs with at least eight matched rows, grouped statistics, monthly means and contingency counts with Cramer's V. Chi-square p-values are withheld for expected counts below five. Scatter charts sample up to 300 pairs. Repeated observations may invalidate independence assumptions.
- Explore supports a measure, up to two dimensions, exact value filters, inclusive calendar dates, daily through annual buckets, ordering, page sizes and record drill-down. A consistent weekday is retained for weekly observations. Growth uses 100 × change / positive previous value. Three-period averages use successive observed buckets. Partial periods and missing buckets can distort comparisons.
- KPIs include totals, mean, median and distinct counts. Weighted mean uses sum of matched products divided by positive matched weight with negative weights rejected. Contribution uses group total divided by a positive selected total. Pareto requires nonnegative groups sorted by descending total. The default cumulative target is 80%. Profit subtracts matched costs from revenue. Margin divides matched profit by positive revenue. Average order value uses distinct eligible order IDs. Purchase frequency and repeat rate use distinct orders per observed customer. Budget remaining and net income use matched inputs. Confirm that repeated budgets, order amounts and currencies have compatible grain.
- The deterministic question parser resolves tokens and aliases into constrained operations. No external LLM, SQL generation or executable question syntax is used. Plans, source class, evidence and limitations accompany answers. Ambiguous requests can ask for a measure, dimension or date. The immediately prior question in the same owned job supplies context. Reset context clears it. Try top five stores by sales, Now only show 2012, Compare them by department, Show this as a bar chart, Which one had the highest growth? Growth in this sequence compares the first and last observed dates for matched groups. Unsupported phrasings can still be misinterpreted. Verify the plan and use Explore for complex filters.
- Charts include time lines, area, vertical and horizontal bars, grouped and stacked bars for small complete selections, histograms, scatter, range and quartile boxes, contingency shading, small complete donuts, Pareto and eligible forecast bounds. Explore filters apply to that view. CSV covers the displayed page, JSON includes the dataset report and query selection, PNG captures the current chart and browser printing covers the visible view. The executive JSON is the original report snapshot. The evidence view lists the latest 40 saved events.
- Predictive use requires ACCEPT or ACCEPT WITH CAUTION and explicit downstream suitability. A selected XAI run must also permit use. Checks cover linked IDs, model, processing metadata where available, specification conflicts, dates, horizon, frequency and changed file hashes on subsequent evidence queries. Restricted reports retain reasons and reconstruction quality while withholding future points. Eligibility never establishes causal effects or segment forecasts.
- Objectives prioritize evidence about concentration, quality, changes, revenue or expenses. Change rules check the last three equally spaced dates for declining totals with matching counts and review variability using sample SD divided by a positive mean. The adjustable 30% default is a screening setting. Match against operational context before acting. No savings, inventory actions or promotion effects are inferred.
- Arithmetic scenarios apply total × (1 + assumed percent / 100). Explicit alternatives use min-max weighted scores with benefit or cost direction, or vector-normalized TOPSIS. Missing inputs require completion. AHP checks consistency. Monte Carlo uses specified independent inputs and a linear outcome. Continuous optimization requires explicit bounds, constraints and objective coefficients. Rankings reflect supplied preferences.


### Walmart results

An independent CSV and Decimal pass checked the original file. It had 421,570 records, 5 columns, 45 stores, 81 departments and 143 Fridays from 2010-02-05 through 2012-10-26. There were 1,285 negative observations, 73 zeros, 29,661 holiday rows and 391,909 nonholiday rows. The processed detailed file returned the same historical sum. Amounts below are in source units.

| Question | Actual result |
| --- | --- |
| 1. Historical total | 6,737,218,987.11 |
| 2. Entities | 45 stores and 81 departments |
| 3. Highest store | 20 with 301,397,792.46 |
| 4. Highest department | 92 with 483,943,341.87 |
| 5. Top ten stores by total | 20, 4, 14, 13, 2, 10, 27, 6, 1, 39 |
| 6. Lowest historical total | Store 33 with 37,160,221.96 |
| 7. Holiday comparison | 505,299,551.56 across 10 holiday weeks, averaging 50,529,955.16. Other weeks totaled 6,231,919,435.55 across 133 weeks, averaging 46,856,537.11. Coverage and seasonality can differ. |
| 8. Highest week | 2010-12-24 with 80,931,415.60 |
| 9. Lowest week | 2011-01-28 with 39,599,852.99 |
| 10. Trends | 33 monthly buckets. Annual totals were 2,288,886,120.41 in 2010, 2,448,200,007.35 in 2011 and 2,000,132,859.35 in 2012. First and last years are partial. |
| 11. Comparable coverage | February and May had equal observed date counts across years. Combined totals were 377,043,917.38, 367,979,486.03 and 380,830,058.99 respectively. Entity coverage may differ. |
| 12. Histogram | 421,570 observations with median 7,612.03 |
| 13. Store distributions | All 45 returned without an explicit selection. A second query selected stores 1 and 20. Store 20 had median 16,249.78 and extrema −798.00 and 422,306.25. |
| 14. Contributions | Separate store and department shares. Store 20 contributed 4.47% and department 92 contributed 7.18%. |
| 15. Unusual weeks | 12 weekly totals outside 1.5 IQR fences |
| 16. Change | Requested dates and one dimension. Using stores and 2012-10-19 to 2012-10-26, the increase was 421,705.72. Store 22 added 116,394.74 and store 16 fell 101,428.83. |
| 17. Pareto | 27 of 45 stores reached at least 80% of the total |
| 18. Negative observations | 1,285 |
| 19. Model selection | Prophet holdout RMSE 1,477,367.3811 versus baseline 1,562,916.0122, an improvement of 5.47% |
| 20. Trust | INSUFFICIENT EVIDENCE. Two five-week validation folds fell short of the requested 12 weeks. Leakage checks remain incomplete. |
| 21. Recommendation | Rely on historical investigation and collect matching validation evidence before predictive decisions. |
| 22. Hypothetical 10% increase | 7,410,940,885.82 |
| 23. Profit margin | Unavailable because cost or profit data is absent |

The saved Prophet forecast and evaluation reports were exercised with the raw Phase 4 native component output. All 12 Friday dates and component sums matched saved forecasts within 0.00001. The recorded reconstruction error was zero. BI returned restricted status and no usable future points. This direct calculation lacks a full authenticated Walmart XAI job chain. Separate authenticated integration exercised Seasonal Naive through all agents.
### Verification and performance

Python unittest discovery passed 28 preprocessing, 23 forecasting, 31 evaluation, 23 XAI and 18 BI test executions. Counts include inherited tests. Node passed 19 BI, evaluation and XAI gateway tests. The isolated SQLite HTTP workflow passed login, upload, processing, forecasting, evaluation, XAI, full and standalone BI, a filtered query, a dataset without dates, report downloads and owned test-run deletion. A Windows teardown failure after the first checks was corrected with child process messaging. The rerun exited cleanly. Warnings included pandas frequency inference, Prophet deprecations and optimizer convergence on some earlier fixtures.

Synthetic data checked net income 110, remaining budget 40, order value 40, margin 30%, repeat rate 50%, purchase frequency 1.5 orders per customer, mean stock 20, manufacturing units 50, mean patient duration 4, website visits 26, mean employee age 31, generic sum 6 and mean percentage 12.5. Tests cover missing pairs, identifiers, negatives, nonadditivity, filters, multiple dimensions, growth, follow-ups, relationship edge cases, rule thresholds, safe operations, changed artifacts and export values. Domain fixtures establish arithmetic behavior only.

Offline headless Chrome passed 375, 768, 1024 and 1440 CSS pixel frames using the real page scripts, styles and local Chart.js with synthetic API responses. All nine views were checked for page overflow. Assertions covered KPI presence, filter submission, chart creation, switching to horizontal bars, CSV and JSON contents, drill-down, reset and a chat answer. Native touch interaction, visual accessibility, all chart variants, error and loading states, PNG, print and a logged-in browser journey remain unverified.

One local benchmark measured the following. Cache reads still hash the source. Frame bytes use pandas deep memory estimates. Payload bytes measure serialized JSON. These exclude process peaks, transport and browser paint.

| Rows × columns | Groups | Load ms | Cached ms | Overview ms | Top ten ms | Frame bytes | Report / query bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 × 3 | 50 | 6.71 | 1.27 | 78.89 | 2.26 | 6,812 | 8,423 / 2,078 |
| 10,000 × 80 | 5,000 | 71.85 | 3.99 | 186.45 | 4.60 | 6,847,912 | 204,691 / 2,142 |
| 421,570 × 5 | 45 | 256.23 | 31.77 | 476.42 | 18.50 | 35,412,012 | 12,264 / 2,180 |
| 1,000,000 × 3 | 500,000 | 252.59 | 16.98 | 585.29 | 1,081.28 | 70,777,912 | 8,497 / 2,240 |

### Remaining limitations and backlog

- Phase 5 remains partial. Improve semantic overrides, ambiguous grammar, multi-filter conversation handling, session isolation across concurrent tabs in a single job, domain definitions for retention and turnover, period comparability, skipped-date diagnostics and multi-measure analysis. A role heuristic can mistake an unfamiliar identifier or rate for an additive measure.
- Expand objective and rule configuration, chart families such as maps, waterfall, calendar and treemap views, cross-view filters, scenario comparison, accessible interaction and integrated Excel and native PDF reports. The explorer offers one explicit category filter plus drill-down. A page of records can show fewer than 50 rows. High-cardinality output is bounded. Frequent event logging can increase database storage.
- Complete grouped and external feature forecasting, interval calibration, model-internal leakage verification, fixed LightGBM and LSTM evaluation reconstruction, complete evaluation and legacy artifact lineage, holdout attribution, full SHAP and LIME functionality and remaining XAI methods.
- Continue execution management, cancellation, concurrency and peak memory testing, dashboard redesign across agents, responsive testing across real devices and authenticated end-to-end browser and PostgreSQL coverage. SQLite API coverage and synthetic Chrome checks are separate. No production capacity estimate is established.

### Compatibility and manual reproduction

Use the existing project virtual environment with each agent's requirements and a current Node installation supporting the repository's native SQLite package. Run npm ci on a fresh checkout for local Chart.js. Restart Express and the BI service together. No database migration was added. The BI report contract is version 2. Older processed runs without business_data.csv need reprocessing or the original upload. Keep FastAPI agents private behind the authenticated gateway. Legacy XLS needs xlrd.

```powershell
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
foreach ($agent in 'preprocessing','forecasting','evaluation','xai','business_intelligence') {
  & $env:PYTHON_BIN -X utf8 -m unittest discover -s "agents/$agent" -q
}
node --test server/scripts/test-bi-gateway.js server/scripts/test-evaluation-gateway.js server/scripts/test-xai-gateway.js
node server/scripts/test-sqlite-workflow.js
& $env:PYTHON_BIN agents/business_intelligence/browser_smoke.py
& $env:PYTHON_BIN agents/business_intelligence/benchmark.py uploads/user_1/1797260995190-864906_train.csv
npm run start:all
```

The SQLite workflow uses the Windows project virtual environment. Set CHROME_BIN to override the default Chrome executable. Omit the CSV argument for synthetic benchmarks alone. The Walmart regression skips if the original local upload is absent.

1. Sign in at the configured Express address, upload the source CSV and open /agents/bi.html. Choose Original uploaded data and Data analytics with no linked model. Run analysis and verify row counts, roles and totals.
2. In Explore select Weekly_Sales, sum, Store and descending order. Apply, inspect the top ten, switch to Pareto and open a group. Verify the active filter and record count, then reset. Repeat using Date, week and time order to inspect rolling means and flagged weeks.
3. Choose Investigate changes with Store and Date. Adjust the variation threshold. Compare the supporting counts, totals and assumptions before acting. Export CSV, JSON and a chart. Confirm that the JSON selection contains the applied plan and source fingerprint.
4. In Ask run the Walmart questions and follow-ups above. Use Reset context before a new analysis. Check unavailable profit margin and the hypothetical scenario. In Decisions supply criteria with weights summing to one and complete alternative values. Change a weight and compare the ranking.
5. Process the same upload, forecast, evaluate and explain the same run. Select Detailed business data and Full DSS evidence with matching jobs. Verify model identity, decision, usage limitations and the downloaded report. Repeat with a restricted decision and verify future points are withheld. Confirm a different account cannot retrieve the job.
6. Upload a CSV containing region, measure and cost without dates. Run standalone BI and confirm grouping and numerical questions work. Reopen history, inspect the evidence log and check that a fresh job starts with separate context.


## Phase 6 audit and consolidated backlog

The following inventory captures the starting state. P0 covers correctness and isolation, P1 covers analytical and integration gaps, and P2 covers presentation and extended coverage. The implementation log below records changes against this baseline.

| Priority and area | Initial status and cause | Dependency and acceptance test |
| --- | --- | --- |
| P0 processing grain | Confirmed two-stage aggregation can weight days equally. No weighted rule. | Preserve business rows, anchor once, compare cleaned and evaluation totals to hand calculations with repeats, gaps and rates. |
| P0 semantic safety | Partial overrides, ambiguous stock and percentage names | Require explicit compatible rules, test IDs, no dates and business-only processing. |
| P0 authentication and ownership | Confirmed static fallback signing key and broad CORS. Ownership checks already exist. | Require deployment secret, constrain origins, test anonymous and second-account access to jobs and exports. |
| P0 lineage | Partial job checks and file hashes. No common verified input manifest. | Bind processing input, run, model and downstream reports. Reject modified artifacts before replay and retain historical access. |
| P0 validation | Fixed LightGBM and LSTM folds rejected. Configuration depends on fitted state. | Freeze schema and settings, refit per fold, test recursive predictions, fold dates, seeds, transforms and mandatory gates. |
| P0 reliability | Longer validation and calibrated intervals unverified. Limited independent history. | Test nonoverlapping fold capacity, nesting, width, coverage and explicit unavailability. |
| P1 forecasting | No group execution or known-future feature path | Train per composite key under budgets. Check sparse groups, model isolation, aligned future features and missing-input rejection. |
| P1 explanations | Final artifact replay only, approximate surrogate, missing dependence diagnostics | Replay holdout artifact and verify selected methods on real fits with scale, feature order, local fidelity, additivity and restriction checks. |
| P1 BI and decisions | Partial grammar, context shared across tabs, limited scenarios and filters | Compare scoped results against exact totals and deltas, reject unsupported conditions and verify recommendations and multi-step questions. |
| P1 exports | No native workbook or PDF | Recompute authorized selection, reopen both formats, check values, filters and restricted evidence. |
| P1 operations | Partial polling and timeouts, missing cancellation, duplicate controls and resource budgets | Test simultaneous submissions, failures, cancellation, progress and bounded workloads across services. |
| P1 product shell | Fragmented page navigation and inconsistent controls | Exercise all auth, dashboard, studio, workspace, settings and report surfaces at four widths, including keyboard navigation and errors. |
| P2 charts | Limited families and incomplete accessible alternatives | Validate bins, quartiles, contributions, series and uncertainty against actual evidence, test empty states and chart controls. |
| P1 release coverage | HTTP workflow and isolated BI layout verified separately. Browser journey and production load unverified. | Exercise authenticated persistence, cross-user checks, all previous regressions, real weekly data and multi-domain fixtures. Measure timings without inferring production capacity. |


## Phase 6 implementation report

**Release assessment — partial.** This section supersedes earlier capability and test counts. The table above records the starting backlog. Current support depends on the stored artifacts, selected model and available history.

### Corrections and evidence

| Area | What changed and why | Remaining boundary |
| --- | --- | --- |
| Processing | Aggregating before calendar bucketing distorted averages when dates repeated. Aggregate once at the requested grain. Use paired observations for weighted means, reject negative weights and preserve unfilled detail in observations.csv. Keep business_data.csv, evaluation_source.csv and cleaned_data.csv separate. | Confirm inferred semantics, especially stock, rate, weight and identifier fields. Reprocess old uploads for the detail artifact. |
| Forecasting | Fit each selected composite key independently. One to three dimensions, five groups by default, twenty maximum. Missing keys are excluded and counted. Each series needs ten observed periods and at least 70% coverage before model-specific checks. Child folders store splits, model selection, predictions and fitted artifacts. | No hierarchy reconciliation. Groups and scheduled inputs run separately. Group selection at forecast time preserves the aggregate series. |
| External inputs | LightGBM can consume one to eight finite numeric scheduled inputs. History must align to the series with one value per date. Future rows must cover every lead in order. Save column mapping, identity transform, availability and future values. | Origin availability is a user declaration. Unknown schedules, historical-only predictors and unscheduled missing values are unsupported. Scenario inputs remain assumptions. A different winning model can use none of the offered columns. |
| Uncertainty | Keep model-native bounds where available. Seasonal Naive can use lead-specific empirical absolute errors with at least 20 spaced observations. Examine interval evidence for approximations and unavailable bounds. | Sparse tails, overlapping regimes and distribution shifts limit calibration. A nominal level alone cannot establish coverage. |
| Evaluation | Fixed model configuration and per-fold learned state are separate. Rebuild recursive features, scalers and sequence context within each fold. Reject incompatible evidence. Check observed outcomes at the requested lead even for manually shortened validation. Re-evaluate each linked group independently. | Holdout selection reuses historical evidence. Obtain independent future outcomes before claiming deployment accuracy. |
| Explainability | Verify holdout and final predictions against their corresponding fitted artifacts. Use model components or references, LightGBM TreeSHAP and LSTM Integrated Gradients where supported. Group explanations use the child artifact and linked child evaluation. | Replay establishes numerical reconstruction. It cannot establish causality or future reliability. |
| Tree diagnostics | Compare LIME package fits with two seeds separately from the historical-window Ridge approximation. Vary lag 1 over quantiles for PDP and ICE with up to 32 recent windows, rebuilding rolling inputs. Joint permutations measure holdout RMSE changes on fixed recursive feature rows. | First-step dependence fixes the calendar and external schedule. Perturbed features may violate observed correlations. Permutation results describe fixed rows and exclude downstream recursive feedback. |
| BI and DSS | Two selection filters, bounded scenarios, contribution breakdowns, observed comparisons, decision criteria and follow-ups use calculated evidence. Fixed top-count parsing that consumed digits from dates. Scope chat history to the owned run and conversation. Group forecasts require matching child evidence and applicable aggregate and child approvals. | Supported requests use a bounded grammar. Specify the dimension and dates for change attribution. Signed offsets can make a contribution exceed 100%. Arithmetic scenarios assume the supplied change. |
| Exports | Recompute the selected query on the server. OpenPyXL writes numeric cells and forces user text to strings. ReportLab creates a paginated PDF with signed bars for up to ten groups. Authorized downloads check the requested format. | Results cover the displayed page. Dataset and run sections retain their original scope. PDF summarizes long values, omits raw records and profiles, and has limited font coverage. |
| Lineage | New manifests bind input hashes, run identity, model specification, feature contract, dates, predictions, training history and models. Evaluation and XAI link their source reports. Child identities derive from group keys. Rebuild downstream jobs after changing evidence. | Older jobs without manifests have weaker verification. Hashes detect changed content relative to a trusted manifest. |
| Operations | A process-local execution registry exposes active work, elapsed time, owner cancellation, timeouts, duplicate rejection and limits of four per owner and 32 overall. Resubmit a failed job to retry. | Cancellation interrupts the gateway and signals Python work at checkpoints. An in-progress native fit can continue. No distributed queue or restart recovery. |
| Access | Production requires JWT_SECRET. A missing development secret results in a temporary key. Browser origins use FRONTEND_ORIGIN. Gateway checks and owned directories constrain access. | Keep agents private and model files under trusted application control. Configure persistent secrets for stable sessions. |

### Interface and files

The shared workspace covers the dashboard and all five studios. It adds a collapsible navigation rail, upload selector, activity and cancellation controls, recent work, density and motion preferences, keyboard navigation and logout. Login, registration, password help, reset and the error page share the visual theme. Evaluation and Explainability include report section links. Processed datasets and linked runs retain their own selectors.

Chart surfaces include historical and future series, prediction ranges when available, observed versus predicted values, residuals, grouped bars, contribution waterfalls, signed model components, lag attribution, LIME seed comparisons, dependence lines and permutation effects. Evidence tables and expandable values remain available. Availability varies by model and data. Some advanced reports still expose JSON, and chart interaction and accessibility vary across studios.

Primary changes are in these paths, including their associated tests.

- `agents/preprocessing/pipeline.py`, `agents/lineage.py`, `agents/forecasting/{pipeline,models,segments,service}.py`
- `agents/evaluation/{pipeline,validation}.py`, `agents/xai/{pipeline,sensitivity}.py`, `agents/business_intelligence/{analysis,analytics_engine,planner,questions,service,exports}.py`, agent requirements and `agents/walmart_regression.py`
- `server/server.js`, `server/middleware/{auth,execution}.js`, five agent routes under `server/routes`, test runners and browser workflows under `server/scripts`
- `public/*.html`, `public/agents/*.html`, `public/css`, `public/js` including workspace.css and workspace.js, package.json and package-lock.json

### Local performance

Run `.\.venv\Scripts\python.exe agents/business_intelligence/benchmark.py uploads/user_1/1797260995190-864906_train.csv` with the local fixture. The first three cases are generated. Timings below are single-run milliseconds on the development machine. The group query returns a bounded page. Frame bytes exclude process overhead.

| Rows × columns | Groups | Parse | Cache | Overview | Group query | Frame bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 × 3 | 50 | 15.83 | 1.03 | 11.72 | 2.41 | 6,812 |
| 10,000 × 80 | 5,000 | 83.45 | 3.87 | 196.49 | 4.26 | 6,847,912 |
| 1,000,000 × 3 | 500,000 | 482.17 | 33.90 | 629.15 | 1,282.23 | 70,777,912 |
| 421,570 × 5 | 45 | 281.99 | 32.48 | 563.17 | 24.34 | 35,412,012 |

The million-row report and query serialized to 8,497 and 2,240 bytes respectively. The Python process still loads the frame. Production concurrency, disk contention and long-running memory use remain unmeasured.


### Verification and reproduction

Use the project root in PowerShell. Verified locally with Node 24.14.0, Python 3.14.3, the project virtual environment, SQLite and installed Chrome. Use compatible packages for your platform. Model replay requires the original libraries and compatible versions. Keep the local upload outside version control. On a clean installation create .venv, run npm ci and install the requirements of all five agents into that environment.

```powershell
$env:PYTHON_BIN = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:DB_TYPE = 'sqlite'
node server/scripts/runAllTests.js
$env:GB_BROWSER = '1'
$env:GB_SCREENSHOTS = Join-Path $env:TEMP 'glassbox-phase6-layout'
node server/scripts/test-sqlite-workflow.js
Remove-Item Env:GB_BROWSER
& $env:PYTHON_BIN -X utf8 agents/walmart_regression.py
```

Set CHROME_BIN when Chrome is installed outside the Windows default location. Set WALMART_CSV to the full train.csv path when the original local upload is absent. The browser test uses real test accounts, temporary SQLite and six services on local ports. The runner invokes unittest discovery separately under each agent directory, runs Node tests for the SQLite adapter, execution manager and Evaluation, XAI and BI gateways, then runs the SQLite workflow.

| Browser views | 375 px | 768 px | 1024 px | 1440 px |
| --- | --- | --- | --- | --- |
| Registration, login, forgot password, reset password and 404 | Pass | Pass | Pass | Pass |
| Dashboard and upload controls | Pass | Pass | Pass | Pass |
| Data preparation and saved report | Pass | Pass | Pass | Pass |
| Forecasting and group summaries | Pass | Pass | Pass | Pass |
| Evaluation and group decisions | Pass | Pass | Pass | Pass |
| Explainability and local evidence | Pass | Pass | Pass | Pass |
| BI overview, Explore, chat, scenario and decisions | Pass | Pass | Pass | Pass |

Pass means no detected document or monitored container overflow and no uncaught page exceptions in the exercised states at 900 px height. Scrollable tables and tab strips can scroll internally. Screenshots are saved in the configured temporary directory. Chrome exercised Enter login, a mobile menu opened by keyboard, Escape dismissal, settings, report section links and reduced motion. Full screen-reader, zoom, keyboard and contrast audits across every state remain open.

The integrated test registers and authenticates, uploads a two-region monthly fixture, runs processing, grouped forecasting, standard and advanced evaluation, XAI and BI over authenticated HTTP, then checks saved reports, downloads and restrictions. The South series has twice the North values. Tests compare the two holdout RMSE values and first forecasts, linked evaluation decisions and BI group visibility. A second account received 404 for the first account's BI report, download, events and native export. Tests also cover stale model files, conflicting submissions, owner-only cancellation, retry, failed fits, unavailable evidence and formula-like workbook text.

Chrome signs in independently, uploads another CSV, opens each saved report, checks group summaries and KPI cards, starts a new linked XAI job, filters a no-date BI dataset, downloads both native formats, asks a question and follow-up, checks a scenario, signs out and verifies saved history after a new login. Other agent submissions use HTTP. The workflow is a combined API and browser test. It does not establish full click-only coverage. Independent tests reopen the Excel and PDF content.

In one local run the small browser upload took 58 ms, applying a query through the second animation frame took 182 ms, and XLSX and PDF downloads took 1,790 and 411 ms respectively. Polling detected completion of the grouped forecast in 1,043 ms, evaluation in 1,038 ms and XAI in 7,108 ms. These include polling sleeps and do not isolate model fit or chart painting time.

### Manual walkthrough

1. Set PYTHON_BIN and DB_TYPE as above. Run `npm run start:all` and open `http://localhost:3000/register.html` with the default port. Register, sign in and upload `samples/monthly_sales_trend_seasonal.csv`.
2. In Data preparation select the upload, date, sales, month start (MS) and sum. Confirm the interpretation, run and inspect the aligned series, transformations and missing values. Verify the processed dataset appears in Forecasting.
3. Select Seasonal Naive and three months. Run, inspect the chronological split and leaderboard, then choose the saved forecast in Evaluation. Use three folds of three months. Inspect observed lead counts and decision reasons. Select this forecast and evaluation in Explainability. Run and switch forecast dates to check seasonal reference dates.
4. To reproduce groups, append a region column and duplicate each monthly row as North and South with twice the sales in South. Upload and process that file at the same frequency. Select region in Forecasting, leave keys empty and use budget 2. Inspect both series in Forecasting, Evaluation and Explainability, then link these runs in full BI. Restricted groups must have no BI prediction points.
5. For a separate scenario on the original monthly file select LightGBM, horizon 3, the scenario option and marketing_spend. Supply the following JSON. Confirm historical availability only for a fixture where spending was genuinely scheduled at each origin. Remove a row to check rejection.

```json
[{"date":"2024-01-01","marketing_spend":1800},{"date":"2024-02-01","marketing_spend":1900},{"date":"2024-03-01","marketing_spend":2000}]
```

6. Upload a CSV with columns region and measure and rows A,10 then B,5 then A,-2 then B,0. Run historical BI directly. Choose measure, group by region and filter A. Verify 8 and an assumed 10% increase to 8.8. Download XLSX and PDF and verify the filter. In a fresh chat ask “Total measure” and “Now group by region”. Expect 13 overall, A at 8 and B at 5. Sign out and back in to check history.
7. For additional domain cases use the generated fixtures in test_phase5.py and test_phase6.py across the agent directories. They cover income and expenses, costs, orders and customers, stock, production units, visits, ratios, generic numeric data, missing dates, multiple dimensions and known and unknown schedules. Use samples/gap_demand.csv and samples/short_series_triggers_skipped.csv for gaps and limited history. Verify the reported skips and evidence restrictions.


### Regression results and remaining work

**157 tests passed** in the local run of `node server/scripts/runAllTests.js`. Preprocessing passed 30, Forecasting 27, Evaluation 33, XAI 23, BI 20 and Node 24. The authenticated SQLite integration and separate Chrome run also passed. The Node test runner reported zero failures or skips. Node syntax checks on public scripts, server scripts, routes and middleware passed. The prior suite remains included.

**Walmart regression passed** from the original 421,570 rows, 45 stores and 81 departments. Total sales were 6,737,218,987.11. All 143 Friday totals matched a direct aggregation of the original CSV with zero difference. A prior per-group summation path changed a few floating-point totals and affected Prophet fitting. Using the native grouped sum restored the weekly inputs. Chronological training used 114 observations, followed by 29 held out. The selected Prophet RMSE of 1,477,367.3811 improved 5.47% over Seasonal Naive at 1,562,916.0122. Maximum absolute replay error was zero for both saved fits.

Evaluation returned **INSUFFICIENT EVIDENCE** for the 12-Friday forecast. The seasonal minimum of 104 leaves ten training dates for two five-step validation folds. Two full 12-step folds need at least 128 training observations under this policy. No validation fold observed lead 12. BI withheld forecast points. Historical analysis remains available.

The regression exercised all 23 questions. It returned 21 answers, requested a dimension and two dates for question 16, and declined margin for question 23 because profit and cost were absent. A follow-up comparing stores on October 19 and 26, 2012 calculated a net increase of 421,705.72. The script checks response statuses and core numeric invariants. Separate BI tests check numerical fixtures. The script does not independently prove every sentence in each answer.

The final run took 7.507 s for preparation, 218.486 s forecasting, 5.661 s evaluation, 2.538 s XAI and 2.993 s BI including questions. Other suites were active concurrently. Another run completed forecasting in 83.926 s. These are local elapsed observations, including subprocess startup.

| Priority | Open or skipped | Recovery and acceptance |
| --- | --- | --- |
| P0 | Full-horizon Walmart approval blocked by history | Collect sufficient dated outcomes and rerun untouched chronological validation. Keep predictive use restricted until the evidence passes. |
| P0 | PostgreSQL integration skipped in this SQLite environment | Provision an isolated PostgreSQL test database, configure the connection, initialize the schema and run npm run test:postgres. Validate ownership and migrations there. |
| P1 | Broader production assurance remains open | Exercise deployment-specific authentication, recovery email delivery, concurrent users, restart handling and resource ceilings. Review all access paths before public deployment. |
| P1 | Group and external schedules together, hierarchy reconciliation, independent schedule provenance and calibration across all models remain unsupported | Add per-key as-of schedules, reconciliation and independent coverage fixtures before enabling those modes. |
| P1 | Partial studio redesign, accessibility, chart controls and end-to-end coverage | Replace remaining raw evidence views, check all requested chart families and empty states, test every setup form by keyboard and browser, and verify assistive technologies. |
| P2 | Bounded natural-language coverage, advanced explanations and export presentation | Expand verified intent and method fixtures, add multilingual font coverage and test large multi-page exports. Retain explicit unavailable states. |

