/** Real HTTP smoke test using an isolated SQLite file and separate service ports. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const { spawn } = require('node:child_process');

const root = path.resolve(__dirname, '..', '..');
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'glassbox-sqlite-workflow-'));
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const output = [];
const created = {};
let runner;

async function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)); });
  });
}
function delay(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function safeRemove(directory, filename) {
  if (!filename) return;
  const base = path.resolve(root, directory);
  const target = path.resolve(base, filename);
  if (!target.startsWith(base + path.sep)) throw new Error('Unsafe test cleanup target');
  fs.rmSync(target, { recursive: true, force: true });
}
async function waitFor(url, seconds = 35) {
  for (let i = 0; i < seconds * 2; i++) {
    try { const response = await fetch(url); if (response.ok) return; } catch (_) {}
    await delay(500);
  }
  throw new Error(`Service did not become ready: ${url}`);
}
async function request(base, endpoint, options = {}) {
  const response = await fetch(base + endpoint, options);
  const type = response.headers.get('content-type') || '';
  const body = type.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok || (typeof body === 'object' && body.success === false)) {
    throw new Error(`${endpoint} returned ${response.status}: ${JSON.stringify(body).slice(0, 500)}`);
  }
  return { status: response.status, body, headers: response.headers };
}
async function poll(base, endpoint, headers, seconds = 100) {
  const pollStart=Date.now();
  for (let i = 0; i < seconds; i++) {
    const { body } = await request(base, endpoint, { headers });
    if (body.job.status === 'completed') {
      console.log(endpoint.split('/')[3],'poll interval including sleeps ms',Date.now()-pollStart);
      return body.job;
    }
    if (body.job.status === 'failed') throw new Error(`${endpoint}: ${body.job.error_message}`);
    await delay(1000);
  }
  throw new Error(`Timed out waiting for ${endpoint}`);
}

async function main() {
  assert.ok(fs.existsSync(python), 'Project virtual environment is required for this smoke test');
  const [nodePort, preprocessingPort, forecastingPort, evaluationPort, xaiPort, biPort] = await Promise.all([freePort(), freePort(), freePort(), freePort(), freePort(), freePort()]);
  const base = `http://127.0.0.1:${nodePort}`;
  const env = { ...process.env, DB_TYPE: 'sqlite', SQLITE_DB_PATH: path.join(temporary, 'test.db'),
    PORT: String(nodePort), AGENT_PORT: String(preprocessingPort), FORECASTING_PORT: String(forecastingPort),
    EVALUATION_PORT: String(evaluationPort), XAI_PORT: String(xaiPort), BI_PORT: String(biPort), AGENT_SERVICE_URL: `http://127.0.0.1:${preprocessingPort}`,
    FORECASTING_AGENT_URL: `http://127.0.0.1:${forecastingPort}`,
    EVALUATION_AGENT_URL: `http://127.0.0.1:${evaluationPort}`,
    XAI_AGENT_URL: `http://127.0.0.1:${xaiPort}`, BI_AGENT_URL: `http://127.0.0.1:${biPort}`, PYTHON_BIN: python };
  runner = spawn(process.execPath, ['server/scripts/startAll.js'], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe', 'ipc'], windowsHide: true });
  for (const stream of [runner.stdout, runner.stderr]) stream.on('data', chunk => { output.push(chunk.toString()); if (output.length > 250) output.shift(); });
  await Promise.all([waitFor(`${base}/api/health`), waitFor(`${env.AGENT_SERVICE_URL}/health`),
    waitFor(`${env.FORECASTING_AGENT_URL}/health`), waitFor(`${env.EVALUATION_AGENT_URL}/health`),
    waitFor(`${env.XAI_AGENT_URL}/health`), waitFor(`${env.BI_AGENT_URL}/health`)]);
  console.log('PASS: all six services started');

  const csrf = await request(base, '/api/csrf-token');
  const csrfToken = csrf.body.csrfToken;
  const cookie = `XSRF-TOKEN=${csrfToken}`;
  const postHeaders = { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken, Cookie: cookie };
  const password = 'WorkflowPassword123!';
  const email = `workflow-${Date.now()}@example.test`;
  await request(base, '/api/auth/register', { method: 'POST', headers: postHeaders,
    body: JSON.stringify({ full_name: 'Workflow Test', email, password, confirm_password: password }) });
  const login = await request(base, '/api/auth/login', { method: 'POST', headers: postHeaders, body: JSON.stringify({ email, password }) });
  const auth = { Authorization: `Bearer ${login.body.token}`, Cookie: cookie };
  const authPost = { ...auth, 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken };
  created.user = login.body.user.id;
  console.log('PASS: register and login');

  const file = fs.readFileSync(path.join(root, 'samples', 'monthly_sales_trend_seasonal.csv'));
  const form = new FormData();
  const [columns,...rows]=file.toString().trim().split(/\r?\n/);
  const grouped=[columns+',region',...rows.flatMap(line=>{
    const [date,sales,spend]=line.split(',');
    return [line+',North',[date,Number(sales)*2,spend,'South'].join(',')];
  })].join('\n');
  form.append('dataset', new Blob([grouped], { type: 'text/csv' }), 'monthly_sales_trend_seasonal.csv');
  const upload = await request(base, '/api/datasets/upload', { method: 'POST', headers: { ...auth, 'X-CSRF-Token': csrfToken }, body: form });
  created.upload = upload.body.dataset.storage_path;
  const datasetId = upload.body.dataset.id;
  console.log('PASS: upload dataset');

  const preprocessingRun = await request(base, '/api/agents/preprocessing/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ datasetId, config: { date_column: 'date', target_column: 'sales', frequency: 'MS',
      duplicate_aggregation: 'sum', outlier_action: 'flag', missing_threshold: 60 } }) });
  created.processing = preprocessingRun.body.jobId;
  await poll(base, `/api/agents/preprocessing/jobs/${created.processing}`, auth);
  const processed = await request(base, '/api/agents/forecasting/datasets', { headers: auth });
  const dataset = processed.body.datasets.find(item => item.source_dataset_id === datasetId);
  assert.ok(dataset?.id, 'Processed dataset should be available for forecasting');
  console.log('PASS: preprocess and persist dataset');

  const forecast = await request(base, '/api/agents/forecasting/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ processedDatasetId: dataset.id, config: { horizon: 3, models: ['Seasonal Naive'], groups:{dimensions:['region'],budget:2},
      metric: 'rmse', holdoutPercent: .20 } }) });
  created.forecast = forecast.body.jobId;
  await poll(base, `/api/agents/forecasting/jobs/${created.forecast}`, auth);
  console.log('PASS: forecast and persist artifacts');

  const list = await request(base, '/api/agents/evaluation/forecasts', { headers: auth });
  assert.ok(list.body.forecasts.some(item => item.id === created.forecast));
  const precheck = await request(base, `/api/agents/evaluation/precheck/${created.forecast}`, { headers: auth });
  assert.equal(precheck.body.eligible, true);
  const evaluation = await request(base, '/api/agents/evaluation/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ forecastRunId: created.forecast, config: { folds: 3, validation_horizon: 3 } }) });
  created.evaluation = evaluation.body.jobId;
  await poll(base, `/api/agents/evaluation/jobs/${created.evaluation}`, auth);
  const report = await request(base, `/api/agents/evaluation/jobs/${created.evaluation}/report`, { headers: auth });
  assert.equal(report.body.report.raw_metrics.count > 0, true);
  const [north,south]=report.body.report.group_evaluations;
  assert.equal(north.key.region,'North');
  assert.equal(south.key.region,'South');
  assert.equal(north.validation.horizon,3);
  assert.ok(Math.abs(north.metrics.rmse*2-south.metrics.rmse)<0.001);
  assert.equal(report.body.report.cross_validation.status, 'available');
  assert.equal(report.body.report.cross_validation.plan.horizon, 3);
  assert.ok(report.body.report.cross_validation.plan.folds >= 2);
  const download = await request(base, `/api/agents/evaluation/jobs/${created.evaluation}/download`, { headers: auth });
  assert.equal(download.body.version, 'evaluation-3.0');
  const advanced = await request(base, '/api/agents/evaluation/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ forecastRunId: created.forecast, config: { mode: 'advanced', folds: 2,
      validation_horizon: 2, max_model_fits: 2, policy: { acceptable_error_percent: 30,
        risk_tolerance: 'conservative' } } }) });
  created.advancedEvaluation = advanced.body.jobId;
  await poll(base, `/api/agents/evaluation/jobs/${created.advancedEvaluation}`, auth);
  const advancedReport = await request(base, `/api/agents/evaluation/jobs/${created.advancedEvaluation}/report`, { headers: auth });
  assert.equal(advancedReport.body.report.reliability.policy.acceptable_error_percent, 30);
  assert.equal(advancedReport.body.report.cross_validation.plan.horizon, 2);
  assert.equal(advancedReport.body.report.cross_validation.plan.folds, 2);
  console.log('PASS: evaluate, persist, reopen, and download report');

  const xaiPrecheck = await request(base, `/api/agents/xai/precheck/${created.forecast}`, { headers: auth });
  assert.equal(xaiPrecheck.body.eligible, true);
  const xai = await request(base, '/api/agents/xai/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ forecastRunId: created.forecast, evaluationRunId: created.evaluation, mode: 'standard' }) });
  created.xai = xai.body.jobId;
  await poll(base, `/api/agents/xai/jobs/${created.xai}`, auth);
  const xaiReport = await request(base, `/api/agents/xai/jobs/${created.xai}/report`, { headers: auth });
  assert.equal(xaiReport.body.report.model, 'Seasonal Naive');
  assert.equal(xaiReport.body.report.evaluation_run_id, created.evaluation);
  assert.equal(xaiReport.body.report.model_native.reproduction.passed, true);
  assert.equal(xaiReport.body.report.quality.score, null);
  const [first,secondGroup]=xaiReport.body.report.group_explanations;
  assert.equal(first.decision,north.decision.status);
  assert.equal(secondGroup.decision,south.decision.status);
  assert.equal(first.quality.status,'verified_reconstruction');
  assert.equal(first.local[0].forecast*2,secondGroup.local[0].forecast);
  console.log('PASS: group validation and attribution follow independently fitted models');
  const scenario = await request(base, `/api/agents/xai/jobs/${created.xai}/experiment`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ horizonStep: 1, observationDelta: 5 }) });
  assert.equal(scenario.body.result.forecast_change, 5);
  const xaiDownload = await request(base, `/api/agents/xai/jobs/${created.xai}/download`, { headers: auth });
  assert.equal(xaiDownload.body.contract_version, 2);
  console.log('PASS: explain, persist, reopen, experiment, and download XAI report');

  const biData = await request(base, '/api/agents/bi/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ datasetId, source: 'original', mode: 'data' }) });
  created.biData = biData.body.jobId;
  await poll(base, `/api/agents/bi/jobs/${created.biData}`, auth);
  const dataReport = await request(base, `/api/agents/bi/jobs/${created.biData}/report`, { headers: auth });
  assert.ok(dataReport.body.report.row_count > 0);
  assert.equal(dataReport.body.report.predictive.status, 'not_selected');
  const question = await request(base, `/api/agents/bi/jobs/${created.biData}/question`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ question: 'How many rows?' }) });
  assert.equal(question.body.result.evidence.value, dataReport.body.report.row_count);
  const column = await request(base, `/api/agents/bi/jobs/${created.biData}/column`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ column: 'sales' }) });
  assert.ok(column.body.result.statistics.mean != null);
  const temporal = await request(base, `/api/agents/bi/jobs/${created.biData}/relationship`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ left: 'date', right: 'sales' }) });
  assert.equal(temporal.body.result.method, 'observed_monthly_mean');
  const scenarioResult = await request(base, `/api/agents/bi/jobs/${created.biData}/scenario`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ column: 'sales', change_percent: 10 }) });
  assert.ok(scenarioResult.body.result.scenario_total > scenarioResult.body.result.baseline_total);
  console.log('PASS: standalone BI data analytics, question, column and scenario');

  const biFull = await request(base, '/api/agents/bi/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ datasetId, source: 'processed', processedDatasetId: dataset.id,
      forecastRunId: created.forecast, evaluationRunId: created.evaluation, xaiRunId: created.xai, mode: 'full' }) });
  created.biFull = biFull.body.jobId;
  await poll(base, `/api/agents/bi/jobs/${created.biFull}`, auth);
  const fullReport = await request(base, `/api/agents/bi/jobs/${created.biFull}/report`, { headers: auth });
  assert.equal(fullReport.body.report.xai.status, 'selected');
  const segments=fullReport.body.report.predictive.groups;
  assert.equal(segments.length,2);
  assert.equal(segments[0].decision,north.decision.status);
  for(const group of segments) assert.equal(group.points.length,group.usable?3:0);
  assert.equal(fullReport.body.report.ids.forecast_run_id, created.forecast);
  const reliability = await request(base, `/api/agents/bi/jobs/${created.biFull}/question`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ question: 'How reliable is the forecast?' }) });
  assert.equal(reliability.body.result.evidence_class, 'evaluation_report');
  const decision = await request(base, `/api/agents/bi/jobs/${created.biFull}/decision`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ criteria: [{ name: 'quality', weight: 1, direction: 'benefit' }],
      alternatives: [{ name: 'A', values: { quality: 5 } }, { name: 'B', values: { quality: 8 } }] }) });
  assert.equal(decision.body.result.ranking[0].name, 'B');
  const ahp = await request(base, `/api/agents/bi/jobs/${created.biFull}/ahp`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ names: ['quality', 'cost'], comparisons: [[1, 2], [.5, 1]] }) });
  assert.equal(ahp.body.result.status, 'consistent');
  const simulation = await request(base, `/api/agents/bi/jobs/${created.biFull}/simulate`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ inputs: [{ name: 'measure', distribution: 'uniform', low: 2, high: 2 }],
      coefficients: [3], simulations: 100, seed: 1 }) });
  assert.equal(simulation.body.result.mean, 6);
  const downloadBi = await request(base, `/api/agents/bi/jobs/${created.biFull}/download`, { headers: auth });
  assert.equal(downloadBi.body.contract_version, 2);
  console.log('PASS: full BI handoff, evaluation question, decision comparison and report download');

  const tabular = new FormData();
  tabular.append('dataset', new Blob(['region,measure,cost\nA,10,3\nB,5,2\nA,-2,1\nB,0,0\n'], { type: 'text/csv' }), 'no_date.csv');
  const tabularUpload = await request(base, '/api/datasets/upload', { method: 'POST',
    headers: { ...auth, 'X-CSRF-Token': csrfToken }, body: tabular });
  created.uploadNoDate = tabularUpload.body.dataset.storage_path;
  const tabularRun = await request(base, '/api/agents/bi/run', { method: 'POST', headers: authPost,
    body: JSON.stringify({ datasetId: tabularUpload.body.dataset.id, source: 'original', mode: 'data' }) });
  created.biNoDate = tabularRun.body.jobId;
  await poll(base, `/api/agents/bi/jobs/${created.biNoDate}`, auth);
  const tabularReport = await request(base, `/api/agents/bi/jobs/${created.biNoDate}/report`, { headers: auth });
  assert.equal(tabularReport.body.report.row_count, 4);
  assert.equal(tabularReport.body.report.dictionary.some(column => column.semantic_type === 'datetime'), false);
  const tabularAnswer = await request(base, `/api/agents/bi/jobs/${created.biNoDate}/question`, { method: 'POST', headers: authPost,
    body: JSON.stringify({ question: 'What is the total measure?' }) });
  assert.equal(tabularAnswer.body.result.evidence.value, 13);
  const selection = await request(base, '/api/agents/bi/jobs/'+created.biNoDate+'/explore', {
    method:'POST',headers:authPost,body:JSON.stringify({plan:{measure:'measure',dimensions:['region'],filters:{region:['A']}}})});
  assert.equal(selection.body.result.total,8);
  assert.equal(selection.body.result.records,2);
  assert.equal(selection.body.result.source_sha256,tabularReport.body.report.dataset_sha256);
  console.log('PASS: non-time-series tabular dataset analyzed without forecasting');

  const otherEmail='other-'+Date.now()+'@example.test';
  await request(base,'/api/auth/register',{method:'POST',headers:postHeaders,body:JSON.stringify({full_name:'Second User',email:otherEmail,password,confirm_password:password})});
  const other=await request(base,'/api/auth/login',{method:'POST',headers:postHeaders,body:JSON.stringify({email:otherEmail,password})});
  const second={...authPost,Authorization:'Bearer '+other.body.token};
  for(const endpoint of ['report','download','events','export']){
    const resp=await fetch(base+'/api/agents/bi/jobs/'+created.biData+'/'+endpoint,{headers:second,...(endpoint==='export'?{method:'POST',body:'{}'}:{})});
    assert.equal(resp.status,404);
  }
  console.log('PASS: second account denied BI report, export, download and events');
  if(process.env.GB_BROWSER==='1') await require('./browser-workflow')(base,email,password,created);

  const deletion = await request(base, `/api/agents/bi/jobs/${created.biNoDate}`, { method: 'DELETE', headers: authPost });
  assert.equal(deletion.body.success, true);
  assert.equal((await fetch(`${base}/api/agents/bi/jobs/${created.biNoDate}/report`, { headers: auth })).status, 404);
  console.log('PASS: owned BI run deletion');
}

main().catch(error => { console.error('FAIL:', error.message); console.error(output.join('').slice(-6000)); process.exitCode = 1; })
  .finally(async () => {
    if (runner && runner.exitCode === null) { if (runner.connected) runner.send('shutdown'); else runner.kill('SIGTERM'); await Promise.race([new Promise(resolve => runner.once('exit', resolve)), delay(5000)]); }
    try {
      if (created.browserUpload) safeRemove('uploads',created.browserUpload.replace(/^uploads[\\/]/,''));
      if (created.upload) safeRemove('uploads', created.upload.replace(/^uploads[\\/]/, ''));
      if (created.uploadNoDate) safeRemove('uploads', created.uploadNoDate.replace(/^uploads[\\/]/, ''));
      if (created.user && created.processing) safeRemove('processed', `user_${created.user}/${created.processing}`);
      if (created.user && created.forecast) { safeRemove('forecasts', `${created.user}/${created.forecast}`); safeRemove('models', `${created.user}/${created.forecast}`); }
      if (created.user && created.evaluation) safeRemove('evaluations', `${created.user}/${created.evaluation}`);
      if (created.user && created.advancedEvaluation) safeRemove('evaluations', `${created.user}/${created.advancedEvaluation}`);
      if (created.user && created.browserXai) safeRemove('xai', `${created.user}/${created.browserXai}`);
      if (created.user && created.xai) safeRemove('xai', `${created.user}/${created.xai}`);
      if (created.user && created.biData) safeRemove('bi', `${created.user}/${created.biData}`);
      if (created.user && created.biFull) safeRemove('bi', `${created.user}/${created.biFull}`);
      if (created.user && created.biNoDate) safeRemove('bi', `${created.user}/${created.biNoDate}`);
      fs.rmSync(temporary, { recursive: true, force: true });
    } catch (error) { console.error('Test cleanup warning:', error.message); }
  });
