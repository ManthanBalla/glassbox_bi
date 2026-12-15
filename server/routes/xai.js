const {agentFetch}=require('../middleware/execution');
const express = require('express');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const db = require('../db');
const { authenticateToken } = require('../middleware/auth');

const router = express.Router();
const ROOT = path.join(__dirname, '..', '..');
const SERVICE = process.env.XAI_AGENT_URL || 'http://127.0.0.1:8004';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const valid = value => typeof value === 'string' && UUID.test(value);
const readJson = file => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (_) { return null; } };

async function forecastFor(id, user) {
  const found = await db.query(`SELECT fj.*, pd.job_id AS processing_job_id, pd.file_path, pd.date_column,
    pd.target_column, pd.frequency, ud.file_name AS source_file_name
    FROM forecast_jobs fj JOIN processed_datasets pd ON pd.id = fj.processed_dataset_id
    JOIN uploaded_datasets ud ON ud.id = pd.source_dataset_id
    WHERE fj.id = $1 AND fj.user_id = $2 AND pd.user_id = $2 AND ud.user_id = $2`, [id, user]);
  return found.rows[0] || null;
}
async function evaluationFor(id, user) {
  const found = await db.query('SELECT * FROM evaluation_jobs WHERE id = $1 AND user_id = $2', [id, user]);
  return found.rows[0] || null;
}
async function jobFor(id, user) {
  const found = await db.query('SELECT * FROM xai_jobs WHERE id = $1 AND user_id = $2', [id, user]);
  return found.rows[0] || null;
}
function paths(forecast, user, evaluationId, outputId) {
  const processed = path.resolve(ROOT, forecast.file_path);
  const processedRoot = path.join(ROOT, 'processed') + path.sep;
  if (!processed.startsWith(processedRoot)) throw new Error('Invalid processed dataset location');
  return {
    forecast_dir: path.join(ROOT, 'forecasts', String(user), forecast.id),
    processed_dir: path.dirname(processed),
    model_dir: path.join(ROOT, 'models', String(user), forecast.id),
    evaluation_dir: evaluationId ? path.join(ROOT, 'evaluations', String(user), evaluationId) : null,
    output_dir: outputId ? path.join(ROOT, 'xai', String(user), outputId) : null,
  };
}
function artifactsReady(locations) {
  return ['forecast_dir', 'processed_dir', 'model_dir'].every(key => fs.existsSync(locations[key])) &&
    fs.existsSync(path.join(locations.forecast_dir, 'report.json')) &&
    fs.existsSync(path.join(locations.forecast_dir, 'forecast.csv')) &&
    fs.existsSync(path.join(locations.processed_dir, 'report.json')) &&
    fs.existsSync(path.join(locations.processed_dir, 'cleaned_data.csv')) &&
    fs.existsSync(path.join(locations.model_dir, 'metadata.json'));
}

router.get('/health', authenticateToken, async (_req, res) => {
  try {
    const reply = await agentFetch(`${SERVICE}/health`, { signal: AbortSignal.timeout(3000) });
    if (!reply.ok) throw new Error('unavailable');
    return res.json({ success: true, service: await reply.json() });
  } catch (_) { return res.status(503).json({ success: false, message: 'XAI service is unavailable.' }); }
});

