document.addEventListener('DOMContentLoaded', () => {
  const base = '/api/agents/bi';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = value => value == null || !Number.isFinite(Number(value)) ? 'Unavailable' : Number(value).toLocaleString(undefined,{maximumFractionDigits:3});
  let currentJob = null, options = null, timer = null;
  const charts = {};
  const say = text => { $('message').textContent = text || ''; };
  const jsonBlock = value => `<pre>${esc(JSON.stringify(value, null, 2))}</pre>`;
  async function init() {
    try {
      const auth = await api.get('/api/auth/me');
      if (!auth.success) { location.href = '/login.html'; return; }
      $('current-user').textContent = auth.user.full_name || 'Analyst';
      const [health, datasets] = await Promise.all([api.get(`${base}/health`), api.get(`${base}/datasets`)]);
      $('service-state').textContent = health.success ? 'Service ready' : 'Service unavailable';
      if (!datasets.success) throw Error(datasets.message);
      $('dataset-select').innerHTML = '<option value="">Select dataset</option>' + datasets.datasets.map(d => `<option value="${d.id}">${esc(d.file_name)} · ${d.id}</option>`).join('');
      if (!datasets.datasets.length) say('Upload a dataset first. Forecasting is optional for BI analysis.');
      await history();
    } catch (err) { say(err.message || 'BI Studio could not load.'); }
  }
  async function selectDataset() {
    const id = $('dataset-select').value;
    if (!id) { options = null; return; }
    try {
      const response = await api.get(`${base}/options/${encodeURIComponent(id)}`);
      if (!response.success) throw Error(response.message);
      options = response;
      $('processed-select').innerHTML = '<option value="">None</option>' + response.processed.map(x => `<option value="${esc(x.id)}">${esc(x.target_column || 'Processed')} · ${esc(x.id.slice(0,8))}</option>`).join('');
      $('forecast-select').innerHTML = '<option value="">No forecast</option>' + response.forecasts.map(x => `<option value="${esc(x.id)}" data-processed="${esc(x.processed_dataset_id)}">${esc(x.winner_model)} · ${esc(x.id.slice(0,8))}</option>`).join('');
      selectForecast();
    } catch (err) { say(err.message); }
  }
  function selectForecast() {
    const forecast = $('forecast-select').value;
    if (forecast && options) {
      const row = options.forecasts.find(x => x.id === forecast);
      if (row) $('processed-select').value = row.processed_dataset_id;
    }
    $('evaluation-select').innerHTML = '<option value="">No evaluation</option>' + (options?.evaluations || []).filter(x => x.forecast_job_id === forecast).map(x => `<option value="${esc(x.id)}">${esc(x.decision || 'Evaluated')} · ${esc(x.id.slice(0,8))}</option>`).join('');
    selectEvaluation();
  }
  function selectEvaluation() {
    const forecast = $('forecast-select').value, evaluation = $('evaluation-select').value;
    $('xai-select').innerHTML = '<option value="">No XAI run</option>' + (options?.xai || []).filter(x => x.forecast_job_id === forecast && (!evaluation || x.evaluation_job_id === evaluation)).map(x => `<option value="${esc(x.id)}">Explanation · ${esc(x.id.slice(0,8))}</option>`).join('');
  }
  async function run() {
    say(''); $('run-button').disabled = true;
    try {
      const payload = { datasetId: Number($('dataset-select').value), source: $('source-select').value,
        processedDatasetId: $('processed-select').value || null, forecastRunId: $('forecast-select').value || null,
        evaluationRunId: $('evaluation-select').value || null, xaiRunId: $('xai-select').value || null,
        mode: $('mode-select').value };
      const response = await api.post(`${base}/run`, payload);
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
        $('job-status').textContent = `Analysis ${response.job.status}`;
        if (response.job.status === 'completed') { clearInterval(timer); timer = null; $('run-button').disabled = false; await open(id); await history(); }
        if (response.job.status === 'failed') { clearInterval(timer); timer = null; $('run-button').disabled = false; say(response.job.error_message || 'Analysis failed.'); await history(); }
      } catch (err) { clearInterval(timer); timer = null; $('run-button').disabled = false; say(err.message); }
    };
    timer = setInterval(check, 1500); check();
  }
  async function history() {
    const response = await api.get(`${base}/jobs`);
    if (!response.success) throw Error(response.message);
    $('history-list').innerHTML = response.jobs.length ? response.jobs.map(job => `<div class="eval-history-item"><div><strong>${esc(job.mode)}</strong> · ${esc(job.status)} · dataset ${job.dataset_id}<br><small>${esc(job.id.slice(0,8))} · ${esc(new Date(job.created_at).toLocaleString())}</small></div><div>${job.status === 'completed' ? `<button data-open="${esc(job.id)}">Open</button>` : job.status === 'failed' ? esc(job.error_message || 'Failed') : `<button data-watch="${esc(job.id)}">View status</button>`} ${['completed','failed'].includes(job.status) ? `<button data-delete="${esc(job.id)}">Delete</button>` : ''}</div></div>`).join('') : 'No BI analyses saved yet.';
  }
  async function open(id) {
    try {
      const response = await api.get(`${base}/jobs/${encodeURIComponent(id)}/report`);
      if (!response.success) throw Error(response.message);
      currentJob = id;
      render(response.report);
      $('download-link').href = `${base}/jobs/${encodeURIComponent(id)}/download`;
      $('results').hidden = false;
      await events();
      $('results').scrollIntoView({behavior:'smooth'});
    } catch (err) { say(err.message); }
  }
  function render(report) {
    $('executive-summary').textContent = report.executive_summary?.observed || '';
    $('kpi-cards').innerHTML = report.kpis.map(k => `<div class="bi-card"><small>${esc(k.name)}</small><strong>${fmt(k.value)}</strong><div class="bi-note">${esc(k.formula)}</div></div>`).join('');
    $('insights').innerHTML = report.insights.length ? report.insights.map(i => `<div class="bi-card"><strong>${esc(i.title)}</strong><p>${esc(i.statement)}</p><small>${esc(i.limitation)}</small></div>`).join('') : '<p>No findings crossed the current evidence thresholds.</p>';
    const p = report.predictive;
    $('predictive').innerHTML = `<div class="bi-card"><strong>Predictive evidence: ${esc(p.status)}</strong><p>${esc(p.decision || p.limitation || 'No forecast selected.')}</p>${p.points?.length ? `<p>${p.points.length} saved future points are eligible for display.</p>` : ''}<ul>${(p.reasons || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul></div>`;
    $('xai-summary').innerHTML = report.xai.status === 'selected' ? `<div class="bi-card"><strong>XAI evidence: ${esc(report.xai.model)}</strong><p>Explanation quality: ${esc(report.xai.quality?.status || 'unavailable')}</p><ul>${(report.xai.limitations || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : '';
    if (p.points?.length && typeof Chart !== 'undefined') {
      chart('forecast-chart',{type:'line',data:{labels:p.points.map(row => row.date),datasets:[
        {label:'Saved forecast',data:p.points.map(row => row.forecast),borderColor:'#0d9488',tension:0.2},
        {label:'Lower 80%',data:p.points.map(row => row.lower_80),borderColor:'#94a3b8',borderDash:[5,5],pointRadius:0},
        {label:'Upper 80%',data:p.points.map(row => row.upper_80),borderColor:'#94a3b8',borderDash:[5,5],pointRadius:0}]},
        options:{responsive:true,maintainAspectRatio:false,plugins:{title:{display:true,text:'Eligible saved forecast and 80% intervals'}}}});
    } else chart('forecast-chart',null);
    $('dictionary').innerHTML = report.dictionary.map(c => `<tr><td>${esc(c.name)}</td><td>${esc(c.semantic_type)}</td><td>${esc(c.role)} (tentative)</td><td>${c.missing}</td><td>${c.unique}</td></tr>`).join('');
    $('preview').innerHTML = `<table><thead><tr>${report.columns.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${report.preview.map(row => `<tr>${report.columns.map(c => `<td>${esc(row[c])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    const selectors = ['column-select','left-select','right-select','scenario-column'];
    for (const id of selectors) {
      const columns = id === 'scenario-column' ? report.dictionary.filter(c => c.semantic_type === 'numeric') : report.dictionary;
      $(id).innerHTML = columns.map(c => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join('');
    }
    if (report.columns.length > 1) $('right-select').selectedIndex = 1;
    for (const id of ['column-result','relationship-result','kpi-result','scenario-result','decision-result','ahp-result','topsis-result','simulate-result','optimize-result']) $(id).innerHTML = '';
  }
  async function operation(name, payload, resultId) {
    if (!currentJob) return;
    $(resultId).textContent = 'Calculating…';
    try {
      const response = await api.post(`${base}/jobs/${encodeURIComponent(currentJob)}/${name}`, payload);
      if (!response.success) throw Error(response.message);
      $(resultId).innerHTML = jsonBlock(response.result);
      if (name === 'column') drawColumn(response.result);
      if (name === 'relationship') drawRelationship(response.result);
      await events();
      return response.result;
    } catch (err) { $(resultId).textContent = err.message; }
  }
  function chart(id, config) {
    const wrap = $(`${id}-wrap`);
    if (charts[id]) { charts[id].destroy(); delete charts[id]; }
    if (!config || typeof Chart === 'undefined') { wrap.hidden = true; return; }
    wrap.hidden = false;
    charts[id] = new Chart($(id), config);
  }
  function drawColumn(result) {
    const spec = result.chart;
    if (!spec) { chart('column-chart', null); return; }
    const labels = spec.labels || spec.bin_edges?.slice(0,-1).map((edge,index) => `${fmt(edge)}–${fmt(spec.bin_edges[index+1])}`) || [];
    chart('column-chart', {type:'bar',data:{labels,datasets:[{label:spec.title,data:spec.values,backgroundColor:'#0d9488'}]},
      options:{responsive:true,maintainAspectRatio:false,plugins:{title:{display:true,text:spec.title},tooltip:{enabled:true}}}});
  }
  function drawRelationship(result) {
    const spec = result.chart;
    if (spec?.type === 'line' && spec.labels?.length) {
      chart('relationship-chart',{type:'line',data:{labels:spec.labels,datasets:[{label:'Observed monthly mean',data:spec.values,borderColor:'#0d9488'}]},
        options:{responsive:true,maintainAspectRatio:false,plugins:{title:{display:true,text:spec.purpose}}}});
      return;
    }
    if (!spec?.points?.length) { chart('relationship-chart', null); return; }
    chart('relationship-chart', {type:'scatter',data:{datasets:[{label:`${spec.x} vs ${spec.y}`,
      data:spec.points.map(row => ({x:Number(row[spec.x]),y:Number(row[spec.y])})),backgroundColor:'#0284c7'}]},
      options:{responsive:true,maintainAspectRatio:false,scales:{x:{title:{display:true,text:spec.x}},y:{title:{display:true,text:spec.y}}}}});
  }
  async function ask() {
    const text = $('question-input').value.trim();
    if (!text) return;
    const response = await operation('question', {question:text}, 'conversation');
    if (response) {
      $('conversation').innerHTML = `<div class="bi-message question">${esc(text)}</div><div class="bi-message answer">${esc(response.answer)}<details><summary>Calculation and evidence</summary>${jsonBlock({plan:response.plan,evidence:response.evidence,limitations:response.limitations})}</details></div>`;
      $('question-input').value = '';
    }
  }
  async function events() {
    if (!currentJob) return;
    const response = await api.get(`${base}/jobs/${encodeURIComponent(currentJob)}/events`);
    if (!response.success) return;
    $('events-list').innerHTML = response.events.length ? response.events.map(e => `<details><summary>${esc(e.event_type)} · ${esc(new Date(e.created_at).toLocaleString())}</summary>${jsonBlock({request:typeof e.request_json==='string'?JSON.parse(e.request_json):e.request_json,result:typeof e.result_json==='string'?JSON.parse(e.result_json):e.result_json})}</details>`).join('') : '<p>No on-demand calculations yet.</p>';
  }
  $('dataset-select').addEventListener('change', selectDataset);
  $('forecast-select').addEventListener('change', selectForecast);
  $('evaluation-select').addEventListener('change', selectEvaluation);
  $('run-button').addEventListener('click', run);
  $('history-list').addEventListener('click', async event => { const id = event.target.dataset.open || event.target.dataset.watch; if (event.target.dataset.open) open(id); else if (id) watch(id);
    const removeId = event.target.dataset.delete;
    if (removeId && window.confirm('Delete this saved BI analysis and its report?')) {
      const response = await api.delete(`${base}/jobs/${encodeURIComponent(removeId)}`);
      if (!response.success) say(response.message); else { if (currentJob === removeId) { currentJob = null; $('results').hidden = true; } await history(); }
    }
  });
  $('column-button').addEventListener('click', () => operation('column',{column:$('column-select').value},'column-result'));
  $('relationship-button').addEventListener('click', () => operation('relationship',{left:$('left-select').value,right:$('right-select').value},'relationship-result'));
  $('question-button').addEventListener('click', ask);
  $('question-input').addEventListener('keydown', event => { if (event.key === 'Enter') ask(); });
  $('kpi-button').addEventListener('click', () => operation('kpi',{expression:$('kpi-expression').value},'kpi-result'));
  $('scenario-button').addEventListener('click', () => operation('scenario',{column:$('scenario-column').value,change_percent:Number($('scenario-percent').value)},'scenario-result'));
  $('decision-button').addEventListener('click', () => { try { operation('decision',{criteria:JSON.parse($('criteria-input').value),alternatives:JSON.parse($('alternatives-input').value)},'decision-result'); } catch (err) { $('decision-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('ahp-button').addEventListener('click', () => { try { operation('ahp',JSON.parse($('ahp-input').value),'ahp-result'); } catch (err) { $('ahp-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('topsis-button').addEventListener('click', () => { try { operation('topsis',{criteria:JSON.parse($('criteria-input').value),alternatives:JSON.parse($('alternatives-input').value)},'topsis-result'); } catch (err) { $('topsis-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('simulate-button').addEventListener('click', () => { try { operation('simulate',JSON.parse($('simulate-input').value),'simulate-result'); } catch (err) { $('simulate-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('optimize-button').addEventListener('click', () => { try { operation('optimize',JSON.parse($('optimize-input').value),'optimize-result'); } catch (err) { $('optimize-result').textContent = `Invalid JSON: ${err.message}`; } });
  init();
});
