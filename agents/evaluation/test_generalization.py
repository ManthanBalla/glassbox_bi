"""Generalization checks across series shapes, units, names, and model adapters."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from model_registry import MODELS
from validation import profile, validation_plan
from pipeline import cross_validate, evaluate, decide, assess_stability
from policy import resolve as resolve_policy


def synthetic(periods, frequency, kind="seasonal", scale=1.0, target="measure"):
    dates = pd.date_range("2020-01-01", periods=periods, freq=frequency)
    axis = np.arange(periods)
    if kind == "seasonal":
        cycle = 24 if frequency.lower().startswith("h") else 12 if frequency.upper().startswith("M") else 7
        values = 100 + .2*axis + 15*np.sin(2*np.pi*axis/cycle)
    elif kind == "volatile":
        values = 100 + 30*np.sin(axis*2.3) + 20*np.cos(axis*1.7)
    elif kind == "negative":
        values = -10 + 5*np.sin(axis/3)
    elif kind == "intermittent":
        values = np.where(axis % 4 == 0, 10 + axis/10, 0)
    elif kind == "break":
        values = 50 + .1*axis + np.where(axis >= periods//2, 80, 0)
    else:
        values = 50 + .2*axis
    return pd.DataFrame({"event_time": dates, target: values*scale})


class GeneralizationTests(unittest.TestCase):
    def test_frequency_and_dataset_characteristics(self):
        for frequency, periods in (("D", 90), ("W", 120), ("MS", 72), ("QS", 40), ("h", 120)):
            with self.subTest(frequency=frequency):
                frame = synthetic(periods, frequency)
                result = profile(frame, "event_time", "measure", frequency)
                self.assertEqual(result["status"], "supported")
                self.assertTrue(result["regular_frequency"])
                self.assertEqual(result["observations"], periods)
                self.assertIn(result["stationarity"]["status"], ("available", "unavailable"))
                self.assertIn("outlier_count", result)
        self.assertTrue(profile(synthetic(80, "D", "intermittent"), "event_time", "measure", "D")["intermittent"])
        self.assertGreater(profile(synthetic(80, "D", "negative"), "event_time", "measure", "D")["negative_fraction"], .5)
        self.assertIsNotNone(profile(synthetic(80, "D", "break"), "event_time", "measure", "D")["structural_change_strength"])
        self.assertGreater(profile(synthetic(80, "D", "volatile"), "event_time", "measure", "D")["volatility"], 0)
        self.assertEqual(profile(synthetic(80, "h"), "event_time", "measure", "H")["status"], "supported")

    def test_unsupported_constant_missing_and_irregular(self):
        frame = synthetic(50, "D")
        frame["measure"] = 2
        self.assertIn("constant", " ".join(profile(frame, "event_time", "measure", "D")["reasons"]))
        frame = synthetic(50, "D")
        frame.loc[3, "measure"] = np.nan
        self.assertEqual(profile(frame, "event_time", "measure", "D")["missing_targets"], 1)
        frame = synthetic(50, "D").drop(index=3).reset_index(drop=True)
        self.assertFalse(profile(frame, "event_time", "measure", "D")["regular_frequency"])
        self.assertEqual(validation_plan(20, 12, 24, 1, {})["status"], "unavailable")

    def test_validation_settings_adapt(self):
        small = validation_plan(60, 12, 16, 1, {})
        large = validation_plan(500, 12, 16, 1, {})
        expensive = validation_plan(60, 12, 36, 1, {}, True)
        self.assertEqual(small["status"], "available")
        self.assertGreaterEqual(large["folds"], small["folds"])
        self.assertEqual(expensive["folds"], 2)
        self.assertLessEqual(expensive["horizon"], 12)
        self.assertEqual(validation_plan(60, 30, 36, 1, {"validation_horizon": 30})["status"], "unavailable")

    def test_all_existing_models_have_retraining_adapters(self):
        self.assertEqual(set(MODELS), {"Seasonal Naive", "ETS (Exponential Smoothing)", "ARIMA / SARIMA",
                                       "Prophet", "LightGBM", "LSTM", "Theta"})

    def test_multiple_model_types_can_be_validated(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/"original.csv"
            synthetic(72, "MS").to_csv(source, index=False)
            for model in ("Seasonal Naive", "ETS (Exponential Smoothing)", "Theta",
                          "ARIMA / SARIMA", "Prophet", "LightGBM"):
                with self.subTest(model=model):
                    result = cross_validate(str(source), "event_time", "measure", model, "MS", {"max_model_fits": 2}, {}, "2025-06-01", 3)
                    self.assertEqual(result["status"], "available", result.get("reason"))
                    self.assertGreaterEqual(len([fold for fold in result["folds"] if fold.get("metrics")]), 2)
                    self.assertGreater(result["mean_baseline_rmse"], 0)

    def test_validation_on_diverse_target_behaviors(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/"source.csv"
            for kind in ("seasonal", "volatile", "negative", "intermittent", "break", "trend"):
                with self.subTest(kind=kind):
                    synthetic(80, "D", kind).to_csv(source, index=False)
                    result = cross_validate(str(source), "event_time", "measure", "Seasonal Naive", "D", {}, {}, "2020-03-10", 5)
                    self.assertEqual(result["status"], "available", result.get("reason"))
            missing = synthetic(80, "D")
            missing.loc[[4, 18, 32, 55], "measure"] = np.nan
            missing.to_csv(source, index=False)
            self.assertEqual(cross_validate(str(source), "event_time", "measure", "Seasonal Naive", "D", {}, {}, "2020-03-10", 5)["status"], "available")
            irregular = synthetic(80, "D").drop(index=12)
            irregular.to_csv(source, index=False)
            self.assertEqual(cross_validate(str(source), "event_time", "measure", "Seasonal Naive", "D", {}, {}, "2020-03-10", 5)["status"], "unavailable")

    def test_validation_across_time_frequencies_and_long_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/"source.csv"
            for frequency, periods, horizon in (("h", 120, 6), ("D", 500, 14), ("W", 120, 4), ("MS", 72, 6), ("QS", 40, 4)):
                with self.subTest(frequency=frequency):
                    synthetic(periods, frequency).to_csv(source, index=False)
                    result = cross_validate(str(source), "event_time", "measure", "Seasonal Naive", frequency, {}, {}, None, horizon)
                    self.assertEqual(result["status"], "available", result.get("reason"))
                    self.assertTrue(all(fold["train_end"] < fold["validation_start"] for fold in result["folds"] if fold.get("metrics")))
            constant = synthetic(80, "D")
            constant["measure"] = 0
            constant.to_csv(source, index=False)
            self.assertEqual(cross_validate(str(source), "event_time", "measure", "Seasonal Naive", "D", {}, {}, "2020-03-10", 5)["status"], "unavailable")

    @unittest.skipUnless(importlib.util.find_spec("torch"), "PyTorch not installed")
    def test_lstm_uses_a_bounded_two_fold_budget(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/"original.csv"
            synthetic(65, "D", "trend").to_csv(source, index=False)
            result = cross_validate(str(source), "event_time", "measure", "LSTM", "D", {}, {}, "2020-03-01", 3)
            self.assertEqual(result["status"], "available", result.get("reason"))
            self.assertEqual(result["plan"]["folds"], 2)

    def test_units_and_column_names_do_not_change_decision(self):
        outputs = []
        for scale, target in ((1e-9, "temperature"), (.001, "rate"), (1, "value"), (1e9, "cash_flow")):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root/"source.csv"
                frame = synthetic(60, "MS", scale=scale, target=target)
                frame.to_csv(source, index=False)
                forecast = root/"forecast"
                forecast.mkdir()
                frame.iloc[-6:].assign(actual=lambda x: x[target], seasonal_naive=frame[target].iloc[-18:-12].to_numpy()).loc[:, ["event_time", "actual", "seasonal_naive"]].rename(columns={"event_time": "date"}).to_csv(forecast/"holdout_predictions.csv", index=False)
                (forecast/"report.json").write_text(json.dumps({"winner_model": "Seasonal Naive", "date_column": "event_time",
                    "target_column": target, "frequency": "MS", "seasonal_period": 12, "train_observations": 54, "horizon": 6,
                    "split_info": {"train_end": "2024-06-01", "holdout_start": "2024-07-01"},
                    "evaluation_preprocessing": "Fitted on training dates only"}))
                result = evaluate({"forecast_dir": str(forecast), "output_dir": str(root/"out"),
                                   "forecast_run_id": "test", "dataset_id": "test",
                                   "evaluation_source_path": str(source), "config": {}})
                outputs.append((result["decision"]["status"], result["reliability"]["score"], result["raw_metrics"]["wape"]))
        self.assertEqual(len({item[0] for item in outputs}), 1)
        self.assertLess(max(item[1] for item in outputs if item[1] is not None)-min(item[1] for item in outputs if item[1] is not None), .2)
        self.assertLess(max(item[2] for item in outputs)-min(item[2] for item in outputs), 1e-6)

    def test_hourly_holdout_timestamps_match_original_observations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            frame = synthetic(100, "h", scale=1e-9)
            source = root/"source.csv"
            frame.to_csv(source, index=False)
            forecast = root/"forecast"
            forecast.mkdir()
            actual = frame["measure"].iloc[-20:].to_numpy()
            holdout = pd.DataFrame({"date": frame["event_time"].iloc[-20:].map(lambda value: value.isoformat()),
                                    "actual": actual, "seasonal_naive": actual})
            holdout.to_csv(forecast/"holdout_predictions.csv", index=False, float_format="%.17g")
            (forecast/"report.json").write_text(json.dumps({"winner_model": "Seasonal Naive",
                "date_column": "event_time", "target_column": "measure", "frequency": "h",
                "train_observations": 80, "horizon": 20,
                "split_info": {"train_end": frame["event_time"].iloc[79].isoformat(),
                               "holdout_start": frame["event_time"].iloc[80].isoformat()},
                "evaluation_preprocessing": "Fitted on training dates only"}))
            result = evaluate({"forecast_dir": str(forecast), "output_dir": str(root/"out"),
                               "forecast_run_id": "hourly", "dataset_id": "hourly",
                               "evaluation_source_path": str(source), "config": {}})
            self.assertNotEqual(result["leakage"]["status"], "Confirmed leakage")
            self.assertEqual(result["cross_validation"]["status"], "available")
            self.assertAlmostEqual(result["raw_metrics"]["wape"], 0)

    def test_distinct_saved_model_winners(self):
        for winner in ("ETS (Exponential Smoothing)", "Theta"):
            with self.subTest(winner=winner), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root/"original.csv"
                frame = synthetic(60, "MS", target="throughput")
                frame.to_csv(source, index=False)
                forecast = root/"forecast"
                forecast.mkdir()
                holdout = pd.DataFrame({"date": frame["event_time"].iloc[-6:].dt.strftime("%Y-%m-%d"),
                                        "actual": frame["throughput"].iloc[-6:].to_numpy(),
                                        "seasonal_naive": frame["throughput"].iloc[-18:-12].to_numpy(),
                                        MODELS[winner].column: frame["throughput"].iloc[-6:].to_numpy()+1})
                holdout.to_csv(forecast/"holdout_predictions.csv", index=False)
                (forecast/"report.json").write_text(json.dumps({"winner_model": winner, "date_column": "event_time",
                    "target_column": "throughput", "frequency": "MS", "train_observations": 54, "horizon": 6,
                    "split_info": {"train_end": "2024-06-01", "holdout_start": "2024-07-01"},
                    "evaluation_preprocessing": "Fitted on training dates only"}))
                result = evaluate({"forecast_dir": str(forecast), "output_dir": str(root/"out"),
                                   "forecast_run_id": "run", "dataset_id": "dataset", "evaluation_source_path": str(source),
                                   "config": {"max_model_fits": 2}})
                self.assertEqual(result["selected_model"], winner)
                self.assertEqual(result["cross_validation"]["status"], "available")
                self.assertNotEqual(result["decision"]["status"], "REJECT")

    def test_all_five_decisions_have_evidence_based_rules(self):
        base = {"rmse": 10}
        cv = {"status": "available", "mean_rmse": 5, "mean_baseline_rmse": 10}
        integrity = {"status": "Passed available checks", "findings": []}
        stability = {"status": "Stable"}
        score = {"score": 90, "category_thresholds": {"high": 85, "good": 70, "moderate": 50}}
        common = (base, cv, {"percentage_bias": 0}, integrity, {})
        accepted = decide(score, {"rmse": 5, "wape": 5}, *common, stability=stability, model_name="ETS (Exponential Smoothing)")
        cautious = decide({**score, "score": 60}, {"rmse": 5, "wape": 5}, *common, stability=stability, model_name="ETS (Exponential Smoothing)")
        retrain = decide(score, {"rmse": 15, "wape": 30}, base, {**cv, "mean_rmse": 15}, {"percentage_bias": 0}, integrity, {}, stability=stability, model_name="ETS (Exponential Smoothing)")
        rejected = decide(score, {"rmse": 5, "wape": 5}, base, cv, {"percentage_bias": 0}, {"status": "Confirmed leakage", "findings": [{"severity": "critical", "message": "overlap"}]}, {}, stability=stability)
        insufficient = decide({**score, "score": None}, {"rmse": 5, "wape": 5}, base, {"status": "unavailable"}, {"percentage_bias": 0}, integrity, {}, stability=stability)
        self.assertEqual([item["status"] for item in (accepted, cautious, retrain, rejected, insufficient)],
                         ["ACCEPT", "ACCEPT WITH CAUTION", "RETRAIN", "REJECT", "INSUFFICIENT EVIDENCE"])
        self.assertTrue(all({"reason", "evidence", "expected_purpose"}.issubset(item) for item in retrain["recommendations"]))

    def test_business_policy_changes_the_quality_gate(self):
        score = {"score": 75, "category_thresholds": {"high": 85, "good": 70, "moderate": 50}}
        metrics = {"rmse": 8, "wape": 8}
        baseline = {"rmse": 10}
        cv = {"status": "available", "mean_rmse": 8, "mean_baseline_rmse": 10}
        integrity = {"status": "Passed available checks", "findings": []}
        arguments = (score, metrics, baseline, cv, {"percentage_bias": 0}, integrity, {})
        balanced = decide(*arguments, stability={"status": "Stable"}, model_name="Theta")
        conservative = decide(*arguments, stability={"status": "Stable"}, config={"policy": {"risk_tolerance": "conservative"}}, model_name="Theta")
        self.assertEqual(balanced["status"], "ACCEPT")
        self.assertEqual(conservative["status"], "ACCEPT WITH CAUTION")

    def test_baseline_variation_is_treated_as_dataset_difficulty(self):
        folds = [{"normalized_rmse": value, "metrics": {"rmse": value}, "baseline_metrics": {"rmse": value+1}}
                 for value in (.2, .8, 1.4)]
        cv = {"status": "available", "mean_normalized_rmse": .8, "std_normalized_rmse": np.std([.2,.8,1.4]),
              "mean_baseline_normalized_rmse": .9, "std_baseline_normalized_rmse": np.std([.2,.8,1.4]),
              "folds": folds, "characteristics": {"volatility": 1.2, "structural_change_strength": 1.6}}
        result = assess_stability(cv, resolve_policy({}))
        self.assertTrue(result["dataset_difficulty"])
        self.assertEqual(result["status"], "Moderately stable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
