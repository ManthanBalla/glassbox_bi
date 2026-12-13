# 4. System architecture

The browser serves static HTML, CSS, and JavaScript. Express on the Node.js side authenticates users, owns database records and file paths, and forwards work to five FastAPI services. The services are separate processes; communication is request driven over HTTP and through saved artifacts. This is a modular, multi-service application with an Express gateway, not an autonomous agent network. [server/server.js](../../server/server.js#L60) mounts all five routes; [server/scripts/startAll.js](../../server/scripts/startAll.js) starts the services.

```mermaid
flowchart LR
 U[Browser] --> E[Express gateway]
 E --> DB[(PostgreSQL or SQLite)]
 E --> P[Preprocessing FastAPI]
 E --> F[Forecasting FastAPI]
 E --> V[Evaluation FastAPI]
 E --> X[XAI FastAPI]
 E --> B[BI FastAPI]
 P --> A[(Processed artifacts)]
 F --> A
 V --> A
 X --> A
 B --> A
```

```mermaid
flowchart LR
 D[Uploaded dataset] --> P[1 Preprocessing]
 P -->|cleaned_data.csv; evaluation_source.csv; recipe| F[2 Forecasting]
 F -->|report; holdout predictions; fitted model| V[3 Evaluation]
 V -->|decision and reliability report| X[4 Explainability]
 X -->|explanation report| B[5 BI and decision support]
 P --> B
 F --> B
 V --> B
```

The arrow order is the **intended integrated journey**. BI can analyze a dataset without a forecast, so this is not a compulsory five-step state machine. XAI can read a forecast and optionally its matching evaluation. The gateway stores job records and checks ownership before resolving paths. Python service calls are synchronous HTTP requests from asynchronous Express handlers; job records and `progress.json` provide a persisted lifecycle, but no message queue was found in the inspected source. See [BI route](../../server/routes/businessIntelligence.js#L99), [XAI route](../../server/routes/xai.js#L97), and [forecast progress](../../agents/forecasting/pipeline.py#L123).

## Failure boundaries

Each Python service can fail independently. Gateway routes catch errors and return an error status; failed model fits are also recorded per candidate rather than stopping all comparisons ([forecast training](../../agents/forecasting/pipeline.py#L495)). A saved job may therefore be failed or partial. Actual timeout and restart behavior requires a more detailed route audit.

## Storage map

SQL tables in [schema.sql](../../server/scripts/schema.sql) include `users`, `password_reset_tokens`, `uploaded_datasets`, three preprocessing tables, four forecasting tables, `evaluation_jobs`, `xai_jobs`, `bi_jobs`, and `bi_events` (14 tables). PostgreSQL schema and SQLite adaptation are handled by [server/db.js](../../server/db.js). File trees `uploads/`, `processed/`, `forecasts/`, `models/`, `evaluations/`, `xai/`, and `bi/` contain datasets and reports. They can include user data: inspect schemas without copying record values into documentation.
