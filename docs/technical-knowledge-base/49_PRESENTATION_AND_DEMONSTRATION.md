# 49. Presentation and demonstration: starter guide

## Thirty-second introduction

“GlassBox-BI helps a user move from a raw business dataset to an examined forecast and a business analysis. Five services prepare data, compare forecast models, check reliability, explain saved results, and compute descriptive insights or assumption-based decisions. The reports show evidence and limits instead of only a final number.”

## One-minute technical explanation

“The browser calls an Express gateway. The gateway authenticates the user, stores jobs in PostgreSQL or SQLite, and forwards requests to FastAPI services. Preprocessing saves cleaned and observed-source data. Forecasting ranks seven eligible model families on the same chronological holdout, refits the winner, and saves future points. Evaluation runs extra chronological folds and quality gates. XAI reads and checks matching artifacts, and BI can analyze the table independently or attach a forecast only when the evaluation permits downstream use.” See [architecture](04_SYSTEM_ARCHITECTURE.md).

## Demonstration sequence

1. Register or log in, then show the dataset list. Explain that the gateway scopes jobs to a user.
2. Upload a **non-sensitive** sample, such as [monthly_sales_trend_seasonal.csv](../../samples/monthly_sales_trend_seasonal.csv). Inspect date and numeric target selection before running preprocessing.
3. Show the preprocessing audit, quality score, readiness checklist, cleaned data, and observed evaluation source. Say which values were changed and why.
4. Run forecasting with a manageable horizon. Show model eligibility, skipped/failed candidates, holdout leaderboard, winner, and saved future intervals. Explain that the winner is refit on full history.
5. Run evaluation. Show holdout metrics, baseline, rolling folds, residual and interval evidence, reliability completeness, and final decision. If evidence is insufficient, explain the blocker rather than presenting a reliable prediction.
6. Run XAI for the saved forecast. Show model selection, native evidence, any method that actually succeeded, and the `not_scored` explanation-quality status.
7. Run BI on the same dataset. Show column dictionary, a supported question, a descriptive insight, then an explicit scenario or decision input. State the assumption before showing the calculated result.

This sequence is a **demo plan**, not an executed result. The active Python environment lacks Pandas; the full run must be verified after dependencies are installed. Avoid memorizing an expected winner or reliability score because these depend on data, versions, and configuration.
