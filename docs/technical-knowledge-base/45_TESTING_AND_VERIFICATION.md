# 45. Testing and verification

The [test inventory](test_verification_results.csv) lists 17 source test files found under `agents/` and `server/`. This is a file count, not a test-case count. Python files cover preprocessing, forecasting, LSTM, evaluation, XAI, and BI. Node files cover gateway, SQLite adapter/workflow, and broader end-to-end paths. Exact assertions and their scientific meaning need a file-by-file review.

| Command | Observed result | What it proves |
|---|---|---|
| `python docs/technical-knowledge-base/build_inventories.py` | Completed; 87 source files, 42 classes, 429 extracted functions, 64 default arguments, 98 route declarations | The extraction script ran; regex coverage for JavaScript is incomplete. |
| `node --test server/scripts/test-sqlite-adapter.js` | 4 passed, 0 failed | Numbered bind parameters and boolean binding in SQLite adapter behaved as asserted. It does not prove all SQL routes. |
| `node --test server/scripts/test-bi-gateway.js` | 6 passed, 0 failed | BI gateway authentication, ID validation, ownership, and settings checks asserted by this file. |
| `node --test server/scripts/test-evaluation-gateway.js` | 5 passed, 0 failed | Evaluation gateway authentication, ID validation, ownership, and settings checks asserted by this file. |
| `node --test server/scripts/test-xai-gateway.js` | 6 passed, 0 failed | XAI gateway authentication, ID validation, ownership, settings, and mismatched-evaluation checks asserted by this file. |
| `python -m unittest discover -s agents/business_intelligence -p 'test_*.py'` | Import error: `pandas` absent from active Python 3.14; 0 test bodies ran | BI behavior remains unverified here. |

In total, 21 Node test cases passed with zero failures. No full five-agent end-to-end run was executed. Saved reports exist, but a historical report is not a substitute for rerunning the current code with pinned dependencies. Before a viva demo, use an isolated environment with the declared Python packages, run the agent tests, then execute a sample through the gateway and inspect each report. Do not label blocked tests as passed.
