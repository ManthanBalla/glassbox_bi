import json
import tempfile
import sys
import unittest
import numpy as np
from pathlib import Path

import pandas as pd

from pipeline import ROOT, explain, seasonal_experiment, lightgbm_evidence, lstm_evidence


class XaiPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.forecast = root / "forecast"
        self.model = root / "model"
        self.processed = root / "processed"
        self.evaluation = root / "evaluation"
        self.output = root / "output"
        for folder in (self.forecast, self.model, self.processed, self.evaluation):
            folder.mkdir()
        self.write(self.forecast / "report.json", {"job_id": "forecast-id", "winner_model": "Seasonal Naive",
            "target_column": "measure", "date_column": "period", "frequency": "D", "seasonal_period": 2,
            "ranking_metric": "rmse", "model_leaderboard": [{"model_name": "Seasonal Naive", "status": "ok", "rmse": 0.0, "rank": 1}]})
        self.write(self.model / "metadata.json", {"model_name": "Seasonal Naive", "seasonal_period": 2,
            "hyperparameters": {"seasonal_period": 2}})
        self.write(self.processed / "report.json", {"job_id": "processing-id", "target_column": "measure",
            "date_column": "period", "quality_score_before": 70, "quality_score_after": 90})
        self.write(self.processed / "data_contract.json", {"version": 1})
        pd.DataFrame({"period": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
                      "measure": [3, 4, 5, 6]}).to_csv(self.processed / "cleaned_data.csv", index=False)
        pd.DataFrame({"date": ["2024-01-05", "2024-01-06"], "forecast": [5, 6]}).to_csv(self.forecast / "forecast.csv", index=False)
        self.request = {"forecast_dir": str(self.forecast), "processed_dir": str(self.processed),
            "model_dir": str(self.model), "output_dir": str(self.output), "dataset_id": "dataset-id",
            "processing_job_id": "processing-id", "forecast_run_id": "forecast-id", "mode": "standard"}

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_seasonal_references_reproduce_export(self):
        result = explain(self.request)
        self.assertTrue(result["model_native"]["reproduction"]["passed"])
        self.assertEqual([row["reference_value"] for row in result["model_native"]["references"]], [5, 6])
        self.assertEqual(result["quality"]["score"], None)
        self.assertTrue((self.output / "xai_report.json").is_file())

    def test_unrelated_evaluation_rejected(self):
        self.write(self.evaluation / "evaluation_report.json", {"forecast_run_id": "other-forecast",
            "dataset_id": "dataset-id", "selected_model": "Seasonal Naive"})
        request = {**self.request, "evaluation_dir": str(self.evaluation), "evaluation_run_id": "evaluation-id"}
        with self.assertRaisesRegex(ValueError, "does not belong"):
            explain(request)
        self.assertFalse(self.output.exists())

    def test_model_mismatch_rejected(self):
        self.write(self.model / "metadata.json", {"model_name": "LSTM"})
        with self.assertRaisesRegex(ValueError, "do not match"):
            explain(self.request)

    def test_seasonal_counterfactual_uses_exact_replay(self):
        explain(self.request)
        result = seasonal_experiment({"report_path": str(self.output / "xai_report.json"),
            "horizon_step": 2, "desired_forecast": 9})
        self.assertEqual(result["original_forecast"], 6)
        self.assertEqual(result["observation_delta"], 3)
        self.assertEqual(result["scenario_forecast"], 9)
        self.assertEqual(result["reference"]["reference_date"], "2024-01-04")

    def test_lightgbm_native_contributions_replay_recursive_forecast(self):
        sys.path.insert(0, str(ROOT / "agents" / "forecasting"))
        import joblib
        from models import LightGBMWrapper
        dates = pd.Series(pd.date_range("2024-01-01", periods=80, freq="D"))
        values = pd.Series([20 + .2 * index + (index % 7) * 2 for index in range(80)], dtype=float)
        wrapper = LightGBMWrapper()
        wrapper.fit(values, dates, "D", 7)
        future = pd.date_range(dates.iloc[-1], periods=5, freq="D")[1:]
        points = [{"date": str(date), "forecast": float(value)} for date, value in zip(future, wrapper.predict(4))]
        history = pd.DataFrame({"date": dates.astype(str), "value": values})
        with tempfile.TemporaryDirectory(dir=ROOT / "models") as directory:
            joblib.dump(wrapper.model_artifact, Path(directory) / "model.joblib")
            result = lightgbm_evidence(Path(directory), {"features": wrapper.feature_names,
                "seasonal_period": 7}, history, points)
        self.assertTrue(result["reproduction"]["passed"])
        self.assertEqual(len(result["tree_contributions"]), 4)
        self.assertEqual(result["lime"]["status"], "approximate")
        self.assertGreater(result["lime"]["heldout_count"], 0)
        self.assertTrue(result["lime"]["weights"])
        self.assertEqual(len(result["lime_package"]["runs"]),2)
        self.assertTrue(np.allclose(np.mean(result["PDP_ICE"]["individual"],axis=0),result["PDP_ICE"]["mean"]))
        self.assertLess(result["reproduction"]["max_additivity_error"], 1e-8)

    def test_lstm_integrated_gradients_use_reproduced_recursive_forecast(self):
        sys.path.insert(0, str(ROOT / "agents" / "forecasting"))
        import joblib
        from models import LSTMWrapper
        dates = pd.Series(pd.date_range("2024-01-01", periods=32, freq="D"))
        values = pd.Series([10 + .2 * index + (index % 4) for index in range(32)], dtype=float)
        wrapper = LSTMWrapper(lookback=6, hidden_size=4, epochs=3, batch_size=8)
        wrapper.fit(values, dates, "D", 4)
        future = pd.date_range(dates.iloc[-1], periods=4, freq="D")[1:]
        points = [{"date": str(date), "forecast": float(value)} for date, value in zip(future, wrapper.predict(3))]
        history = pd.DataFrame({"date": dates.astype(str), "value": values})
        with tempfile.TemporaryDirectory(dir=ROOT / "models") as directory:
            joblib.dump(wrapper.model_artifact, Path(directory) / "model.joblib")
            result = lstm_evidence(Path(directory), history, points, "standard")
        self.assertTrue(result["reproduction"]["passed"])
        self.assertEqual([row["horizon_step"] for row in result["integrated_gradients"]], [1, 3])
        self.assertTrue(all(len(row["contributions"]) == 6 for row in result["integrated_gradients"]))
        self.assertTrue(all(abs(row["convergence_delta"]) < 1 for row in result["integrated_gradients"]))


if __name__ == "__main__":
    unittest.main()