router.get('/forecasts', authenticateToken, async (req, res) => {
  try {
    const found = await db.query(`SELECT fj.id, fj.processed_dataset_id, fj.winner_model, fj.horizon,
      fj.finished_at, pd.date_column, pd.target_column, pd.frequency, ud.file_name AS source_file_name
      FROM forecast_jobs fj JOIN processed_datasets pd ON pd.id = fj.processed_dataset_id
      JOIN uploaded_datasets ud ON ud.id = pd.source_dataset_id
      WHERE fj.user_id = $1 AND pd.user_id = $1 AND ud.user_id = $1 AND fj.status = 'completed'
      ORDER BY fj.finished_at DESC`, [req.user.id]);
    return res.json({ success: true, forecasts: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list forecasts.' }); }
});

router.get('/evaluations/:forecastId', authenticateToken, async (req, res) => {
  try {
    if (!valid(req.params.forecastId)) return res.status(400).json({ success: false, message: 'Invalid forecast ID.' });
    const forecast = await forecastFor(req.params.forecastId, req.user.id);
    if (!forecast) return res.status(404).json({ success: false, message: 'Forecast not found.' });
    const found = await db.query(`SELECT id, decision, reliability_score, finished_at FROM evaluation_jobs
      WHERE forecast_job_id = $1 AND processed_dataset_id = $2 AND user_id = $3 AND status = 'completed'
      ORDER BY finished_at DESC`, [forecast.id, forecast.processed_dataset_id, req.user.id]);
    return res.json({ success: true, evaluations: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list evaluations.' }); }
});

router.get('/precheck/:forecastId', authenticateToken, async (req, res) => {
  try {
    if (!valid(req.params.forecastId)) return res.status(400).json({ success: false, message: 'Invalid forecast ID.' });
    const forecast = await forecastFor(req.params.forecastId, req.user.id);
    if (!forecast || forecast.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed forecast not found.' });
    const locations = paths(forecast, req.user.id);
    const ready = artifactsReady(locations);
    return res.json({ success: true, eligible: ready,
      reasons: ready ? [] : ['Required forecast, model metadata or preprocessing artifacts are missing.'],
      methods: ['model_native', 'historical_decomposition'], model: forecast.winner_model });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not inspect forecast.' }); }
});

router.post('/run', authenticateToken, async (req, res) => {
  try {
    const { forecastRunId, evaluationRunId = null, mode = 'standard' } = req.body || {};
    if (!valid(forecastRunId) || (evaluationRunId !== null && !valid(evaluationRunId)) || !['quick', 'standard', 'advanced'].includes(mode))
      return res.status(400).json({ success: false, message: 'Invalid forecast, evaluation or mode.' });
    const forecast = await forecastFor(forecastRunId, req.user.id);
    if (!forecast || forecast.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed forecast not found.' });
    const evaluation = evaluationRunId ? await evaluationFor(evaluationRunId, req.user.id) : null;
    if (evaluationRunId && (!evaluation || evaluation.status !== 'completed' || evaluation.forecast_job_id !== forecast.id ||
        evaluation.processed_dataset_id !== forecast.processed_dataset_id || evaluation.selected_model !== forecast.winner_model))
      return res.status(422).json({ success: false, message: 'Evaluation does not match this forecast and dataset.' });
    const locations = paths(forecast, req.user.id, evaluationRunId);
    if (!artifactsReady(locations) || (evaluationRunId && !fs.existsSync(path.join(locations.evaluation_dir, 'evaluation_report.json'))))
      return res.status(422).json({ success: false, message: 'Required run artifacts are missing.' });
    const active = await db.query(`SELECT id FROM xai_jobs WHERE user_id = $1 AND forecast_job_id = $2
      AND status IN ('queued', 'running') ORDER BY created_at DESC`, [req.user.id, forecast.id]);
    if (active.rows.length) return res.status(202).json({ success: true, jobId: active.rows[0].id, reused: true });
    const id = crypto.randomUUID();
    const output = paths(forecast, req.user.id, evaluationRunId, id).output_dir;
    await db.query(`INSERT INTO xai_jobs (id, user_id, processed_dataset_id, forecast_job_id, evaluation_job_id,
      status, config_json, methodology_version, artifact_dir, started_at)
      VALUES ($1, $2, $3, $4, $5, 'queued', $6, $7, $8, CURRENT_TIMESTAMP)`,
      [id, req.user.id, forecast.processed_dataset_id, forecast.id, evaluationRunId, JSON.stringify({ mode }), 'xai-2.0', output]);
    setImmediate(async () => {
      try {
        await db.query("UPDATE xai_jobs SET status = 'running' WHERE id = $1", [id]);
        const reply = await agentFetch(`${SERVICE}/explain`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
          signal: AbortSignal.timeout(120000), body: JSON.stringify({ ...locations, output_dir: output,
            dataset_id: forecast.processed_dataset_id, processing_job_id: forecast.processing_job_id,
            forecast_run_id: forecast.id, evaluation_run_id: evaluationRunId, mode }) });
        if (!reply.ok) {
          const body = await reply.json().catch(() => ({}));
          throw new Error(reply.status === 422 ? String(body.detail || 'Invalid artifacts') : 'XAI service failed');
        }
        await db.query("UPDATE xai_jobs SET status = 'completed', finished_at = CURRENT_TIMESTAMP WHERE id = $1", [id]);
      } catch (err) {
        console.error('[XAI] Job failed:', err);
        await db.query("UPDATE xai_jobs SET status = 'failed', error_message = $1, finished_at = CURRENT_TIMESTAMP WHERE id = $2",
          [String(err.message).slice(0, 300), id]);
      }
    });
    return res.status(202).json({ success: true, jobId: id });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not start explanation.' }); }
});

router.get('/jobs', authenticateToken, async (req, res) => {
  try {
    const found = await db.query(`SELECT id, forecast_job_id, evaluation_job_id, status, error_message,
      created_at, started_at, finished_at FROM xai_jobs WHERE user_id = $1 ORDER BY created_at DESC`, [req.user.id]);
    return res.json({ success: true, jobs: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list explanations.' }); }
});
router.get('/jobs/:id', authenticateToken, async (req, res) => {
  try {
    if (!valid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid explanation ID.' });
    const job = await jobFor(req.params.id, req.user.id);
    if (!job) return res.status(404).json({ success: false, message: 'Explanation not found.' });
    return res.json({ success: true, job });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load explanation.' }); }
});
router.get('/jobs/:id/report', authenticateToken, async (req, res) => {
  try {
    if (!valid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid explanation ID.' });
    const job = await jobFor(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed explanation not found.' });
    const report = readJson(path.join(ROOT, 'xai', String(req.user.id), job.id, 'xai_report.json'));
    if (!report) return res.status(404).json({ success: false, message: 'Explanation report missing.' });
    return res.json({ success: true, job, report });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load report.' }); }
});
router.post('/jobs/:id/experiment', authenticateToken, async (req, res) => {
  try {
    if (!valid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid explanation ID.' });
    const job = await jobFor(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed explanation not found.' });
    const step = Number(req.body?.horizonStep);
    const delta = req.body?.observationDelta == null || req.body.observationDelta === '' ? null : Number(req.body.observationDelta);
    const desired = req.body?.desiredForecast == null || req.body.desiredForecast === '' ? null : Number(req.body.desiredForecast);
    if (!Number.isInteger(step) || step < 1 || (delta === null) === (desired === null) ||
        (delta !== null && !Number.isFinite(delta)) || (desired !== null && !Number.isFinite(desired)))
      return res.status(400).json({ success: false, message: 'Supply a horizon step and exactly one finite scenario value.' });
    const reportPath = path.join(ROOT, 'xai', String(req.user.id), job.id, 'xai_report.json');
    if (!fs.existsSync(reportPath)) return res.status(404).json({ success: false, message: 'Explanation report missing.' });
    const reply = await agentFetch(`${SERVICE}/experiment`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      signal: AbortSignal.timeout(10000), body: JSON.stringify({ report_path: reportPath, horizon_step: step,
        observation_delta: delta, desired_forecast: desired }) });
    const body = await reply.json().catch(() => ({}));
    if (!reply.ok) return res.status(reply.status === 422 ? 422 : 503).json({ success: false, message: body.detail || 'Scenario service unavailable.' });
    const file = path.join(ROOT, 'xai', String(req.user.id), job.id, `scenario_${crypto.randomUUID()}.json`);
    fs.writeFileSync(file, JSON.stringify({ created_at: new Date().toISOString(), ...body.result }, null, 2));
    return res.json({ success: true, result: body.result });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not run scenario.' }); }
});
router.get('/jobs/:id/download', authenticateToken, async (req, res) => {
  try {
    if (!valid(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid explanation ID.' });
    const job = await jobFor(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed explanation not found.' });
    const file = path.join(ROOT, 'xai', String(req.user.id), job.id, 'xai_report.json');
    if (!fs.existsSync(file)) return res.status(404).json({ success: false, message: 'Explanation report missing.' });
    return res.download(file, `xai_${job.id.slice(0, 8)}.json`);
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not download report.' }); }
});
module.exports = router;
