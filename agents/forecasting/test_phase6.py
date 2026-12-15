import tempfile
import unittest
from pathlib import Path
import pandas as pd
import numpy as np
from pipeline import ForecastingPipeline
from agents.lineage import verify


class Series(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = d = Path(tmp.name)
        t = pd.date_range("2020-01-01", periods=160)
        x = np.random.default_rng(42).uniform(0, 10, len(t))
        f = pd.DataFrame(dict(date=t, value=10 * x, schedule=x))
        f.to_csv(d / "cleaned_data.csv", index=False)
        pd.concat(
            [
                f.assign(region="A", type="R"),
                f.assign(region="B", type="R", value=-f.value),
            ]
        ).to_csv(d / "observations.csv", index=False)
        self.p = ForecastingPipeline(
            str(d / "cleaned_data.csv"),
            "date",
            "value",
            "D",
            "1",
            "run",
            horizon=3,
            selected_models=[],
            output_dir=str(d / "out"),
            models_dir=str(d / "model"),
            preprocessing_contract={"aggregation_rules": {"value": "sum"}},
        )
        self.future = [
            dict(date=str(day.date()), schedule=v)
            for day, v in zip(pd.date_range(t[-1], periods=4)[1:], [1, 8, 2])
        ]

    def test_composite_groups(self):
        self.p.group_options = dict(dimensions=["region", "type"], budget=2)
        report = self.p.run()
        a, b = report["grouped_forecasting"]["groups"]
        self.assertEqual(a["status"], "completed", a)
        self.assertEqual(b["status"], "completed", b)
        self.assertNotEqual(a["id"], b["id"])
        self.assertAlmostEqual(a["points"][0]["forecast"], -b["points"][0]["forecast"])
        self.assertFalse(a["downstream_suitable"])
        verify(report, self.folder / "out", self.folder / "model")
        (self.folder / "model/model.joblib").write_bytes(b"stale")
        with self.assertRaises(ValueError):
            verify(report, self.folder / "out", self.folder / "model")

    def test_empirical_bounds(self):
        from models import SeasonalNaiveWrapper

        m = SeasonalNaiveWrapper()
        y = pd.Series(np.arange(100.0) ** 2)
        m.fit(y, pd.Series(pd.date_range("2020-01-01", periods=100)), "D", 1)
        l, u = m.predict_interval(3, 0.80)
        a, b = m.predict_interval(3, 0.95)
        self.assertTrue((a <= l).all() and (b >= u).all())
        self.assertEqual(u[0] - y.iloc[-1], 159)
        self.assertEqual(m.interval_evidence[0]["observations"], 99)

    def test_group_budget(self):
        self.p.group_options = dict(dimensions=["region"], budget=1)
        with self.assertRaisesRegex(ValueError, "budget"):
            self.p.run()

    def test_schedule(self):
        self.p.selected_models.append("LightGBM")
        self.p.feature_options = dict(
            availability="known_future",
            known_at_each_origin=True,
            columns=["schedule"],
            future=self.future,
        )
        report = self.p.run()
        self.assertEqual(report["winner_model"], "LightGBM")
        self.assertEqual(report["external_features"]["used_columns"], ["schedule"])
        self.assertTrue(
            np.allclose(self.p.future_forecast_df.forecast, [10, 80, 20], atol=10)
        )
        for bad in [
            dict(availability="historical"),
            dict(future=self.future[::-1]),
            dict(future=self.future[:1]),
            dict(columns=["value"]),
        ]:
            from segments import attach_external

            with self.assertRaises(ValueError):
                attach_external(self.p, dict(self.p.feature_options, **bad))
