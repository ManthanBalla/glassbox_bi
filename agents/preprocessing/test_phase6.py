import unittest
import pandas as pd
from pipeline import PreprocessingPipeline, aggregate_periods, recommended_aggregation


class Grain(unittest.TestCase):
    def test_weight(self):
        f = pd.DataFrame(dict(date=[1, 1, 2], rate=[10, 20, None], weight=[1, 3, 5]))
        r = aggregate_periods(f, "date", "rate", "weighted_mean", "weight")
        self.assertEqual(r.rate.iloc[0], 17.5)
        self.assertTrue(pd.isna(r.rate.iloc[1]))
        self.assertEqual(recommended_aggregation("stock_units"), "last")
        with self.assertRaises(ValueError):
            aggregate_periods(
                f.assign(weight=-1), "date", "rate", "weighted_mean", "weight"
            )

    def test_anchor_observations_once(self):
        p = PreprocessingPipeline.__new__(PreprocessingPipeline)
        p.config = {}
        p.agg_method = "mean"
        p.agg_confirmed = True
        p._log_action = lambda *args, **kwargs: None
        f = pd.DataFrame(
            dict(
                date=["2024-01-01", "2024-01-01", "2024-01-02", "2024-02-01"],
                rate=[5, 15, 40, 30],
            )
        )
        aligned, _ = p.step8_time_series_alignment(f, "date", "rate", "MS")
        self.assertEqual(aligned.rate.tolist(), [20, 30])
