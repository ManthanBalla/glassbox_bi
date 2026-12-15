"""Regression checks for fixed structure and honest evidence."""
import unittest
import numpy as np
import pandas as pd
from model_registry import ETSWrapper
from metrics import calculate
from validation import validation_plan
from pipeline import make_folds

class Phase3Tests(unittest.TestCase):
    def test_seasonal_ets_preserves_52(self):
        model = ETSWrapper()
        model.fixed_configuration = {'trend': 'add', 'seasonal': 'add'}
        y = pd.Series(100 + np.arange(114)*.1 + 10*np.sin(np.arange(114)*2*np.pi/52))
        model.fit(y, pd.Series(pd.date_range('2020-01-03', periods=114, freq='W-FRI')), 'W-FRI', 52)
        self.assertEqual(model.hyperparameters['seasonal_period'], 52)
        self.assertEqual(model.hyperparameters['seasonal'], 'add')
    def test_insufficient_seasonal_history_never_falls_back(self):
        model = ETSWrapper()
        model.fixed_configuration = {'trend': 'add', 'seasonal': 'add'}
        with self.assertRaises(RuntimeError):
            model.fit(pd.Series(np.arange(60)+100), pd.Series(pd.date_range('2020-01-01', periods=60)), 'D', 52)
    def test_manual_request_not_silently_reduced(self):
        result = validation_plan(114, 12, 16, 52, {'folds':4, 'max_model_fits':4})
        self.assertEqual(result['status'], 'unavailable')
    def test_nonfinite_predictions_fail(self):
        with self.assertRaises(ValueError): calculate([1,2], [1,np.nan])
    def test_sliding_fixed_width(self):
        folds=make_folds(100,10,3,'rolling')
        self.assertEqual(len(set(split-start for start,split,end in folds)),1)
    def test_zero_percentage_denominators(self):
        r=calculate([0,0],[0,0])
        self.assertEqual(r['smape'],0)
        self.assertIsNone(r['mape'])
        self.assertIsNone(r['wape'])
