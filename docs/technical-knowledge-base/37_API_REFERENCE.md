# 37. API reference

The generated [route inventory](api_inventory.csv) records 98 Express and FastAPI route declarations with source lines. Express paths in that CSV are relative to the prefix mounted in [server.js](../../server/server.js#L60). For example, `POST /run` in `server/routes/forecasting.js` is called by the browser as `POST /api/agents/forecasting/run`; the gateway then calls the forecast FastAPI service. The inventory includes static page routes, not just JSON endpoints.

| Layer | Prefix | Main actions | Evidence |
|---|---|---|---|
| Express | `/api/auth` | register, login, reset, current user, logout, Google OAuth | [auth.js](../../server/routes/auth.js#L34) |
| Express | `/api/datasets` | upload, list, delete | [datasets.js](../../server/routes/datasets.js#L67) |
| Express | `/api/agents/preprocessing` | profile, run, job/report/preview/download | [preprocessing.js](../../server/routes/preprocessing.js#L84) |
| Express | `/api/agents/forecasting` | datasets, precheck, run, job/report/forecast/download | [forecasting.js](../../server/routes/forecasting.js#L104) |
| Express | `/api/agents/evaluation` | forecast list, precheck, run, job/report/download/delete | [evaluation.js](../../server/routes/evaluation.js#L72) |
| Express | `/api/agents/xai` | forecast list, precheck, run, report, experiment | [xai.js](../../server/routes/xai.js#L52) |
| Express | `/api/agents/bi` | datasets, options, run, jobs, operations, events | [businessIntelligence.js](../../server/routes/businessIntelligence.js#L62) |
| FastAPI | service-specific | internal analytic calls | [service route inventory](api_inventory.csv) |

Request and response schemas, exact error statuses, auth checks, ownership checks, and service timeouts have **not** yet been verified for all 98 routes. Do not use the CSV as a complete contract. The source routes are the authority until that review is complete.
