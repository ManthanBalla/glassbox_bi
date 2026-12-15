document.addEventListener('DOMContentLoaded', () => {
  const base = '/api/agents/evaluation';
  const $ = id => document.getElementById(id);
  const fmt = (value, digits = 2) => value === null || value === undefined || !Number.isFinite(Number(value)) ? 'Unavailable' : Number(value).toLocaleString(undefined, { maximumFractionDigits: digits });
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const charts = {};
  let forecasts = [];
  let timer = null;
  const message = text => { $('message').textContent = text || ''; };
  function chart(id, type, labels, datasets, options = {}) {
    if (charts[id]) charts[id].destroy();
    const canvas = $(id);
    if (!canvas || typeof Chart === 'undefined' || !labels?.length) { if (canvas) canvas.parentElement.hidden = true; return; }
    canvas.parentElement.hidden = false;
    charts[id] = new Chart(canvas, { type, data: { labels, datasets }, options: { responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: 'bottom' } }, interaction: { mode: 'index', intersect: false }, ...options } });
  }
  async function auth() {
    const result = await api.get('/api/auth/me');
    if (!result.success) { location.href = '/login.html'; return false; }
    $('current-user').textContent = result.user.full_name || 'Analyst';
    return true;
  }
  async function loadForecasts() {
    const data = await api.get(`${base}/forecasts`);
    if (!data.success) throw Error(data.message || 'Could not load forecasts');
    forecasts = data.forecasts;
    const grouped = new Map();
    for (const row of forecasts) grouped.set(row.processed_dataset_id, row.source_file_name || row.processed_dataset_id);
    $('dataset-select').innerHTML = '<option value="">Select a dataset</option>' +
      [...grouped].map(([id, label]) => `<option value="${esc(id)}">${esc(label)}</option>`).join('');
    const initial = new URLSearchParams(location.search).get('forecastRunId');
    if (initial) {
      const match = forecasts.find(item => item.id === initial);
      if (match) { $('dataset-select').value = match.processed_dataset_id; selectDataset(); $('forecast-select').value = match.id; await inspect(); }
    }
    if (!forecasts.length) $('precheck').textContent = 'No completed forecasts yet. Run Forecasting Agent first.';
  }
  function selectDataset() {
    const list = forecasts.filter(row => row.processed_dataset_id === $('dataset-select').value);
    $('forecast-select').innerHTML = '<option value="">Select a completed run</option>' + list.map(row =>
      `<option value="${esc(row.id)}">${esc(row.winner_model || 'Model')} · ${esc(new Date(row.finished_at).toLocaleDateString())} · ${esc(row.id.slice(0, 8))}</option>`).join('');
    $('run-button').disabled = true;
    $('precheck').textContent = 'Select a forecast run to inspect its saved evidence.';
  }
  async function inspect() {
    const id = $('forecast-select').value;
    $('run-button').disabled = true;
    if (!id) return;
    const data = await api.get(`${base}/precheck/${encodeURIComponent(id)}`);
    if (!data.success) { message(data.message); return; }
    $('precheck').textContent = `Model: ${data.forecast.model}. Training: ${data.split?.train_start || '?'} to ${data.split?.train_end || '?'}. Holdout: ${data.split?.holdout_start || '?'} to ${data.split?.holdout_end || '?'}. Observed holdout values: ${data.holdout_observations ?? 'unknown'}. ${data.limitations.join(' ')}`;
    $('run-button').disabled = !data.eligible;
  }
  async function loadHistory() {
    const data = await api.get(`${base}/jobs`);
    if (!data.success) throw Error(data.message || 'Could not load evaluation history');
    $('history-list').innerHTML = data.jobs.length ? data.jobs.map(job =>
      `<div class="eval-history-item"><div><strong>${esc(job.selected_model || 'Evaluation')}</strong> · ${esc(job.status)} · ${esc(job.decision || 'Decision pending')}<br><small>${esc(job.id.slice(0, 8))} · ${esc(new Date(job.created_at).toLocaleString())}</small></div><div>${job.status === 'completed' ? `<button data-open="${esc(job.id)}">Open report</button>` : job.status === 'failed' ? esc(job.error_message || 'Failed') : `<button data-follow="${esc(job.id)}">View status</button>`}</div></div>`).join('') : 'No evaluations saved yet.';
  }
  async function run() {
    message('');
    $('run-button').disabled = true;
    const config = { mode: $('mode-select').value, window: $('window-select').value,
      folds: $('folds-input').value ? Number($('folds-input').value) : null,
      validation_horizon: $('horizon-input').value ? Number($('horizon-input').value) : null };
    if (config.mode === 'advanced') {
      config.policy = {
        acceptable_error_percent: Number($('error-input').value),
        minimum_baseline_improvement_percent: Number($('improvement-input').value),
        maximum_bias_percent: Number($('bias-input').value),
        maximum_stability_variation: Number($('stability-input').value),
        minimum_coverage_80: Number($('coverage80-input').value),
        minimum_coverage_95: Number($('coverage95-input').value),
        minimum_evidence: Number($('minimum-input').value), risk_tolerance: $('risk-select').value
      };
      if ($('fits-input').value) config.max_model_fits = Number($('fits-input').value);
      try {
        if ($('weights-json').value.trim()) config.weights = JSON.parse($('weights-json').value);
        if ($('thresholds-json').value.trim()) config.thresholds = JSON.parse($('thresholds-json').value);
      } catch (_) { message('Weights and thresholds must be valid JSON objects.'); $('run-button').disabled = false; return; }
    }
    const data = await api.post(`${base}/run`, { forecastRunId: $('forecast-select').value, config });
    if (!data.success) { message(data.message || 'Evaluation could not start'); $('run-button').disabled = false; return; }
    follow(data.jobId);
  }
  function follow(id) {
    if (timer) clearInterval(timer);
    $('job-status').textContent = 'Evaluation queued…';
    const poll = async () => {
      try {
        const data = await api.get(`${base}/jobs/${encodeURIComponent(id)}`);
        if (!data.success) throw Error(data.message);
        $('job-status').textContent = `Evaluation ${data.job.status}…`;
        if (data.job.status === 'completed') {
          clearInterval(timer); timer = null; $('job-status').textContent = 'Evaluation complete';
          await Promise.all([loadReport(id), loadHistory()]); $('run-button').disabled = false;
        } else if (data.job.status === 'failed') {
          clearInterval(timer); timer = null; message(data.job.error_message || 'Evaluation failed');
          $('run-button').disabled = false; await loadHistory();
        }
      } catch (err) { clearInterval(timer); timer = null; message(err.message || 'Could not load job status'); }
    };
    poll(); timer = setInterval(poll, 2000);
  }
  async function loadReport(id) {
    const data = await api.get(`${base}/jobs/${encodeURIComponent(id)}/report`);
    if (!data.success) { message(data.message || 'Report unavailable'); return; }
    const r = data.report;
    $('results').hidden = false;
    $('download-link').href = `${base}/jobs/${encodeURIComponent(id)}/download`;
    const cards = [
      ['Reliability index', fmt(r.reliability.score, 1), r.reliability.category],
      ['Decision', r.decision.status, 'Quality gate'], ['Selected model', r.selected_model, 'Saved forecast winner'],
      ['RMSE', fmt(r.raw_metrics.rmse), 'Holdout'], ['MAE', fmt(r.raw_metrics.mae), 'Holdout'],
      ['Baseline improvement', r.baseline.percent_rmse_improvement == null ? 'Unavailable' : `${fmt(r.baseline.percent_rmse_improvement, 1)}%`, 'RMSE'],
      ['Stability', r.stability.status, 'Chronological folds'],
      ['Evidence completeness', `${fmt(r.reliability.evidence_completeness, 0)}%`, 'Scoring dimensions available'] ];
    $('requirements-evidence').innerHTML = (r.decision.requirements || []).map(item => `<p><strong>${esc(item.name)}</strong>: ${esc(item.status)}; value ${fmt(item.value)}; threshold ${fmt(item.threshold)}</p>`).join('') || 'Requirements unavailable for this historical run.';
    $('simulate-button').onclick = () => {
      const limit = Number($('simulate-variation').value);
      if (!Number.isFinite(limit) || limit < 0) return;
      const rows = (r.decision.requirements || []).map(item => item.name === 'fold_variation' ? {...item, status: item.value == null ? 'unavailable' : item.value <= limit ? 'passed' : 'failed'} : item);
      const status = r.leakage.status === 'Confirmed leakage' ? 'REJECT' : !rows.length || rows.some(item => item.status === 'unavailable') || r.cross_validation.status !== 'available' ? 'INSUFFICIENT EVIDENCE' : rows.some(item => item.status === 'failed') ? 'REJECT' : 'ACCEPT WITH CAUTION';
      $('simulation-result').textContent = `Original: ${r.decision.status}. Simulated: ${status}. Original run unchanged.`;
    };
    $('overview-grid').innerHTML = cards.map(([label, value, detail]) => `<div class="eval-card"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="detail">${esc(detail)}</div></div>`).join('');
    $('metrics-body').innerHTML = Object.entries(r.metrics).map(([key, metric]) => `<tr><th title="${esc(metric.description)}">${esc(key.toUpperCase())}</th><td>${fmt(metric.value)}</td><td>${fmt(metric.baseline)}</td><td>${esc(metric.description)}. ${esc(metric.limitation)}.</td></tr>`).join('');
    $('baseline-summary').textContent = r.baseline.percent_rmse_improvement == null ? 'Comparable baseline unavailable.' :
      `Selected model RMSE ${fmt(r.raw_metrics.rmse)}; baseline RMSE ${fmt(r.baseline.baseline.rmse)}. Improvement: ${fmt(r.baseline.percent_rmse_improvement, 1)}%. Both use the same observed holdout.`;
    $('leaderboard-body').innerHTML = (r.forecast_report.leaderboard || []).map(model => `<tr><td>${esc(model.model_name)}</td><td>${esc(model.status)}</td><td>${fmt(model.rmse)}</td><td>${fmt(model.mae)}</td><td>${model.rank === 999 ? '—' : esc(model.rank)}</td></tr>`).join('') || '<tr><td colspan="5">Leaderboard unavailable.</td></tr>';
    const points = r.residuals.points || [];
    chart('accuracy-chart', 'line', points.map(p => p.date), [
      { label: 'Actual', data: points.map(p => p.actual), borderColor: '#2563eb' },
      { label: 'Predicted', data: points.map(p => p.predicted), borderColor: '#9333ea' }]);
    const cv = r.cross_validation;
    $('cv-summary').textContent = cv.status === 'available' ?
      `${cv.mode} windows · ${cv.plan?.folds ?? cv.folds?.length ?? 'unavailable'} folds · horizon ${cv.plan?.horizon ?? cv.horizon ?? 'unavailable'} · minimum training history ${cv.plan?.minimum_train ?? 'unavailable'}. Mean RMSE ${fmt(cv.mean_rmse)} · baseline on the same folds ${fmt(cv.mean_baseline_rmse)} · normalized variation ${fmt(r.stability.normalized_error_variation)} · baseline variation ${fmt(r.stability.baseline_normalized_variation)}. Stability: ${r.stability.status}. ${r.stability.reason || ''}` : cv.reason || 'Chronological validation unavailable.';
    const folds = cv.folds || [];
    $('folds-body').innerHTML = folds.map(f => `<tr><td>${esc(f.fold)}</td><td>${esc(f.train_start || f.reason || 'Unavailable')} to ${esc(f.train_end || '')}</td><td>${esc(f.validation_start || '')} to ${esc(f.validation_end || '')}</td><td>${fmt(f.metrics?.rmse)}</td><td>${fmt(f.baseline_metrics?.rmse)}</td></tr>`).join('') || '<tr><td colspan="5">No retrained folds available.</td></tr>';
    chart('fold-chart', 'bar', folds.filter(f => f.metrics).map(f => `Fold ${f.fold}`), [
      { label: 'Selected RMSE', data: folds.filter(f => f.metrics).map(f => f.metrics.rmse), backgroundColor: '#0284c7' },
      { label: 'Baseline RMSE', data: folds.filter(f => f.metrics).map(f => f.baseline_metrics.rmse), backgroundColor: '#f97316' }]);
    $('residual-summary').textContent = `${r.residuals.interpretation || r.residuals.reason || 'Unavailable'} Mean residual: ${fmt(r.residuals.mean)}; standard deviation: ${fmt(r.residuals.std)}. Large residuals: ${r.residuals.large_residual_indices?.length ?? 'unavailable'}.`;
    chart('residual-chart', 'line', points.map(p => p.date), [{ label: 'Actual − predicted', data: points.map(p => p.residual), borderColor: '#2563eb' }]);
    const histogram = r.residuals.histogram;
    chart('histogram-chart', 'bar', histogram?.counts.map((_, i) => `${fmt(histogram.edges[i])}–${fmt(histogram.edges[i+1])}`), [{ label: 'Count', data: histogram?.counts, backgroundColor: '#38bdf8' }]);
    chart('acf-chart', 'bar', r.residuals.acf?.map((_, i) => `Lag ${i}`), [{ label: 'ACF', data: r.residuals.acf, backgroundColor: '#0d9488' }]);
    chart('scatter-chart', 'scatter', points.map((_, i) => i), [{ label: 'Actual vs residual', data: points.map(p => ({x:p.actual,y:p.residual})), backgroundColor:'#0284c7' }]);
    $('residual-tests').textContent = JSON.stringify({ ljung_box: r.residuals.ljung_box, normality: r.residuals.normality, heteroscedasticity: r.residuals.heteroscedasticity, trend_slope: r.residuals.trend_slope }, null, 2);
    $('bias-summary').textContent = r.bias.status === 'available' ? `Forecast ${r.bias.direction}. Mean actual minus forecast: ${fmt(r.bias.mean_error)} (${fmt(r.bias.percentage_bias)}% of mean absolute actual). Cumulative error: ${fmt(r.bias.cumulative_error)}. Overpredictions: ${r.bias.overpredictions}; underpredictions: ${r.bias.underpredictions}. ${r.bias.business_impact}` : 'Bias unavailable.';
    $('fit-summary').textContent = `${r.fit_diagnostic.status}: ${r.fit_diagnostic.reason} Data readiness: ${fmt(r.data_quality?.readiness_score)}; quality: ${fmt(r.data_quality?.quality_score)}. Series characteristics: ${r.data_characteristics?.status || 'unavailable'}; zero fraction ${fmt(100*(r.data_characteristics?.zero_fraction ?? NaN),1)}%; negative fraction ${fmt(100*(r.data_characteristics?.negative_fraction ?? NaN),1)}%; detected seasonal period ${r.data_characteristics?.detected_seasonal_period ?? 'unavailable'}; volatility ${fmt(r.data_characteristics?.volatility)}; outlier count ${fmt(r.data_characteristics?.outlier_count,0)}; stationarity ${r.data_characteristics?.stationarity?.assessment || 'unavailable'}. ${(r.data_characteristics?.reasons || []).join(' ')}`;
    $('leakage-findings').innerHTML = `<strong>${esc(r.leakage.status)}</strong>` + r.leakage.findings.map(f => `<div class="eval-finding ${esc(f.severity)}">${esc(f.message)}</div>`).join('');
    $('interval-summary').innerHTML = ['80','95'].map(level => { const item = r.intervals[level]; return `<div class="eval-card"><div class="label">${level}% interval</div><div class="value">${item?.status === 'available' ? `${fmt(item.coverage,1)}% covered` : 'Unavailable'}</div><div class="detail">${esc(item?.reason || `Expected ${level}% · average width ${fmt(item?.average_width)} · outside ${item?.outside} · ${item?.warning || 'no calibration warning'}`)}</div></div>`; }).join('');
    const historical = r.intervals.historical_points || [];
    chart('interval-chart', 'line', historical.map(p => p.date), [
      { label: 'Actual', data: historical.map(p => p.actual), borderColor: '#2563eb' },
      { label: 'Predicted', data: historical.map(p => p.predicted), borderColor: '#9333ea' },
      { label: '80% lower', data: historical.map(p => p.lower_80), borderColor: '#94a3b8', borderDash: [4,4] },
      { label: '80% upper', data: historical.map(p => p.upper_80), borderColor: '#94a3b8', borderDash: [4,4] },
      { label: '95% lower', data: historical.map(p => p.lower_95), borderColor: '#cbd5e1', borderDash: [2,4] },
      { label: '95% upper', data: historical.map(p => p.upper_95), borderColor: '#cbd5e1', borderDash: [2,4] }]);
    $('score-summary').textContent = `Score: ${fmt(r.reliability.score,1)} / 100. Evidence completeness: ${fmt(r.reliability.evidence_completeness,0)}%. Missing: ${r.reliability.missing.join(', ') || 'none'}. Missing dimensions contribute zero points.`;
    $('score-breakdown').innerHTML = Object.entries(r.reliability.components).map(([key, item]) => `<div class="eval-breakdown-row"><strong>${esc(key.replace('_',' '))} (${fmt(item.weight,0)}%)</strong><div class="eval-bar"><span style="width:${Math.max(0,Math.min(100,item.score || 0))}%"></span></div><span>${fmt(item.contribution,1)} pts</span></div>`).join('');
    $('score-details').textContent = JSON.stringify({ methodology: r.reliability.methodology, policy: r.reliability.policy, quality_gates: r.reliability.quality_gates, components: r.reliability.components, note: r.reliability.note }, null, 2);
    $('decision-title').textContent = r.decision.status.replaceAll('_',' ');
    const list = (title, values) => values?.length ? `<h3>${esc(title)}</h3><ul>${values.map(value => `<li>${esc(value)}</li>`).join('')}</ul>` : '';
    const recommendations = (r.decision.recommendations || []).map(item => `<li><strong>${esc(item.action)}</strong><br>Reason: ${esc(item.reason)}<br>Evidence: ${esc(JSON.stringify(item.evidence))}<br>Purpose: ${esc(item.expected_purpose)}</li>`).join('');
    $('decision-details').innerHTML = list('Reasons', r.decision.reasons) + list('Strengths', r.decision.strengths) + list('Weaknesses', r.decision.weaknesses) + (recommendations ? `<h3>Recommended actions</h3><ul>${recommendations}</ul>` : '') + list('Usage limitations', r.decision.usage_limitations) + `<p>Suitable for downstream business analysis: <strong>${r.decision.downstream_suitable ? 'Yes, subject to limitations above' : 'No'}</strong></p>`;
    if (r.group_evaluations?.length) $('decision-details').innerHTML += `<h3>Independent group results</h3>${r.group_evaluations.map(g=>
      `<details><summary>${esc(Object.values(g.key).join(' / '))} &middot; ${esc(g.model)} &middot; ${esc(g.decision?.status || g.decision || 'Unassessed')}</summary>
      <pre>${esc(JSON.stringify(g,null,2))}</pre></details>`).join('')}`;
    $('results').scrollIntoView({ behavior: 'smooth' });
  }
  $('dataset-select').addEventListener('change', selectDataset);
  $('mode-select').addEventListener('change', () => { $('advanced-policy').hidden = $('mode-select').value !== 'advanced'; });
  $('forecast-select').addEventListener('change', inspect);
  $('run-button').addEventListener('click', run);
  $('history-list').addEventListener('click', event => {
    const open = event.target.closest('[data-open]'); const active = event.target.closest('[data-follow]');
    if (open) loadReport(open.dataset.open); else if (active) follow(active.dataset.follow);
  });
  (async () => { try { if (!await auth()) return; const health = await api.get(`${base}/health`);
    $('service-state').textContent = health.success ? 'Service ready' : 'Service unavailable';
    await Promise.all([loadForecasts(), loadHistory()]);
  } catch (err) { message(err.message || 'Could not load Evaluation Studio'); } })();
});
