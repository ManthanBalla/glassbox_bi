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
    const locals = r.local_explanations?.length ? r.local_explanations : r.model_native.integrated_gradients || [];
    $('local-prediction').innerHTML = locals.length ? locals.map((row,i) => `<option value="${i}">${esc(row.date || row.forecast_date || `Step ${i+1}`)}</option>`).join('') : '<option>No verified local explanation available</option>';
    const showLocal = () => {
      const row = locals[Number($('local-prediction').value)];
      $('local-evidence').textContent = row ? `Verified model evidence: ${JSON.stringify(row)}. Contributions describe model output, not causal effects.` : 'The fitted artifact or method evidence is unavailable.';
      if (window.xaiComponentChart) window.xaiComponentChart.destroy();
      const tree = row?.contributions?.[0]?.shap_value != null;
      const pairs = row?.contributions?.map((item,i) => tree ? [item.feature,item.shap_value] : [row.input_dates[i],item])
        || ['level','trend','seasonal','additive','multiplicative_effect','reference_value','forecast'].filter(k=>row?.[k]!=null).map(k=>[k,row[k]]);
      const canvas = $('components-chart');
      canvas.parentElement.hidden = !pairs.length || typeof Chart === 'undefined';
      if (!canvas.parentElement.hidden) {
        const title = tree ? 'TreeSHAP contribution' : row.input_dates ? 'Integrated Gradients' : 'Model evidence';
        window.xaiComponentChart = new Chart(canvas,{type:'bar',data:{labels:pairs.map(p=>p[0]),datasets:[
          {label:title+' (target units)',data:pairs.map(p=>p[1]),backgroundColor:pairs.map(p=>p[1]<0?'#be354b':'#087d85')}
        ]},options:{responsive:true,maintainAspectRatio:false,scales:{y:{title:{display:true,text:'Target units'}}}}});
      }
    };
    $('local-prediction').onchange=showLocal; showLocal();
    const cards = [['Model', r.model], ['Target', r.target], ['Frequency', r.frequency], ['Evaluation decision', r.evaluation?.decision?.status || 'Not evaluated'], ['Explanation quality', r.quality?.status || 'Not scored']];
    $('overview').innerHTML = cards.map(([label, value]) => `<div class="xai-stat"><small>${esc(label)}</small><strong>${esc(value)}</strong></div>`).join('');
    $('selection').textContent = `${r.selection.statement} Holdout metric: ${fmt(r.selection.winner_metric)}. This ranking does not prove future performance.`;
    $('leaderboard').innerHTML = r.selection.leaderboard.map(row => `<tr><td>${esc(row.model_name)}</td><td>${esc(row.status)}</td><td>${fmt(row.rmse)}</td><td>${esc(row.rank ?? '')}</td><td>${esc(row.skip_reason || r.selection.eligibility?.[row.model_name]?.reason || '')}</td></tr>`).join('');
    $('construction').textContent = r.model_native.construction;
    $('parameters').innerHTML = `<details><summary>Saved model parameters</summary><pre>${esc(JSON.stringify(r.model_native.parameters, null, 2))}</pre></details>` +
      (r.model_native.reproduction ? `<p>Saved model reproduction: ${r.model_native.reproduction.passed ? 'passed' : 'failed'}; maximum absolute error ${fmt(r.model_native.reproduction.max_absolute_error)}.</p>` : '') +
      (r.model_native.coefficients ? `<details><summary>Fitted ARIMA coefficients</summary><pre>${esc(JSON.stringify(r.model_native.coefficients, null, 2))}</pre><p>These are not exact forecast contributions.</p></details>` : '') +
      (r.model_native.forecast_components ? `<details><summary>Verified fitted forecast components</summary><div class="eval-table-wrap"><table><thead><tr><th>Date</th><th>Level</th><th>Trend</th><th>Seasonal</th><th>Sum</th></tr></thead><tbody>${r.model_native.forecast_components.map(c => `<tr><td>${esc(c.date)}</td><td>${fmt(c.level)}</td><td>${fmt(c.trend)}</td><td>${fmt(c.seasonal)}</td><td>${fmt(c.sum)}</td></tr>`).join('')}</tbody></table></div></details>` : '');
    if (r.model_native.tree_contributions) {
      $('parameters').innerHTML += `<details><summary>Verified recursive LightGBM tree contributions</summary><p>Values sum with the bias to each model prediction. Engineered lag and calendar associations are not causal effects.</p><div class="eval-table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Prediction</th><th>Top model contributions</th></tr></thead><tbody>${r.model_native.tree_contributions.map(row => `<tr><td>${row.horizon_step}</td><td>${esc(row.date)}</td><td>${fmt(row.prediction)}</td><td>${esc([...row.contributions].sort((a,b) => Math.abs(b.shap_value) - Math.abs(a.shap_value)).slice(0,4).map(c => `${c.feature}: ${fmt(c.shap_value)}`).join(', '))}</td></tr>`).join('')}</tbody></table></div><h3>Average absolute contribution across forecast horizons</h3><ul class="xai-list">${r.model_native.horizon_importance.map(row => `<li>${esc(row.feature)}: ${fmt(row.mean_absolute_contribution_across_future_horizons)}</li>`).join('')}</ul></details>`;
    }
    if (r.model_native.integrated_gradients) {
      $('parameters').innerHTML += `<details><summary>LSTM Integrated Gradients by forecast horizon</summary><p>Attributions compare the current input window with the earliest observed training window. A small convergence delta supports numerical completeness for this reference.</p><div class="eval-table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Largest historical contributions</th><th>Convergence delta</th></tr></thead><tbody>${r.model_native.integrated_gradients.map(row => `<tr><td>${row.horizon_step}</td><td>${esc(row.forecast_date)}</td><td>${esc(row.contributions.map((value,index) => ({date:row.input_dates[index],value})).sort((a,b) => Math.abs(b.value) - Math.abs(a.value)).slice(0,5).map(item => `${item.date}: ${fmt(item.value)}`).join(', '))}</td><td>${fmt(row.convergence_delta)}</td></tr>`).join('')}</tbody></table></div></details>`;
    }
    for(const chart of window.xaiDiagnostics || []) chart.destroy();
    window.xaiDiagnostics=[];
    const plot=(title,type,labels,datasets,scope)=>{
      const panel=document.createElement('section');
      const heading=document.createElement('h3');
      heading.textContent=title;
      const note=document.createElement('p');
      note.textContent=scope;
      const frame=document.createElement('div');
      frame.className='xai-chart';
      const canvas=document.createElement('canvas');
      canvas.setAttribute('aria-label',title);
      frame.append(canvas);
      const detail=document.createElement('details');
      const summary=document.createElement('summary');
      summary.textContent='View chart values';
      const values=document.createElement('pre');
      values.textContent=JSON.stringify({labels,series:datasets.map(({label,data})=>({label,data}))},null,2);
      detail.append(summary,values);
      panel.append(heading,note,frame,detail);
      $('parameters').append(panel);
      if(typeof Chart==='undefined'){frame.hidden=true;return;}
      window.xaiDiagnostics.push(new Chart(canvas,{type,data:{labels,datasets},options:{
        responsive:true,maintainAspectRatio:false,plugins:{legend:{display:type!=='line'}},
        scales:type==='line'?{x:{type:'linear',title:{display:true,text:'Lag 1 (target units)'}},y:{title:{display:true,text:'Prediction'}}}:{}
      }}));
    };
    const pd=r.model_native.PDP_ICE;
    if(pd?.grid?.length) plot('First-step dependence on lag 1','line',pd.grid,[
      {label:'Mean',data:pd.mean,borderColor:'#087d85',borderWidth:3},
      ...pd.individual.map((data,i)=>({label:'Window '+(i+1),data,pointRadius:0,borderWidth:1,borderColor:'#64748b66'}))
    ],pd.scope+' The dark line shows the mean across windows.');
    const lime=r.model_native.lime_package;
    if(lime?.runs?.length){
      const labels=Object.keys(lime.runs[0].weights);
      plot('LIME weights per standardized input','bar',labels,lime.runs.map((run,i)=>({
        label:'Seed '+run.seed+' (R^2 '+fmt(run.weighted_r2)+')',data:labels.map(k=>run.weights[k]),backgroundColor:i?'#7656ad':'#087d85'
      })),lime.scope);
    }
    const blocks=r.holdout_attribution?.permutation_importance;
    if(blocks?.length) plot('Holdout permutation importance','bar',blocks.map(b=>b.block),[
      {label:'Mean RMSE change',data:blocks.map(b=>b.mean_delta_rmse),backgroundColor:'#087d85'}
    ],blocks[0].scope);
    $('references').innerHTML = r.model_native.references?.length ? `<h3>Historical references</h3><div class="eval-table-wrap"><table><thead><tr><th>Forecast date</th><th>Reference date</th><th>Observed value</th><th>Forecast</th></tr></thead><tbody>${r.model_native.references.map(row => `<tr><td>${esc(row.forecast_date)}</td><td>${esc(row.reference_date)}</td><td>${fmt(row.reference_value)}</td><td>${fmt(row.forecast)}</td></tr>`).join('')}</tbody></table></div>` : `<p>${esc(r.model_native.limitations.join(' '))}</p>`;
    if (r.group_explanations?.length) $('references').innerHTML += `<h3>Independent group results</h3>${r.group_explanations.map(g=>
      `<details><summary>${esc(Object.values(g.key).join(' / '))} &middot; ${esc(g.model)} &middot; ${esc(g.decision?.status || g.decision || 'Unassessed')}</summary>
      <pre>${esc(JSON.stringify(g,null,2))}</pre></details>`).join('')}`;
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
