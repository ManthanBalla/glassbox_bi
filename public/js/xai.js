document.addEventListener('DOMContentLoaded', () => {
  const base = '/api/agents/xai';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = value => value == null || !Number.isFinite(Number(value)) ? 'Unavailable' : Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
  const say = value => { $('message').textContent = value || ''; };
  let forecasts = [], timer = null, currentJob = null;
  async function init() {
    try {
      const auth = await api.get('/api/auth/me');
      if (!auth.success) { location.href = '/login.html'; return; }
      $('current-user').textContent = auth.user.full_name || 'Analyst';
      const [health, data] = await Promise.all([api.get(`${base}/health`), api.get(`${base}/forecasts`)]);
      $('service-state').textContent = health.success ? 'Service ready' : 'Service unavailable';
      if (!data.success) throw Error(data.message);
      forecasts = data.forecasts;
      const datasets = new Map(forecasts.map(row => [row.processed_dataset_id, row.source_file_name || row.processed_dataset_id]));
      $('dataset-select').innerHTML = '<option value="">Select a dataset</option>' + [...datasets].map(([id, label]) => `<option value="${esc(id)}">${esc(label)}</option>`).join('');
      const initial = new URLSearchParams(location.search).get('forecastRunId');
      const matched = forecasts.find(row => row.id === initial);
      if (matched) { $('dataset-select').value = matched.processed_dataset_id; selectDataset(); $('forecast-select').value = matched.id; await inspect(); }
      if (!forecasts.length) $('precheck').textContent = 'Run Forecasting Agent first; no dataset upload is needed here.';
      await history();
    } catch (err) { say(err.message || 'XAI Studio could not load.'); }
  }
  function selectDataset() {
    const rows = forecasts.filter(row => row.processed_dataset_id === $('dataset-select').value);
    $('forecast-select').innerHTML = '<option value="">Select a forecast</option>' + rows.map(row => `<option value="${esc(row.id)}">${esc(row.winner_model)} · ${esc(row.id.slice(0, 8))}</option>`).join('');
    $('evaluation-select').innerHTML = '<option value="">No evaluation selected</option>';
    $('run-button').disabled = true;
  }
  async function inspect() {
    const id = $('forecast-select').value;
    $('run-button').disabled = true;
    if (!id) return;
    try {
      const [check, evals] = await Promise.all([api.get(`${base}/precheck/${encodeURIComponent(id)}`), api.get(`${base}/evaluations/${encodeURIComponent(id)}`)]);
      if (!check.success || !evals.success) throw Error(check.message || evals.message);
      $('precheck').textContent = check.eligible ? `Ready: ${check.model}. Saved forecast, model metadata and preprocessing evidence found.` : check.reasons.join(' ');
      $('evaluation-select').innerHTML = '<option value="">No evaluation selected</option>' + evals.evaluations.map(row => `<option value="${esc(row.id)}">${esc(row.decision || 'Evaluated')} · reliability ${fmt(row.reliability_score)} · ${esc(row.id.slice(0, 8))}</option>`).join('');
      $('run-button').disabled = !check.eligible;
    } catch (err) { say(err.message); }
  }
  async function history() {
    const response = await api.get(`${base}/jobs`);
    if (!response.success) throw Error(response.message);
    $('history-list').innerHTML = response.jobs.length ? response.jobs.map(job => `<div class="eval-history-item"><div><strong>${esc(job.status)}</strong> · forecast ${esc(job.forecast_job_id.slice(0, 8))}<br><small>${esc(job.id.slice(0, 8))} · ${esc(new Date(job.created_at).toLocaleString())}</small></div><div>${job.status === 'completed' ? `<button data-open="${esc(job.id)}">Open report</button>` : job.status === 'failed' ? esc(job.error_message || 'Failed') : `<button data-watch="${esc(job.id)}">View status</button>`}</div></div>`).join('') : 'No explanations saved yet.';
  }
  async function run() {
    say(''); $('run-button').disabled = true;
    try {
      const response = await api.post(`${base}/run`, { forecastRunId: $('forecast-select').value, evaluationRunId: $('evaluation-select').value || null, mode: $('mode-select').value });
      if (!response.success) throw Error(response.message);
      watch(response.jobId);
      await history();
    } catch (err) { say(err.message); $('run-button').disabled = false; }
  }
  function watch(id) {
    if (timer) clearInterval(timer);
    const check = async () => {
      try {
        const response = await api.get(`${base}/jobs/${encodeURIComponent(id)}`);
        if (!response.success) throw Error(response.message);
        $('job-status').textContent = `Explanation ${response.job.status}`;
        if (response.job.status === 'completed') { clearInterval(timer); timer = null; await open(id); await history(); $('run-button').disabled = false; }
        if (response.job.status === 'failed') { clearInterval(timer); timer = null; say(response.job.error_message || 'Explanation failed.'); await history(); $('run-button').disabled = false; }
      } catch (err) { clearInterval(timer); timer = null; say(err.message); $('run-button').disabled = false; }
    };
    check(); timer = setInterval(check, 1800);
  }
  async function open(id) {
    try {
      const response = await api.get(`${base}/jobs/${encodeURIComponent(id)}/report`);
      if (!response.success) throw Error(response.message);
      render(response.report);
      currentJob = id;
      $('download-link').href = `${base}/jobs/${encodeURIComponent(id)}/download`;
      $('results').hidden = false;
      $('results').scrollIntoView({ behavior: 'smooth' });
    } catch (err) { say(err.message); }
  }
  function render(r) {
    const cards = [['Model', r.model], ['Target', r.target], ['Frequency', r.frequency], ['Evaluation decision', r.evaluation?.decision?.status || 'Not evaluated'], ['Explanation quality', r.quality?.status || 'Not scored']];
    $('overview').innerHTML = cards.map(([label, value]) => `<div class="xai-stat"><small>${esc(label)}</small><strong>${esc(value)}</strong></div>`).join('');
    $('selection').textContent = `${r.selection.statement} Holdout metric: ${fmt(r.selection.winner_metric)}. This ranking does not prove future performance.`;
    $('leaderboard').innerHTML = r.selection.leaderboard.map(row => `<tr><td>${esc(row.model_name)}</td><td>${esc(row.status)}</td><td>${fmt(row.rmse)}</td><td>${esc(row.rank ?? '')}</td><td>${esc(row.skip_reason || r.selection.eligibility?.[row.model_name]?.reason || '')}</td></tr>`).join('');
    $('construction').textContent = r.model_native.construction;
    $('parameters').innerHTML = `<details><summary>Saved model parameters</summary><pre>${esc(JSON.stringify(r.model_native.parameters, null, 2))}</pre></details>` +
      (r.model_native.reproduction ? `<p>Saved model reproduction: ${r.model_native.reproduction.passed ? 'passed' : 'failed'}; maximum absolute error ${fmt(r.model_native.reproduction.max_absolute_error)}.</p>` : '') +
      (r.model_native.coefficients ? `<details><summary>Fitted ARIMA coefficients</summary><pre>${esc(JSON.stringify(r.model_native.coefficients, null, 2))}</pre><p>These are not exact forecast contributions.</p></details>` : '') +
      (r.model_native.forecast_components ? `<details><summary>Verified additive ETS forecast components</summary><div class="eval-table-wrap"><table><thead><tr><th>Date</th><th>Level</th><th>Trend</th><th>Seasonal</th><th>Sum</th></tr></thead><tbody>${r.model_native.forecast_components.map(c => `<tr><td>${esc(c.date)}</td><td>${fmt(c.level)}</td><td>${fmt(c.trend)}</td><td>${fmt(c.seasonal)}</td><td>${fmt(c.sum)}</td></tr>`).join('')}</tbody></table></div></details>` : '');
    if (r.model_native.tree_contributions) {
      $('parameters').innerHTML += `<details><summary>Verified recursive LightGBM tree contributions</summary><p>Values sum with the bias to each model prediction. Engineered lag and calendar associations are not causal effects.</p><div class="eval-table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Prediction</th><th>Top model contributions</th></tr></thead><tbody>${r.model_native.tree_contributions.map(row => `<tr><td>${row.horizon_step}</td><td>${esc(row.date)}</td><td>${fmt(row.prediction)}</td><td>${esc([...row.contributions].sort((a,b) => Math.abs(b.shap_value) - Math.abs(a.shap_value)).slice(0,4).map(c => `${c.feature}: ${fmt(c.shap_value)}`).join(', '))}</td></tr>`).join('')}</tbody></table></div><h3>Average absolute contribution across forecast horizons</h3><ul class="xai-list">${r.model_native.horizon_importance.map(row => `<li>${esc(row.feature)}: ${fmt(row.mean_absolute_contribution_across_future_horizons)}</li>`).join('')}</ul></details>`;
    }
    if (r.model_native.integrated_gradients) {
      $('parameters').innerHTML += `<details><summary>LSTM Integrated Gradients by forecast horizon</summary><p>Attributions compare the current input window with the earliest observed training window. A small convergence delta supports numerical completeness for this reference.</p><div class="eval-table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Largest historical contributions</th><th>Convergence delta</th></tr></thead><tbody>${r.model_native.integrated_gradients.map(row => `<tr><td>${row.horizon_step}</td><td>${esc(row.forecast_date)}</td><td>${esc(row.contributions.map((value,index) => ({date:row.input_dates[index],value})).sort((a,b) => Math.abs(b.value) - Math.abs(a.value)).slice(0,5).map(item => `${item.date}: ${fmt(item.value)}`).join(', '))}</td><td>${fmt(row.convergence_delta)}</td></tr>`).join('')}</tbody></table></div></details>`;
    }
    $('references').innerHTML = r.model_native.references?.length ? `<h3>Historical references</h3><div class="eval-table-wrap"><table><thead><tr><th>Forecast date</th><th>Reference date</th><th>Observed value</th><th>Forecast</th></tr></thead><tbody>${r.model_native.references.map(row => `<tr><td>${esc(row.forecast_date)}</td><td>${esc(row.reference_date)}</td><td>${fmt(row.reference_value)}</td><td>${fmt(row.forecast)}</td></tr>`).join('')}</tbody></table></div>` : `<p>${esc(r.model_native.limitations.join(' '))}</p>`;
    $('preprocessing').innerHTML = `<p>Data quality: ${fmt(r.preprocessing.quality_before)} before, ${fmt(r.preprocessing.quality_after)} after. Forecast readiness: ${fmt(r.preprocessing.readiness)}.</p><details><summary>Recorded transformations</summary><pre>${esc(JSON.stringify(r.preprocessing.transformations, null, 2))}</pre></details>`;
    $('decomposition').textContent = r.decomposition ? `Historical STL decomposition computed with period ${r.decomposition.period}. This describes observed data, not a future prediction's model contribution.` : 'Historical decomposition was skipped or lacked enough seasonal observations.';
    $('evaluation').innerHTML = r.evaluation ? `<p><strong>${esc(r.evaluation.decision?.status)}</strong> · reliability index ${fmt(r.evaluation.reliability?.score)}. Reliability is not a probability of correctness.</p><h3>Decision reasons</h3><ul class="xai-list">${(r.evaluation.decision?.reasons || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul><details><summary>Corrective actions and evidence</summary><pre>${esc(JSON.stringify({actions:r.evaluation.decision?.actions, leakage:r.evaluation.leakage, stability:r.evaluation.stability, intervals:r.evaluation.intervals}, null, 2))}</pre></details>` : '<p>No evaluation run selected. Forecast reliability is unassessed here.</p>';
    $('methods').innerHTML = r.methods.map(m => `<tr><td>${esc(m.name)}</td><td>${m.applicable ? 'Yes' : 'No'}</td><td>${m.succeeded ? 'Completed' : m.available ? 'Skipped' : 'Unavailable'}</td><td>${esc(m.reason)}</td></tr>`).join('');
    $('quality').textContent = `Explanation quality: ${r.quality.status}. ${r.quality.reason}`;
    $('limitations').innerHTML = `<h3>Limitations</h3><ul class="xai-list">${r.limitations.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
    $('scenario-panel').hidden = !(r.model === 'Seasonal Naive' && r.model_native.reproduction?.passed);
    $('scenario-step').max = Math.min(r.model_native.references?.length || 0, r.future_forecast?.length || 0);
    $('scenario-result').textContent = '';
  }
  async function scenario() {
    if (!currentJob) return;
    $('scenario-result').textContent = 'Running scenario…';
    try {
      const response = await api.post(`${base}/jobs/${encodeURIComponent(currentJob)}/experiment`, {
        horizonStep: Number($('scenario-step').value), observationDelta: Number($('scenario-delta').value) });
      if (!response.success) throw Error(response.message);
      const r = response.result;
      $('scenario-result').textContent = `Original ${fmt(r.original_forecast)} → scenario ${fmt(r.scenario_forecast)} (change ${fmt(r.forecast_change)}). Historical reference: ${r.reference.reference_date}. ${r.limitations.join(' ')}`;
    } catch (err) { $('scenario-result').textContent = err.message; }
  }
  $('dataset-select').addEventListener('change', selectDataset);
  $('forecast-select').addEventListener('change', inspect);
  $('run-button').addEventListener('click', run);
  $('scenario-button').addEventListener('click', scenario);
  $('history-list').addEventListener('click', event => { const id = event.target.dataset.open || event.target.dataset.watch; if (event.target.dataset.open) open(id); else if (id) watch(id); });
  init();
});
