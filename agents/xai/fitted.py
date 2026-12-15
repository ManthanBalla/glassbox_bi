"""Native explanations from fitted artifacts; never trains replacement models."""
import hashlib
import numpy as np
import pandas as pd
import joblib


def explain_artifact(model, file, points):
    artifact = joblib.load(file)
    if not points:
        raise ValueError('No forecast timestamps')
    expected = np.asarray([p['forecast'] for p in points], dtype=float)
    if not np.isfinite(expected).all():
        raise ValueError('Nonfinite exported predictions')
    fitted = getattr(artifact, 'model_res', artifact)
    result = {'artifact_sha256': hashlib.sha256(file.read_bytes()).hexdigest(),
              'artifact_scope': 'final_refit', 'artifact_path': str(file)}
    if model == 'Seasonal Naive':
        if type(artifact).__name__ != 'SeasonalNaiveWrapper' or not hasattr(artifact,'last_cycle_values'):
            raise ValueError('Expected fitted Seasonal Naive wrapper')
        predicted=np.asarray(artifact.predict(len(points)),dtype=float)
        result['configuration']={'seasonal_period':artifact.seasonal_period,'last_cycle_values':artifact.last_cycle_values.tolist()}
    elif model == 'Prophet':
        if type(artifact).__name__ != 'Prophet':
            raise ValueError('Expected fitted Prophet artifact')
        frame = pd.DataFrame({'ds': pd.to_datetime([p['date'] for p in points])})
        components = artifact.predict(frame)
        predicted = components.yhat.to_numpy(dtype=float)
        reconstructed = components.trend*(1+components.multiplicative_terms)+components.additive_terms
        result.update(forecast_components=[{'date': p['date'], 'trend': float(row.trend),
            'additive': float(row.additive_terms), 'multiplicative_effect': float(row.trend*row.multiplicative_terms),
            'sum': float(reconstructed.iloc[i]), 'prediction': float(row.yhat),
            'seasonal_components': {name: float(row[name]) for name in artifact.seasonalities if name in row}}
            for i, (p, (_, row)) in enumerate(zip(points, components.iterrows()))],
            component_type='exact_Prophet', component_formula='trend*(1+multiplicative_terms)+additive_terms',
            component_reconstruction_error=float(np.max(np.abs(reconstructed-predicted))),
            configuration={'growth':artifact.growth,'seasonalities':artifact.seasonalities,
                'changepoint_prior_scale':artifact.changepoint_prior_scale,
                'changepoints':[str(d) for d in artifact.changepoints],
                'external_regressors':list(artifact.extra_regressors)})
    elif model == 'ETS (Exponential Smoothing)':
        if not hasattr(fitted,'level') or not hasattr(fitted,'forecast'):
            raise ValueError('Expected fitted ETS artifact')
        predicted=np.asarray(fitted.forecast(len(points)),dtype=float)
        structure=fitted.model
        result['configuration']={'trend':structure.trend,'seasonal':structure.seasonal,
            'damped_trend':structure.damped_trend,'seasonal_period':structure.seasonal_periods}
        result['fitted_parameters']={k:float(v) for k,v in fitted.params.items() if np.isscalar(v) and isinstance(v,(float,int,np.number)) and np.isfinite(v)}
        if structure.trend in (None,'add') and structure.seasonal in (None,'add'):
            m=structure.seasonal_periods or 1
            phi=float(fitted.params.get('damping_trend',1)) if structure.damped_trend else 1.
            trend=float(np.asarray(fitted.trend)[-1]) if structure.trend else 0.
            level=float(np.asarray(fitted.level)[-1])
            rows=[]
            for i,p in enumerate(points):
                tr=trend*sum(phi**k for k in range(1,i+2))
                season=float(np.asarray(fitted.season)[-m+i%m]) if structure.seasonal else 0.
                rows.append({'date':p['date'],'level':level,'trend':tr,'seasonal':season,'sum':level+tr+season})
            result.update(forecast_components=rows,component_type='exact_additive_ETS',
                component_formula='level + trend*sum(phi^k,k=1..h) + seasonal',
                component_reconstruction_error=float(np.max(np.abs(np.array([r['sum'] for r in rows])-predicted))))
    elif model == 'ARIMA / SARIMA':
        if not hasattr(fitted,'param_names') or not hasattr(fitted.model,'order'):
            raise ValueError('Expected fitted SARIMA artifact')
        predicted=np.asarray(fitted.forecast(len(points)),dtype=float)
        result.update(configuration={'order':fitted.model.order,'seasonal_order':fitted.model.seasonal_order},
            coefficients={str(k):float(v) for k,v in zip(fitted.param_names,fitted.params)},
            convergence=getattr(fitted,'mle_retvals',{}).get('converged'),
            coefficient_limit='Fitted lag coefficients are not universal feature importance or causal effects.')
    elif model == 'Theta':
        if not hasattr(fitted,'forecast') or not hasattr(fitted,'params'):
            raise ValueError('Expected fitted Theta artifact')
        predicted=np.asarray(fitted.forecast(len(points)),dtype=float)
        result.update(fitted_parameters={str(k):float(v) for k,v in fitted.params.items()},
            component_type='Theta fitted parameter explanation; additive components unavailable')
    else:
        return None
    tolerance=1e-8*max(1.,float(np.max(np.abs(expected))))
    error=float(np.max(np.abs(predicted-expected)))
    passed=bool(np.isfinite(predicted).all() and error<=tolerance)
    if result.get('component_reconstruction_error',0)>tolerance:
        passed=False
    result['reproduction']={'passed':passed,'max_absolute_error':error,'tolerance':tolerance}
    if not passed:
        result.pop('forecast_components',None)
    return result
