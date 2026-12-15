import tempfile, unittest
from pathlib import Path
import numpy as np
import pandas as pd
import joblib
from fitted import explain_artifact
from test_pipeline import XaiPipelineTests
from pipeline import explain

class Phase4Tests(XaiPipelineTests):
    def test_missing_requested_evaluation_rejected(self):
        with self.assertRaisesRegex(ValueError,'missing'):
            explain({**self.request,'evaluation_dir':str(self.evaluation),'evaluation_run_id':'requested'})
    def test_insufficient_evidence_never_permits_predictions(self):
        self.write(self.evaluation/'evaluation_report.json',{'forecast_run_id':'forecast-id','dataset_id':'dataset-id','selected_model':'Seasonal Naive','decision':{'status':'INSUFFICIENT EVIDENCE','downstream_suitable':True}})
        r=explain({**self.request,'evaluation_dir':str(self.evaluation)})
        self.assertFalse(r['handoff']['downstream_eligible'])
    def test_seasonal_period_mismatch_rejected(self):
        self.write(self.model/'metadata.json',{'model_name':'Seasonal Naive','seasonal_period':52})
        with self.assertRaisesRegex(ValueError,'seasonal period'): explain(self.request)
    def test_prophet_components_reconstruct_genuine_artifact(self):
        from prophet import Prophet
        ds=pd.date_range('2020-01-01',periods=80,freq='D')
        frame=pd.DataFrame({'ds':ds,'y':20+np.arange(80)*.1+np.sin(np.arange(80)*2*np.pi/7)})
        m=Prophet(yearly_seasonality=False,weekly_seasonality=True,daily_seasonality=False).fit(frame)
        future=pd.DataFrame({'ds':pd.date_range(ds[-1],periods=5,freq='D')[1:]})
        predictions=m.predict(future)
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'model.joblib';joblib.dump(m,file)
            result=explain_artifact('Prophet',file,[{'date':str(d),'forecast':float(v)} for d,v in zip(future.ds,predictions.yhat)])
        self.assertTrue(result['reproduction']['passed'])
        self.assertLess(result['component_reconstruction_error'],1e-10)
        self.assertEqual(result['configuration']['external_regressors'],[])
    def test_raw_statsmodels_ets_artifact(self):
        from statsmodels.tsa.holtwinters import ExponentialSmoothing
        y=100+np.arange(50)*.2+np.sin(np.arange(50)*2*np.pi/7)
        m=ExponentialSmoothing(y,trend='add',seasonal='add',seasonal_periods=7).fit()
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'model.joblib';joblib.dump(m,file)
            result=explain_artifact('ETS (Exponential Smoothing)',file,[{'date':str(i),'forecast':float(v)} for i,v in enumerate(m.forecast(4))])
        self.assertTrue(result['reproduction']['passed'])
        self.assertLess(result['component_reconstruction_error'],1e-9)
