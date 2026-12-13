# 38. Database and storage

The authoritative PostgreSQL DDL is [schema.sql](../../server/scripts/schema.sql#L3). SQLite table creation is embedded in [db.js](../../server/db.js#L17); data types and SQL syntax differ, so parity requires testing. `users.id` owns uploaded datasets and each agent's jobs. Foreign keys connect processing jobs to uploads, forecasts to processed datasets, evaluations to forecasts, XAI to forecast and optional evaluation, and BI to dataset plus optional prior runs. Most ownership relationships use `ON DELETE CASCADE` or `SET NULL` as declared in the schema.

| Tables | Purpose |
|---|---|
| `users`, `password_reset_tokens`, `uploaded_datasets` | Account, recovery token, uploaded file metadata |
| `processing_jobs`, `processed_datasets`, `cleaning_actions` | Preprocessing run, cleaned dataset, audit trail |
| `forecast_jobs`, `forecast_model_results`, `forecast_points`, `forecast_actions` | Forecast run, leaderboard, future points, audit trail |
| `evaluation_jobs` | Reliability decision and artifact directory |
| `xai_jobs` | Explanation run and artifact directory |
| `bi_jobs`, `bi_events` | BI run and its question/operation events |

There are **14 tables** in the current PostgreSQL schema. The primary keys are integer IDs for users, uploads and detail rows, and UUIDs for most jobs. Foreign keys and exact deletion behavior are in [schema.sql](../../server/scripts/schema.sql#L3). Detailed reports are JSON/CSV files under per-user or per-job directories, while SQL holds identifiers, status, selected scores, and paths. A database backup alone is therefore insufficient to restore all reports and model files; artifact directories also matter. The saved `model.joblib` must be treated as a trusted internal artifact because Joblib deserialization is not a safe parser for arbitrary uploads; the XAI code limits loading to the trusted models directory ([xai/pipeline.py](../../agents/xai/pipeline.py#L76)).
