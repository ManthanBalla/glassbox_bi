# 3. Repository guide

```text
agents/
  preprocessing/          loading, cleaning, quality and readiness
  forecasting/            seven models, selection, metrics and exports
  evaluation/             validation, diagnostics, policy and decision
  xai/                    evidence-based explanation and method selection
  business_intelligence/  profiling, questions and decision calculations
server/
  routes/                 Express gateway endpoints
  middleware/             authentication, CSRF, rate limits
  scripts/                startup, schema, migrations and gateway tests
  db.js                   PostgreSQL/SQLite adapter
  server.js               Express composition and static pages
public/
  agents/                 five studio HTML pages
  js/                     browser workflows and API calls
  css/                    layout and styles
samples/                  sample datasets
uploads/, processed/, forecasts/, models/, evaluations/, xai/, bi/
                          user data and saved artifacts
```

**Start here:** [server.js](../../server/server.js#L60) mounts gateway routes. Each route performs authentication and record lookup, then forwards to the relevant `service.py`. The service calls its `pipeline.py` or focused modules and writes outputs. The browser scripts under `public/js/` render results and job status. For example, [forecasting route](../../server/routes/forecasting.js#L181) calls [forecast service](../../agents/forecasting/service.py#L145), which creates [ForecastingPipeline](../../agents/forecasting/pipeline.py#L35). The five agent chapters trace each core path.

The [function inventory](function_inventory.csv) lists Python functions and methods (including nested test functions) and regex-detected named JavaScript functions with source line numbers. The [class inventory](class_inventory.csv) lists Python classes. The inventory is not yet a complete file-by-file explanation: 87 files have been enumerated, while full responsibility, caller/callee and parameter review remains open in [progress](PROGRESS.md). Generated artifacts and third-party dependencies are intentionally excluded from symbol counts.
