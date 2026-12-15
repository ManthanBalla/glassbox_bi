const {agentFetch}=require('../middleware/execution');
const express = require('express');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const db = require('../db');
const { authenticateToken } = require('../middleware/auth');

const router = express.Router();
const ROOT = path.join(__dirname, '..', '..');
const SERVICE = process.env.BI_AGENT_URL || 'http://127.0.0.1:8005';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const validUuid = value => typeof value === 'string' && UUID.test(value);
const validDataset = value => Number.isInteger(Number(value)) && Number(value) > 0;
const readJson = file => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (_) { return null; } };
function managedFile(record, folder) {
  const result = path.resolve(ROOT, record);
  if (!result.startsWith(path.join(ROOT, folder) + path.sep)) throw new Error('Invalid managed dataset path');
  return result;
}
async function ownedDataset(id, user) {
  const found = await db.query('SELECT * FROM uploaded_datasets WHERE id = $1 AND user_id = $2', [id, user]);
  return found.rows[0] || null;
}
async function ownedJob(id, user) {
  const found = await db.query(`SELECT bj.*, ud.storage_path, pd.file_path AS processed_path
    FROM bi_jobs bj JOIN uploaded_datasets ud ON ud.id = bj.dataset_id AND ud.user_id = bj.user_id
    LEFT JOIN processed_datasets pd ON pd.id = bj.processed_dataset_id AND pd.user_id = bj.user_id
    WHERE bj.id = $1 AND bj.user_id = $2`, [id, user]);
  return found.rows[0] || null;
}
function sourcePayload(job, user, outputId = null) {
  const source = job.source === 'processed' ? 'processed' : 'uploads';
  const processedPath = source === 'processed' && job.processed_path ? managedFile(job.processed_path, 'processed') : null;
  const businessPath = processedPath ? path.join(path.dirname(processedPath), 'business_data.csv') : null;
  const record = source === 'processed' ? (businessPath && fs.existsSync(businessPath) ? businessPath : null) : job.storage_path;
  if (!record) throw Object.assign(new Error('Detailed data missing. Select the original upload or reprocess it.'), { status: 422 });
  const evidence = outputId ? null : readJson(path.join(ROOT, 'bi', String(user), job.id, 'evidence_registry.json'));
  return { user_id: Number(user), evidence_hashes: evidence?.source_runs?.evidence_sha256 || {}, dataset_path: managedFile(record, source), source,
    dataset_id: Number(job.dataset_id), processed_dataset_id: job.processed_dataset_id || null,
    forecast_run_id: job.forecast_job_id || null, evaluation_run_id: job.evaluation_job_id || null,
    xai_run_id: job.xai_job_id || null,
    forecast_dir: job.forecast_job_id ? path.join(ROOT, 'forecasts', String(user), job.forecast_job_id) : null,
    evaluation_dir: job.evaluation_job_id ? path.join(ROOT, 'evaluations', String(user), job.evaluation_job_id) : null,
    xai_dir: job.xai_job_id ? path.join(ROOT, 'xai', String(user), job.xai_job_id) : null,
    output_dir: outputId ? path.join(ROOT, 'bi', String(user), outputId) : null,
    expected_sha256: job.dataset_sha256 || null, mode: job.mode };
}
async function callService(endpoint, payload, timeout = 30000) {
  const response = await agentFetch(`${SERVICE}/${endpoint}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    signal: AbortSignal.timeout(timeout), body: JSON.stringify(payload) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok || !body.success) {
    const error = new Error(response.status === 422 ? String(body.detail || 'Invalid analytical request') : 'BI service is unavailable');
    error.status = response.status === 422 ? 422 : 503;
    throw error;
  }
  return body.result;
}
async function event(job, user, type, request, result) {
  await db.query(`INSERT INTO bi_events (id, job_id, user_id, event_type, request_json, result_json)
    VALUES ($1, $2, $3, $4, $5, $6)`, [crypto.randomUUID(), job.id, user, type,
    JSON.stringify(request), JSON.stringify(result)]);
}

router.get('/health', authenticateToken, async (_req, res) => {
  try { const response = await agentFetch(`${SERVICE}/health`, { signal: AbortSignal.timeout(3000) });
    if (!response.ok) throw Error('unavailable');
    return res.json({ success: true, service: await response.json() });
  } catch (_) { return res.status(503).json({ success: false, message: 'BI service is unavailable.' }); }
});

router.get('/datasets', authenticateToken, async (req, res) => {
  try {
    const datasets = await db.query(`SELECT id, file_name, file_type, file_size, uploaded_at FROM uploaded_datasets
      WHERE user_id = $1 ORDER BY uploaded_at DESC`, [req.user.id]);
    return res.json({ success: true, datasets: datasets.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list datasets.' }); }
});

router.get('/options/:datasetId', authenticateToken, async (req, res) => {
  try {
    if (!validDataset(req.params.datasetId)) return res.status(400).json({ success: false, message: 'Invalid dataset ID.' });
    const dataset = await ownedDataset(Number(req.params.datasetId), req.user.id);
    if (!dataset) return res.status(404).json({ success: false, message: 'Dataset not found.' });
    const processed = await db.query(`SELECT id, date_column, target_column, frequency, created_at FROM processed_datasets
      WHERE source_dataset_id = $1 AND user_id = $2 ORDER BY created_at DESC`, [dataset.id, req.user.id]);
    const forecasts = await db.query(`SELECT fj.id, fj.processed_dataset_id, fj.winner_model, fj.horizon, fj.finished_at
      FROM forecast_jobs fj JOIN processed_datasets pd ON pd.id = fj.processed_dataset_id
      WHERE pd.source_dataset_id = $1 AND fj.user_id = $2 AND pd.user_id = $2 AND fj.status = 'completed'
      ORDER BY fj.finished_at DESC`, [dataset.id, req.user.id]);
    const evaluations = await db.query(`SELECT ej.id, ej.forecast_job_id, ej.processed_dataset_id, ej.decision, ej.reliability_score
      FROM evaluation_jobs ej JOIN processed_datasets pd ON pd.id = ej.processed_dataset_id
      WHERE pd.source_dataset_id = $1 AND ej.user_id = $2 AND pd.user_id = $2 AND ej.status = 'completed' ORDER BY ej.created_at DESC`, [dataset.id, req.user.id]);
    const xai = await db.query(`SELECT xj.id, xj.forecast_job_id, xj.evaluation_job_id, xj.processed_dataset_id
      FROM xai_jobs xj JOIN processed_datasets pd ON pd.id = xj.processed_dataset_id
      WHERE pd.source_dataset_id = $1 AND xj.user_id = $2 AND pd.user_id = $2 AND xj.status = 'completed' ORDER BY xj.created_at DESC`, [dataset.id, req.user.id]);
    const bi=await db.query("SELECT id,status FROM bi_jobs WHERE dataset_id = $1 AND user_id = $2 ORDER BY created_at DESC LIMIT 10",[dataset.id,req.user.id]);
    return res.json({ success: true, bi:bi.rows,dataset: { id: dataset.id, file_name: dataset.file_name },
      processed: processed.rows, forecasts: forecasts.rows, evaluations: evaluations.rows, xai: xai.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load dataset options.' }); }
});

router.post('/run', authenticateToken, async (req, res) => {
  try {
    const { datasetId, source = 'original', processedDatasetId = null, forecastRunId = null,
      evaluationRunId = null, xaiRunId = null, mode = 'data' } = req.body || {};
    if (!validDataset(datasetId) || !['original', 'processed'].includes(source) || !['data', 'predictive', 'full'].includes(mode) ||
        (processedDatasetId !== null && !validUuid(processedDatasetId)) ||
        [forecastRunId, evaluationRunId, xaiRunId].some(id => id !== null && !validUuid(id)) ||
        (source === 'processed' && !processedDatasetId) || (mode === 'full' && (!forecastRunId || !evaluationRunId || !xaiRunId)))
      return res.status(400).json({ success: false, message: 'Invalid BI analysis selection.' });
    const dataset = await ownedDataset(Number(datasetId), req.user.id);
    if (!dataset) return res.status(404).json({ success: false, message: 'Dataset not found.' });
    let processed = null, forecast = null, evaluation = null, xai = null;
    if (processedDatasetId) {
      const found = await db.query(`SELECT * FROM processed_datasets WHERE id = $1 AND user_id = $2 AND source_dataset_id = $3`,
        [processedDatasetId, req.user.id, dataset.id]); processed = found.rows[0] || null;
      if (!processed) return res.status(422).json({ success: false, message: 'Processed dataset does not belong to this dataset.' });
    }
    if (forecastRunId) {
      if (!processed) return res.status(422).json({ success: false, message: 'Select the processed dataset used by the forecast.' });
      const found = await db.query(`SELECT * FROM forecast_jobs WHERE id = $1 AND user_id = $2 AND processed_dataset_id = $3 AND status = 'completed'`,
        [forecastRunId, req.user.id, processed.id]); forecast = found.rows[0] || null;
      if (!forecast) return res.status(422).json({ success: false, message: 'Forecast does not match this dataset.' });
    }
    if (evaluationRunId) {
      if (!forecast) return res.status(422).json({ success: false, message: 'Select the evaluated forecast.' });
      const found = await db.query(`SELECT * FROM evaluation_jobs WHERE id = $1 AND user_id = $2 AND forecast_job_id = $3
        AND processed_dataset_id = $4 AND status = 'completed'`, [evaluationRunId, req.user.id, forecast.id, processed.id]);
      evaluation = found.rows[0] || null;
      if (!evaluation) return res.status(422).json({ success: false, message: 'Evaluation does not match this forecast.' });
    }
    if (xaiRunId) {
      if (!forecast) return res.status(422).json({ success: false, message: 'Select the explained forecast.' });
      const found = await db.query(`SELECT * FROM xai_jobs WHERE id = $1 AND user_id = $2 AND forecast_job_id = $3
        AND processed_dataset_id = $4 AND status = 'completed'`, [xaiRunId, req.user.id, forecast.id, processed.id]);
      xai = found.rows[0] || null;
      if (!xai || (evaluationRunId && xai.evaluation_job_id !== evaluationRunId))
        return res.status(422).json({ success: false, message: 'XAI run does not match this forecast and evaluation.' });
    }
    const forecastPath = source === 'processed' ? path.resolve(__dirname, '..', '..', processed.file_path) : null;
    const businessPath = forecastPath ? path.join(path.dirname(forecastPath), 'business_data.csv') : null;
    if (source === 'processed' && !fs.existsSync(businessPath)) return res.status(422).json({success:false,message:'Detailed business data is missing. Select original data or reprocess this upload.'});
    const record = source === 'processed' ? businessPath : dataset.storage_path;
    const file = managedFile(record, source === 'processed' ? 'processed' : 'uploads');
    if (!fs.existsSync(file)) return res.status(422).json({ success: false, message: 'Dataset file is missing.' });
    const id = crypto.randomUUID();
    await db.query(`INSERT INTO bi_jobs (id, user_id, dataset_id, processed_dataset_id, forecast_job_id,
      evaluation_job_id, xai_job_id, source, mode, status, config_json, methodology_version, started_at)
      VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,'queued',$10,$11,CURRENT_TIMESTAMP)`,
      [id, req.user.id, dataset.id, processed?.id || null, forecast?.id || null, evaluation?.id || null,
       xai?.id || null, source, mode, JSON.stringify({ source, mode }), 'bi-2.0']);
    const job = { id, dataset_id: dataset.id, processed_dataset_id: processed?.id || null,
      forecast_job_id: forecast?.id || null, evaluation_job_id: evaluation?.id || null, xai_job_id: xai?.id || null,
      source, mode, storage_path: dataset.storage_path, processed_path: processed?.file_path || null };
    setImmediate(async () => {
      try {
        await db.query("UPDATE bi_jobs SET status = 'running' WHERE id = $1", [id]);
        const result = await callService('analyze', sourcePayload(job, req.user.id, id), 120000);
        await db.query("UPDATE bi_jobs SET status = 'completed', dataset_sha256 = $1, finished_at = CURRENT_TIMESTAMP WHERE id = $2",
          [result.dataset_sha256, id]);
      } catch (err) {
        console.error('[BI] Analysis failed:', err);
        await db.query("UPDATE bi_jobs SET status = 'failed', error_message = $1, finished_at = CURRENT_TIMESTAMP WHERE id = $2",
          [String(err.message).slice(0, 300), id]);
      }
    });
    return res.status(202).json({ success: true, jobId: id });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not start BI analysis.' }); }
});

router.get('/jobs', authenticateToken, async (req, res) => {
  try { const found = await db.query(`SELECT id, dataset_id, source, mode, status, error_message, created_at, finished_at
    FROM bi_jobs WHERE user_id = $1 ORDER BY created_at DESC`, [req.user.id]);
    return res.json({ success: true, jobs: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list BI runs.' }); }
});
router.get('/jobs/:id', authenticateToken, async (req, res) => {
  try { if (!validUuid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid BI run ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job) return res.status(404).json({ success: false, message: 'BI run not found.' });
    return res.json({ success: true, job });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load BI run.' }); }
});
router.get('/jobs/:id/report', authenticateToken, async (req, res) => {
  try { if (!validUuid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid BI run ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed BI run not found.' });
    const report = readJson(path.join(ROOT, 'bi', String(req.user.id), job.id, 'bi_report.json'));
    if (!report) return res.status(404).json({ success: false, message: 'BI report missing.' });
    return res.json({ success: true, job, report });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load BI report.' }); }
});
router.get('/jobs/:id/download', authenticateToken, async (req, res) => {
  try { if (!validUuid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid BI run ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed BI run not found.' });
    const file = path.join(ROOT, 'bi', String(req.user.id), job.id, 'bi_report.json');
    if (!fs.existsSync(file)) return res.status(404).json({ success: false, message: 'BI report missing.' });
    return res.download(file, `bi_${job.id.slice(0, 8)}.json`);
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not download report.' }); }
});

const operations = {
  export: {fields:['plan','format']},
  explore: { fields: ['plan'] },
  column: { fields: ['column'] }, relationship: { fields: ['left', 'right'] },
  question: { fields: ['question','conversation_id'] }, scenario: { fields: ['column', 'change_percent'] },
  kpi: { fields: ['expression'] }, decision: { fields: ['criteria', 'alternatives'] },
  optimize: { fields: ['variables', 'objective', 'constraints', 'maximize'] },
  ahp: { fields: ['names', 'comparisons'] },
  topsis: { fields: ['criteria', 'alternatives'] },
  simulate: { fields: ['inputs', 'coefficients', 'simulations', 'seed'] }
};
router.post('/jobs/:id/:operation', authenticateToken, async (req, res) => {
  try {
    const operation = req.params.operation;
    if (!validUuid(req.params.id) ||  !Object.hasOwn(operations,operation)) return res.status(400).json({ success: false, message: 'Invalid BI operation.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed BI run not found.' });
    const values = Object.fromEntries(operations[operation].fields.filter(key => req.body?.[key] !== undefined).map(key => [key, req.body[key]]));
    if (JSON.stringify(values).length > 20000) return res.status(413).json({ success: false, message: 'Analytical request is too large.' });
    let context = {};
    if (operation === 'question') {
      if (values.conversation_id && !validUuid(values.conversation_id)) return res.status(400).json({success:false,message:'Invalid conversation identifier.'});
      const history = await db.query(`SELECT result_json,request_json FROM bi_events WHERE job_id = $1 AND user_id = $2 AND event_type = 'question'
        ORDER BY created_at DESC LIMIT 40`, [job.id, req.user.id]);
      history.rows=history.rows.filter(row=>{
        const input=typeof row.request_json==='string'?JSON.parse(row.request_json):row.request_json;
        return (input?.conversation_id||null)===(values.conversation_id||null);
      });
      if (history.rows.length) {
        const previous = typeof history.rows[0].result_json === 'string' ? JSON.parse(history.rows[0].result_json) : history.rows[0].result_json;
        context = previous?.context || {};
      }
    }
    const payload = ['decision', 'optimize', 'ahp', 'topsis', 'simulate'].includes(operation) ? values : { ...sourcePayload(job, req.user.id), ...values, context };
    if (['explore','column','relationship','scenario','kpi'].includes(operation)) {
      Object.assign(payload, {forecast_dir:null,evaluation_dir:null,xai_dir:null});
    }
    const result = await callService(operation, payload, 30000);
    await event(job, req.user.id, operation, values, operation==='export' ?
      {format:result.format,sha256:result.sha256,records:result.records} : result);
    return res.json({ success: true, result });
  } catch (err) { console.error(err); return res.status(err.status || 500).json({ success: false, message: err.status ? err.message : 'BI operation failed.' }); }
});
router.get('/jobs/:id/events', authenticateToken, async (req, res) => {
  try { if (!validUuid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid BI run ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job) return res.status(404).json({ success: false, message: 'BI run not found.' });
    const found = await db.query(`SELECT id, event_type, request_json, result_json, created_at FROM bi_events
      WHERE job_id = $1 AND user_id = $2 ORDER BY created_at DESC LIMIT 40`, [job.id, req.user.id]);
    return res.json({ success: true, events: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load BI events.' }); }
});
router.delete('/jobs/:id', authenticateToken, async (req, res) => {
  try {
    if (!validUuid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid BI run ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job) return res.status(404).json({ success: false, message: 'BI run not found.' });
    if (['queued', 'running'].includes(job.status)) return res.status(409).json({ success: false, message: 'Active analysis cannot be deleted.' });
    const base = path.join(ROOT, 'bi', String(req.user.id));
    const directory = path.resolve(base, job.id);
    if (!directory.startsWith(base + path.sep)) throw new Error('Invalid BI artifact path');
    await db.query('DELETE FROM bi_jobs WHERE id = $1 AND user_id = $2', [job.id, req.user.id]);
    fs.rmSync(directory, { recursive: true, force: true });
    return res.json({ success: true });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not delete BI run.' }); }
});
module.exports = router;
