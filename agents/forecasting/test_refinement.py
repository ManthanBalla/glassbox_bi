"""Contract checks for the compact forecasting workflow and its exports."""

import csv
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from pipeline import ForecastingPipeline
from metrics import evaluate_forecast


class ForecastRefinementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = os.path.join(self.temp.name, "cleaned.csv")
        dates = pd.date_range("2022-01-01", periods=70, freq="D")
        pd.DataFrame({"date": dates, "quantity": 100 + np.arange(70) * .3 + np.sin(np.arange(70) * 2 * np.pi / 7) * 8}).to_csv(self.source, index=False)

    def pipeline(self, name="run", **kwargs):
        return ForecastingPipeline(
            file_path=self.source, date_column="date", target_column="quantity",
            frequency="D", user_id="test", job_id=name,
            output_dir=os.path.join(self.temp.name, name, "output"),
            models_dir=os.path.join(self.temp.name, name, "models"), **kwargs
        )

    def test_selection_keeps_baseline_and_skips_unselected_candidates(self):
        pipeline = self.pipeline(selected_models=["ETS (Exponential Smoothing)"])
        pipeline.step1_load()
        pipeline.step2_validate()
        decisions = pipeline.step3_check_eligibility()
        self.assertTrue(decisions["Seasonal Naive"]["eligible"])
        self.assertTrue(decisions["ETS (Exponential Smoothing)"]["eligible"])
        self.assertFalse(decisions["LightGBM"]["eligible"])
        self.assertIn("not selected", decisions["LightGBM"]["reason"])

    def test_95_only_changes_export_and_handoff(self):
        pipeline = self.pipeline(selected_models=[], confidence_levels=[0.95], horizon=8, ranking_metric="mae")
        report = pipeline.run()
        with open(os.path.join(pipeline.output_dir, "forecast.csv"), newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0]), ["date", "forecast", "lower_95", "upper_95"])
        self.assertEqual(len(rows), 8)
        self.assertEqual(report["winner_model"], "Seasonal Naive")
        self.assertEqual(report["confidence_levels"], [0.95])
        self.assertEqual(report["ranking_metric"], "mae")
        self.assertEqual(report["handoff"]["prediction_intervals"], [0.95])
        with open(os.path.join(pipeline.output_dir, "forecast_metadata.json"), encoding="utf-8") as handle:
            metadata = json.load(handle)
        self.assertEqual(metadata["prediction_levels"], [0.95])
        self.assertEqual(metadata["selected_models"], ["Seasonal Naive"])

    def test_horizon_is_independent_of_holdout(self):
        pipeline = self.pipeline(selected_models=[], horizon=100)
        report = pipeline.run()
        self.assertEqual(report["requested_horizon"], 100)
        self.assertEqual(report["horizon"], 100)
        self.assertEqual(report["holdout_observations"], 14)
        self.assertEqual(report["holdout_strategy"], "percentage")

    def test_one_model_failure_does_not_stop_baseline_forecast(self):
        pipeline = self.pipeline(selected_models=["ETS (Exponential Smoothing)"])
        with patch("pipeline.ETSWrapper.fit", side_effect=RuntimeError("deliberate fit failure")):
            report = pipeline.run()
        results = {row["model_name"]: row for row in report["model_leaderboard"]}
        self.assertEqual(results["ETS (Exponential Smoothing)"]["status"], "failed")
        self.assertEqual(report["winner_model"], "Seasonal Naive")
        self.assertTrue(os.path.exists(os.path.join(pipeline.output_dir, "forecast.csv")))

    def test_precheck_warns_on_missing_periods(self):
        frame = pd.read_csv(self.source).drop(index=[10, 11])
        frame.to_csv(self.source, index=False)
        pipeline = self.pipeline()
        pipeline.step1_load()
        validation = pipeline.step2_validate()
        self.assertEqual(validation["status"], "warn")
        self.assertEqual(validation["checks"]["missing_periods"], 2)

    def test_frequency_cycles_and_ranking_metrics(self):
        for frequency in ("D", "W", "M"):
            pipeline = self.pipeline(name=frequency, selected_models=[], ranking_metric="smape")
            pipeline.frequency = "MS" if frequency == "M" else frequency
            pipeline.step1_load()
            pipeline.step2_validate()
            self.assertEqual(pipeline.seasonal_period, 1)
            pipeline.step5_split()
            evidence = pipeline.detect_training_seasonality()
            self.assertIn("decision", evidence)
            self.assertEqual(evidence["training_observations"], len(pipeline.train_df))

        pipeline = self.pipeline(name="ranking", selected_models=["ETS (Exponential Smoothing)"], ranking_metric="mae")
        pipeline.model_results = [
            {"model_name": "Seasonal Naive", "status": "ok", "mae": 12.0, "rmse": 9.0, "smape": 10.0, "mase": 1.2, "beats_baseline": False},
            {"model_name": "ETS (Exponential Smoothing)", "status": "ok", "mae": 8.0, "rmse": 11.0, "smape": 12.0, "mase": 0.8, "beats_baseline": True},
        ]
        winner = pipeline.step8_select_winner()
        self.assertEqual(winner["model_name"], "ETS (Exponential Smoothing)")

    def test_invalid_dates_are_rejected(self):
        frame = pd.read_csv(self.source)
        frame.loc[3, "date"] = "not-a-date"
        frame.to_csv(self.source, index=False)
        with self.assertRaisesRegex(ValueError, "invalid dates"):
            self.pipeline().step1_load()

    def test_143_weekly_rows_use_29_holdout_dates_for_short_horizon(self):
        dates = pd.date_range("2021-01-01", periods=143, freq="W-FRI")
        pd.DataFrame({"date": dates, "quantity": 100 + np.arange(143)}).to_csv(self.source, index=False)
        pipeline = self.pipeline(selected_models=[], horizon=3, holdout_percent=.20)
        pipeline.step1_load()
        pipeline.step2_validate()
        train, holdout = pipeline.step5_split()
        self.assertEqual((len(train), len(holdout)), (114, 29))
        self.assertEqual(pipeline.requested_horizon, 3)
        self.assertEqual(holdout["date"].iloc[0], dates[114])

    def test_fixed_count_and_horizon_holdout_strategies(self):
        for strategy, count, expected in (("count", 11, 11), ("horizon", None, 8)):
            pipeline = self.pipeline(name=strategy, selected_models=[], horizon=8,
                                     holdout_strategy=strategy, holdout_count=count)
            pipeline.step1_load()
            pipeline.step2_validate()
            pipeline.step5_split()
            self.assertEqual(len(pipeline.holdout_df), expected)

    def test_baseline_comparison_uses_same_metric_error(self):
        pipeline = self.pipeline(selected_models=["ETS (Exponential Smoothing)"], ranking_metric="mae")
        pipeline.step1_load()
        pipeline.step2_validate()
        pipeline.step5_split()
        pipeline.detect_training_seasonality()
        pipeline.step3_check_eligibility()
        pipeline.step6_train_and_evaluate()
        rows = {row["model_name"]: row for row in pipeline.model_results}
        baseline = rows["Seasonal Naive"]
        self.assertFalse(baseline["beats_baseline"])
        self.assertEqual(baseline["baseline_metric_value"], baseline["mae"])
        for row in rows.values():
            if row["status"] == "ok" and row["model_name"] != "Seasonal Naive":
                self.assertEqual(row["beats_baseline"], row["mae"] < baseline["mae"] - max(1e-9, baseline["mae"] * 1e-9))

    def test_metric_edge_cases_have_explicit_denominators(self):
        result = evaluate_forecast(np.array([0., 10.]), np.array([2., 8.]),
                                   np.array([5., 5., 5.]), seasonal_period=1)
        self.assertEqual(result["mae"], 2.0)
        self.assertEqual(result["mse"], 4.0)
        self.assertEqual(result["rmse"], 2.0)
        self.assertEqual(result["mape"], 20.0)
        self.assertEqual(result["mape_excluded_zero_actuals"], 1)
        self.assertEqual(result["wape"], 40.0)
        self.assertEqual(result["mase"], None)
        self.assertEqual(result["bias"], 0.0)
        self.assertEqual(result["r2"], .84)
        self.assertIsNone(evaluate_forecast(np.array([0., 0.]), np.array([1., 1.]),
                                            np.array([1., 2., 3.]))["wape"])


if __name__ == "__main__":
    unittest.main()
