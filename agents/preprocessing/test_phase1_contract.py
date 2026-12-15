"""Independent regression checks for business grain and forecast lineage."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from intelligence import detect_roles
from pipeline import PreprocessingPipeline
from service import ProfileRequest, profile_dataset


class PhaseOneContractTests(unittest.TestCase):
    def run_frame(self, frame, config):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.csv"
            output = Path(directory) / "out"
            frame.to_csv(source, index=False)
            result = PreprocessingPipeline(str(source), "u", "run", config).run_pipeline(str(output))
            business = pd.read_csv(output / "business_data.csv")
            forecast = pd.read_csv(output / "cleaned_data.csv") if (output / "cleaned_data.csv").exists() else None
            evaluation = pd.read_csv(output / "evaluation_source.csv") if (output / "evaluation_source.csv").exists() else None
            contract = json.loads((output / "data_contract.json").read_text())
            return result, business, forecast, evaluation, contract

    def test_weekly_business_grain_and_friday_anchor(self):
        dates = pd.date_range("2024-01-05", periods=10, freq="W-FRI")
        rows = [(date, store, department, float(100 + week * 10 + store))
                for week, date in enumerate(dates) for store, department in ((1, 4), (2, 8))]
        frame = pd.DataFrame(rows, columns=["Date", "Store", "Dept", "Sales"])
        result, business, forecast, evaluation, contract = self.run_frame(frame, {
            "date_column": "date", "target_column": "sales", "frequency": "auto", "duplicate_aggregation": "sum"})
        self.assertEqual(len(business), 20)
        self.assertEqual(len(forecast), 10)
        self.assertEqual(result["frequency"], "W-FRI")
        self.assertEqual(list(forecast.columns)[:2], ["date", "sales"])
        self.assertNotIn("store", forecast.columns)
        self.assertEqual(forecast["sales"].sum(), frame["Sales"].sum())
        self.assertEqual(evaluation["sales"].sum(), frame["Sales"].sum())
        self.assertTrue(all(pd.to_datetime(forecast["date"]).dt.day_of_week == 4))
        self.assertEqual(contract["version"], 2)
        self.assertEqual(contract["cleaned_business_data"], "business_data.csv")
        roles = {item["column"]: item["role"] for item in contract["semantic_roles"]}
        self.assertEqual(roles["store"], "categorical_dimension")
        self.assertEqual(roles["dept"], "categorical_dimension")

    def test_missing_targets_remain_unobserved(self):
        dates = pd.date_range("2024-01-01", periods=30, freq="D")
        frame = pd.DataFrame({"date": dates, "quantity": np.arange(30, dtype=float)})
        frame.loc[5, "quantity"] = np.nan
        result, business, forecast, evaluation, _ = self.run_frame(frame, {
            "date_column": "date", "target_column": "quantity", "frequency": "auto"})
        self.assertTrue(pd.isna(business.loc[5, "quantity"]))
        self.assertTrue(pd.isna(forecast.loc[5, "quantity"]))
        self.assertTrue(pd.isna(evaluation.loc[5, "quantity"]))

    def test_tabular_data_has_no_fake_timeline(self):
        frame = pd.DataFrame({"customer_id": [1, 2, 3], "region": ["N", "S", "N"], "balance": [10.1, 20.5, 30.8]})
        result, business, forecast, evaluation, contract = self.run_frame(frame, {})
        self.assertEqual(result["overall_status"], "NOT_SUITABLE")
        self.assertEqual(len(business), 3)
        self.assertIsNone(forecast)
        self.assertIsNone(evaluation)
        self.assertIsNone(contract["date_column"])

    def test_unique_continuous_measure_is_not_identifier(self):
        frame = pd.DataFrame({"transaction_id": range(1, 11), "amount": np.linspace(10.1, 19.9, 10)})
        roles = {item["column"]: item["role"] for item in detect_roles(frame)["columns"]}
        self.assertEqual(roles["transaction_id"], "primary_identifier")
        self.assertEqual(roles["amount"], "numerical_measure")

    def test_rate_uses_selected_mean_without_averaging_dimension(self):
        dates = pd.date_range("2024-01-01", periods=8, freq="W-MON")
        frame = pd.DataFrame({"date": np.repeat(dates, 2), "branch": [1, 2] * 8,
                              "conversion_rate": [0.1, 0.3] * 8})
        result, business, forecast, _, _ = self.run_frame(frame, {
            "date_column": "date", "target_column": "conversion_rate",
            "frequency": "auto", "duplicate_aggregation": "mean"})
        self.assertEqual(result["frequency"], "W-MON")
        self.assertEqual(len(business), 16)
        self.assertEqual(len(forecast), 8)
        self.assertTrue(np.allclose(forecast["conversion_rate"], 0.2))
        self.assertNotIn("branch", forecast)

    def test_irregular_dates_remain_irregular(self):
        frame = pd.DataFrame({"date": ["2024-01-01", "2024-01-03", "2024-01-08", "2024-01-21"],
                              "inventory": [10, 12, 13, 9]})
        result, _, forecast, _, _ = self.run_frame(frame, {
            "date_column": "date", "target_column": "inventory", "frequency": "auto"})
        self.assertEqual(result["frequency"], "irregular")
        self.assertEqual(len(forecast), 4)

    def test_manual_role_override_is_persisted(self):
        dates = pd.date_range("2024-01-01", periods=5, freq="D")
        frame = pd.DataFrame({"date": dates, "ambiguous": [1, 2, 3, 4, 5]})
        _, _, _, _, contract = self.run_frame(frame, {
            "date_column": "date", "target_column": "ambiguous", "frequency": "D",
            "semantic_roles": {"ambiguous": "target"}})
        role = next(item for item in contract["semantic_roles"] if item["column"] == "ambiguous")
        self.assertEqual(role["role"], "target")
        self.assertEqual(role["confidence_kind"], "user_selected")

    def test_profile_charts_use_full_data_and_semantic_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "retail.csv"
            pd.DataFrame({"store": [1, 1, 2, 2, 3, 3],
                          "sales": [10, 20, 30, 40, 50, 60]}).to_csv(source, index=False)
            profile = profile_dataset(ProfileRequest(file_path=str(source)))
            specs = {item["type"]: item for item in profile["chart_specs"]}
            self.assertEqual(specs["histogram"]["column"], "sales")
            self.assertEqual(sum(specs["histogram"]["values"]), 6)
            self.assertEqual(specs["bar"]["column"], "store")
            self.assertEqual(sum(specs["bar"]["values"]), 6)
            self.assertFalse(specs["bar"]["sampled"])

    def test_walmart_uploaded_regression_when_available(self):
        source = Path(__file__).resolve().parents[2] / "uploads/user_1/1797260995190-864906_train.csv"
        if not source.exists():
            self.skipTest("Uploaded Walmart fixture is unavailable")
        original = pd.read_csv(source)
        self.assertEqual(original.shape, (421570, 5))
        self.assertEqual(original["Store"].nunique(), 45)
        self.assertEqual(original["Dept"].nunique(), 81)
        self.assertEqual(original["Date"].nunique(), 143)
        self.assertEqual(round(original["Weekly_Sales"].sum(), 2), 6737218987.11)
        self.assertEqual(int((original["Weekly_Sales"] < 0).sum()), 1285)
        self.assertEqual(int((original["Weekly_Sales"] == 0).sum()), 73)
        self.assertEqual(int(original["IsHoliday"].sum()), 29661)
        with tempfile.TemporaryDirectory() as directory:
            pipeline = PreprocessingPipeline(str(source), "u", "run", {
                "date_column": "date", "target_column": "weekly_sales",
                "frequency": "auto", "duplicate_aggregation": "sum"})
            result = pipeline.run_pipeline(directory)
            business = pd.read_csv(Path(directory) / "business_data.csv")
            forecast = pd.read_csv(Path(directory) / "cleaned_data.csv")
            self.assertEqual(len(business), 421570)
            self.assertEqual(len(forecast), 143)
            self.assertEqual(result["frequency"], "W-FRI")
            self.assertEqual(round(forecast["weekly_sales"].sum(), 2), 6737218987.11)
            self.assertEqual(pipeline.outlier_count, 12)
            self.assertEqual(business["store"].nunique(), 45)
            self.assertEqual(business["dept"].nunique(), 81)
            self.assertEqual(int((business["weekly_sales"] < 0).sum()), 1285)


if __name__ == "__main__":
    unittest.main()
