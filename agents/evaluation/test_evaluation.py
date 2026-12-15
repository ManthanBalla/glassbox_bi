"""Focused numerical and artifact contract tests for Agent 3."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from metrics import calculate
from diagnostics import intervals, leakage, bias, residuals
from pipeline import evaluate, make_folds, score, decide


class MetricsTests(unittest.TestCase):
    def test_basic_metrics(self):
        result = calculate([1, 2, 3], [2, 2, 2], [1, 2, 3, 4], 1)
        self.assertAlmostEqual(result['mae'], 2/3)
        self.assertAlmostEqual(result['mse'], 2/3)
        self.assertAlmostEqual(result['rmse'], np.sqrt(2/3))
        self.assertAlmostEqual(result['mean_error'], 0)
        self.assertAlmostEqual(result['mase'], 2/3)
        self.assertAlmostEqual(result['r2'], 0)

    def test_zero_negative_and_missing(self):
        result = calculate([0, -2, np.nan], [0, -1, 99], [2, 2, 2], 1)
        self.assertEqual(result['count'], 2)
        self.assertEqual(result['mape'], 50.0)
        self.assertAlmostEqual(result['smape'], 100/3)
        self.assertIsNone(result['mase'])
        self.assertAlmostEqual(result['wape'], 50)

    def test_constant_target(self):
        self.assertIsNone(calculate([4, 4], [3, 5])['r2'])

    def test_folds_are_chronological(self):
        folds = make_folds(50, 5, 3, 'expanding')
        self.assertEqual(len(folds), 3)
        self.assertTrue(all(start < split < end for start, split, end in folds))
        self.assertTrue(all(folds[i][2] == folds[i+1][1] for i in range(2)))

    def test_intervals(self):
        result = intervals(pd.DataFrame({'actual': [1, 5], 'lower_80': [0, 2], 'upper_80': [2, 4]}))
        self.assertEqual(result['80']['coverage'], 50)
        self.assertEqual(result['80']['outside'], 1)
        self.assertEqual(result['95']['status'], 'unavailable')

    def test_confirmed_overlap_rejects(self):
        integrity = leakage({'split_info': {'train_end': '2024-02-01', 'holdout_start': '2024-01-01'}}, pd.DataFrame({'date': ['2024-01-01']}), True)
        self.assertEqual(integrity['status'], 'Confirmed leakage')
        assessment = score({'rmse': 1}, {'rmse': 2}, {'status': 'unavailable'}, {}, {}, {}, integrity, 6, {})
        decision = decide(assessment, {'rmse': 1}, {'rmse': 2}, {'status': 'unavailable'}, {}, integrity, {})
        self.assertEqual(decision['status'], 'REJECT')

    def test_original_target_mismatch_is_critical(self):
        report = {'split_info': {'train_end': '2024-01-01', 'holdout_start': '2024-02-01'},
                  'evaluation_preprocessing': 'fitted on training dates only'}
        holdout = pd.DataFrame({'date': ['2024-02-01'], 'actual': [999]})
        original = pd.DataFrame({'date': ['2024-02-01'], 'actual': [10]})
        self.assertEqual(leakage(report, holdout, True, original)['status'], 'Confirmed leakage')

    def test_bias_direction_and_residual_sign(self):
        result = bias([10, 20, 30], [5, 15, 25])
        self.assertEqual(result['direction'], 'underpredicts')
        self.assertEqual(result['cumulative_error'], 15)
        series = residuals([10, 20, 30], [5, 15, 25], ['a', 'b', 'c'])
        self.assertEqual(series['points'][0]['residual'], 5)

    def test_short_series_residual_diagnostics_unavailable(self):
        result = residuals([1, 2], [1, 2], ['a', 'b'])
        self.assertIsNone(result['ljung_box'])
        self.assertEqual(result['heteroscedasticity']['status'], 'unavailable')

    def test_missing_evidence_no_score(self):
        integrity = {'status': 'Insufficient evidence'}
        assessment = score({'rmse': 1}, {'rmse': 2}, {'status': 'unavailable'}, {}, {}, {}, integrity, 3, {})
        self.assertIsNone(assessment['score'])
        self.assertLess(assessment['evidence_completeness'], 60)


class PipelineTests(unittest.TestCase):
    def test_saved_handoff_and_artifacts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            forecast, output = root/'forecast', root/'evaluation'
            forecast.mkdir()
            dates = pd.date_range('2020-01-01', periods=60, freq='MS')
            series = np.array([100 + .5*i + 5*np.sin(i*2*np.pi/12) for i in range(60)])
            source = root/'evaluation_source.csv'
            pd.DataFrame({'date': dates.astype(str), 'sales': series}).to_csv(source, index=False)
            pd.DataFrame({'date': dates[-6:].astype(str), 'actual': series[-6:],
                          'seasonal_naive': series[-18:-12]}).to_csv(forecast/'holdout_predictions.csv', index=False)
            (forecast/'report.json').write_text(json.dumps({'winner_model': 'Seasonal Naive',
                'date_column': 'date', 'target_column': 'sales', 'frequency': 'MS', 'seasonal_period': 12,
                'train_observations': 54, 'split_info': {'train_end': '2024-06-01', 'holdout_start': '2024-07-01'},
                'evaluation_preprocessing': 'Imputation and optional capping are fitted on training dates only;'}))
            result = evaluate({'forecast_dir': str(forecast), 'output_dir': str(output),
                               'forecast_run_id': 'test-run', 'dataset_id': 'test-dataset',
                               'evaluation_source_path': str(source), 'config': {'folds': 3, 'validation_horizon': 3}})
            self.assertEqual(result['cross_validation']['status'], 'available')
            self.assertEqual(result['raw_metrics']['count'], 6)
            self.assertTrue((output/'evaluation_report.json').is_file())
            self.assertTrue((output/'residuals.csv').is_file())
            self.assertEqual(json.loads((output/'evaluation_report.json').read_text())['version'], 'evaluation-3.0')


if __name__ == '__main__':
    unittest.main(verbosity=2)
