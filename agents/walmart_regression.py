"""Rebuild all artifact handoffs from the local weekly retail fixture."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
UPLOAD = Path(
    os.environ.get(
        "WALMART_CSV", ROOT / "uploads/user_1/1797260995190-864906_train.csv"
    )
)
QUESTIONS = """1. What are the total historical sales?
2. How many stores and departments are present?
3. Which store generated the highest total sales?
4. Which department generated the highest total sales?
5. Show the top ten stores by total sales.
6. Show the lowest-performing stores by a clearly defined metric.
7. Compare holiday and nonholiday sales using meaningful denominators.
8. Which historical week generated the highest total sales?
9. Which historical week generated the lowest total sales?
10. Show monthly and yearly sales trends.
11. Compare comparable periods across years.
12. Show sales distribution using a histogram.
13. Show sales distributions across selected stores using box plots.
14. Show store and department contribution.
15. Analyze unusual weekly sales observations.
16. Identify which stores or departments contributed to a selected weekly change.
17. Show a Pareto analysis of store sales.
18. How many negative sales observations exist?
19. Why was Prophet selected?
20. Can the 12-week forecast be trusted?
21. What business recommendations are supported by the available evidence?
22. What would historical sales be under an explicitly hypothetical 10% increase?
23. What is the profit margin?""".splitlines()


def read(file):
    return json.loads(file.read_text(encoding="utf8"))


def run(agent, root):
    sys.path.insert(0, str(ROOT / "agents" / agent))
    processed = root / "processed"
    forecast = root / "forecast"
    evaluation = root / "evaluation"
    xai = root / "explanation"
    models = root / "models"
    common = dict(
        dataset_id="processed", forecast_run_id="forecast", forecast_dir=str(forecast)
    )
    if agent == "preprocessing":
        from pipeline import PreprocessingPipeline

        PreprocessingPipeline(
            str(UPLOAD),
            "test",
            "processed",
            dict(
                date_column="date",
                target_column="weekly_sales",
                duplicate_aggregation="sum",
                frequency="weekly",
                outlier_action="flag",
            ),
        ).run_pipeline(str(processed))
    elif agent == "forecasting":
        from pipeline import ForecastingPipeline

        report = ForecastingPipeline(
            str(processed / "cleaned_data.csv"),
            "date",
            "weekly_sales",
            "W-FRI",
            "test",
            "forecast",
            horizon=12,
            holdout_percent=0.2,
            output_dir=str(forecast),
            models_dir=str(models),
            evaluation_file_path=str(processed / "evaluation_source.csv"),
            preprocessing_contract=read(processed / "data_contract.json"),
            preprocessing_recipe=read(processed / "report.json")[
                "transformation_recipe"
            ],
        ).run()
        assert (
            report["train_observations"],
            report["holdout_observations"],
            report["horizon"],
        ) == (114, 29, 12)
        print(report["winner_model"], report["winner_evidence"])
    elif agent == "evaluation":
        from pipeline import evaluate

        r = evaluate(
            dict(
                **common,
                output_dir=str(evaluation),
                config={},
                evaluation_source_path=str(processed / "evaluation_source.csv"),
                preprocessing_recipe=read(processed / "report.json")[
                    "transformation_recipe"
                ],
                winner_model=read(forecast / "report.json")["winner_model"]
            )
        )
        print(r["decision"]["status"], r["effective_validation_settings"])
        if not r["decision"]["downstream_suitable"]:
            assert (
                "The forecast meets the configured quality requirements"
                not in r["decision"]["reasons"]
            )
        if r["effective_validation_settings"].get("horizon", 0) < 12:
            assert not r["decision"]["downstream_suitable"]
    elif agent == "xai":
        from pipeline import explain

        r = explain(
            dict(
                **common,
                output_dir=str(xai),
                evaluation_dir=str(evaluation),
                evaluation_run_id="evaluation",
                model_dir=str(models),
                processed_dir=str(processed),
                processing_job_id="processed",
                mode="standard"
            )
        )
        print(
            r["model_native"]["reproduction"],
            r["holdout_attribution"].get("reproduction"),
        )
        assert r["model_native"]["reproduction"]["passed"]
        assert r["holdout_attribution"]["reproduction"]["passed"]
    else:
        import pandas as pd
        from analysis import load, overview
        from questions import answer

        f = load(processed / "business_data.csv")
        assert f.shape == (421570, 5) and (
            f.store.nunique(),
            f.dept.nunique(),
            f.date.nunique(),
        ) == (45, 81, 143)
        assert round(f.weekly_sales.sum(), 2) == 6737218987.11
        assert (pd.to_datetime(f.date).dt.day_of_week == 4).all()
        raw = pd.read_csv(UPLOAD)
        weekly = raw.groupby("Date").Weekly_Sales.sum()
        saved = pd.read_csv(processed / "evaluation_source.csv")
        assert weekly.index.tolist() == saved.date.tolist()
        delta = weekly.to_numpy() - saved.weekly_sales
        print("weekly differences", int(delta.ne(0).sum()), delta.abs().max())
        assert delta.abs().max() < 0.00001
        a = read(forecast / "report.json")
        a["future_points"] = pd.read_csv(forecast / "forecast.csv").to_dict("records")
        assert all(
            pd.Timestamp(point["date"]).weekday() == 4 for point in a["future_points"]
        )
        e = read(evaluation / "evaluation_report.json")
        x = read(xai / "xai_report.json")
        report = overview(
            f,
            processed / "business_data.csv",
            "processed",
            dict(dataset_id="processed"),
            a,
            e,
            x,
        )
        if not e["decision"]["downstream_suitable"]:
            assert not report["predictive"]["points"]
        for i, q in enumerate(QUESTIONS, 1):
            r = answer(f, q.split(". ", 1)[1], {}, a, e, x)
            print(i, r["status"], r["answer"])
            if i != 19 or a["winner_model"] == "Prophet":
                assert (r["status"] == "answered") == (i not in (16, 23))
        print(
            answer(
                f,
                "Which store contributed to sales change between 2012-10-19 and 2012-10-26?",
            )["answer"]
        )


if __name__ == "__main__":
    if len(sys.argv) == 3:
        run(sys.argv[1], Path(sys.argv[2]))
    else:
        if not UPLOAD.is_file():
            raise SystemExit("Walmart upload missing")
        (ROOT / "models").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "models") as folder:
            for name in [
                "preprocessing",
                "forecasting",
                "evaluation",
                "xai",
                "business_intelligence",
            ]:
                start = time.perf_counter()
                subprocess.run(
                    [sys.executable, "-X", "utf8", __file__, name, folder], check=True
                )
                print(name, round(time.perf_counter() - start, 3), "s", flush=True)
