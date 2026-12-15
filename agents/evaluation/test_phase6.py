import unittest
import tempfile
from pathlib import Path
import numpy as np
import pandas as pd
from pipeline import cross_validate
from model_registry import LightGBMWrapper, LSTMWrapper
from validation import validation_plan


class Replay(unittest.TestCase):
    def test_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = pd.DataFrame(
                dict(
                    date=pd.date_range("2020-01-01", periods=90),
                    value=np.arange(90) + np.sin(np.arange(90)),
                )
            )
            file = Path(tmp) / "series.csv"
            f.to_csv(file, index=False)
            for model in [
                LightGBMWrapper(),
                LSTMWrapper(lookback=7, hidden_size=4, epochs=2, batch_size=8),
            ]:
                model.fit(f.value, f.date, "D", 1)
                cfg = dict(model.hyperparameters, seasonal_period=1)
                cv = cross_validate(
                    file,
                    "date",
                    "value",
                    model.name,
                    "D",
                    {"folds": 2},
                    {},
                    forecast_horizon=4,
                    model_configuration=cfg,
                )
                self.assertEqual(cv["status"], "available", cv)
                for fold in cv["folds"]:
                    self.assertEqual(fold["model_configuration"], model.hyperparameters)
                    self.assertLess(fold["train_end"], fold["validation_start"])

    def test_fold_capacity(self):
        self.assertEqual(validation_plan(114, 12, 24, 52, {}, True)["horizon"], 5)
        self.assertEqual(validation_plan(128, 12, 24, 52, {}, True)["horizon"], 12)
