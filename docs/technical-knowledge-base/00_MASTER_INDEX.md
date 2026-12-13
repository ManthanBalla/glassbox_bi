# GlassBox-BI technical knowledge base

This handbook is a source-checked **work in progress**. Read [progress and gaps](PROGRESS.md) before using it for a viva. Counts in the CSV inventories are extracted symbols and routes, not claims that every item has been explained or tested.

Current audit: 87 source files enumerated; 37 partly documented and 50 still inventory-only. Twenty-one numbered chapters and the progress checklist are present. The requested 51 numbered chapters are not yet complete.

## Learning order

1. [Project and terms](01_PROJECT_INTRODUCTION.md)
2. [Architecture and data flow](04_SYSTEM_ARCHITECTURE.md)
3. [Preprocessing](06_AGENT_1_PREPROCESSING.md)
4. [Time-series basics](07_TIME_SERIES_FUNDAMENTALS.md), [forecasting](08_AGENT_2_FORECASTING.md), and [seven models](09_FORECASTING_MODELS.md)
5. [Evaluation](11_AGENT_3_EVALUATION.md)
6. [Explainability](17_AGENT_4_XAI.md)
7. [Business intelligence](22_AGENT_5_BUSINESS_INTELLIGENCE.md)
8. [Security](05_AUTHENTICATION_AND_SECURITY.md)
9. [Implementation status](50_IMPLEMENTATION_STATUS.md)

Additional guides: [Technology stack](02_TECHNOLOGY_STACK.md), [repository map](03_REPOSITORY_GUIDE.md), [API routes](37_API_REFERENCE.md), [database](38_DATABASE_AND_STORAGE.md), [formula subset](40_MATHEMATICAL_FORMULA_ENCYCLOPEDIA.md), [glossary](41_TECHNICAL_GLOSSARY.md), [testing](45_TESTING_AND_VERIFICATION.md), [viva questions](48_VIVA_QUESTION_BANK.md), and [demonstration](49_PRESENTATION_AND_DEMONSTRATION.md).

## Source inventories

- [Functions](function_inventory.csv), [classes](class_inventory.csv), [default parameters](parameter_inventory.csv)
- [Express and FastAPI routes](api_inventory.csv), [source coverage](documentation_coverage_matrix.csv), [test execution](test_verification_results.csv)
- [Formula subset](formula_inventory.csv), [feature verification](feature_verification_matrix.csv), [model/XAI compatibility](model_xai_compatibility.csv)

`build_inventories.py` regenerates these CSVs from repository source. It finds Python symbols through the abstract syntax tree. JavaScript functions and routes use regular expressions, so anonymous callbacks and some methods may be absent. The inventory should be reviewed before calling it complete.

## Status vocabulary

**Implemented and verified** means the code path was inspected and a relevant test was executed successfully. **Implemented but not verified** means the path exists but was not executed here. **Partially implemented** means the implemented scope is narrower than the requested feature. **Unsupported** means the source explicitly rejects or omits it. Saved reports prove that artifacts exist, but are not proof that the current environment can reproduce them.
