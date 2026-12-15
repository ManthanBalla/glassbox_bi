const {agentFetch}=require('../middleware/execution');
const express = require('express');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const db = require('../db');
const { authenticateToken } = require('../middleware/auth');

const router = express.Router();
const ROOT = path.join(__dirname, '..', '..');
const FORECASTS = path.join(ROOT, 'forecasts');
const EVALUATIONS = path.join(ROOT, 'evaluations');
const SERVICE = process.env.EVALUATION_AGENT_URL || 'http://127.0.0.1:8003';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function validId(id) { return typeof id === 'string' && UUID.test(id); }
function readJson(file) { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (_) { return null; } }
function localFile(recordPath) {
  const absolute = path.resolve(ROOT, recordPath);
  if (!absolute.startsWith(ROOT + path.sep)) throw new Error('Invalid dataset location');
  return absolute;
}
async function ownedForecast(id, user) {
  const found = await db.query(`SELECT fj.*, pd.source_dataset_id, pd.file_path, pd.date_column,
    pd.target_column, pd.frequency, pd.readiness_score, pd.quality_score_after
    FROM forecast_jobs fj JOIN processed_datasets pd ON pd.id = fj.processed_dataset_id
    WHERE fj.id = $1 AND fj.user_id = $2 AND pd.user_id = $2`, [id, user]);
  return found.rows[0] || null;
}
async function ownedJob(id, user) {
  const found = await db.query('SELECT * FROM evaluation_jobs WHERE id = $1 AND user_id = $2', [id, user]);
  return found.rows[0] || null;
}
function settings(raw) {
  const config = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const mode = config.mode || 'standard';
  const window = config.window || 'expanding';
  const folds = config.folds == null || config.folds === '' ? null : Number(config.folds);
  const horizon = config.validation_horizon == null || config.validation_horizon === '' ? null : Number(config.validation_horizon);
  const fitBudget = config.max_model_fits == null ? null : Number(config.max_model_fits);
  if (!['standard', 'advanced'].includes(mode) || !['expanding', 'rolling'].includes(window) ||
      (folds !== null && (!Number.isInteger(folds) || folds < 2 || folds > 5)) ||
      (horizon !== null && (!Number.isInteger(horizon) || horizon < 1 || horizon > 365)) ||
      (fitBudget !== null && (!Number.isInteger(fitBudget) || fitBudget < 2 || fitBudget > 5))) {
    throw new Error('Invalid evaluation settings');
  }
  const policy = config.policy;
  const allowedPolicy = {
    acceptable_error_percent: [0, 100], minimum_baseline_improvement_percent: [-100, 100],
    maximum_bias_percent: [0, 100], maximum_stability_variation: [0, 10],
    minimum_coverage_80: [0, 100], minimum_coverage_95: [0, 100], minimum_evidence: [50, 100]
  };
  if (policy !== undefined && (mode !== 'advanced' || !policy || typeof policy !== 'object' || Array.isArray(policy) ||
      Object.entries(policy).some(([key, value]) => key === 'risk_tolerance'
        ? !['conservative', 'balanced', 'flexible'].includes(value)
        : !allowedPolicy[key] || !Number.isFinite(value) || value < allowedPolicy[key][0] || value > allowedPolicy[key][1])))
    throw new Error('Invalid business evaluation policy.');
  const weights = config.weights;
  const names = ['accuracy', 'cross_validation', 'stability', 'residuals', 'intervals', 'baseline', 'bias', 'integrity'];
  if (weights !== undefined && (mode !== 'advanced' || !weights || typeof weights !== 'object' || Array.isArray(weights) ||
      Object.keys(weights).length !== names.length || names.some(name => !Number.isFinite(weights[name]) || weights[name] < 0) ||
      Math.abs(names.reduce((sum, name) => sum + weights[name], 0) - 100) > .001)) throw new Error('Weights must contain all eight nonnegative dimensions and total 100.');
  const thresholds = config.thresholds;
  if (thresholds !== undefined && (mode !== 'advanced' || !thresholds || typeof thresholds !== 'object' ||
      !Number.isFinite(thresholds.high) || !Number.isFinite(thresholds.good) || !Number.isFinite(thresholds.moderate) ||
      thresholds.high > 100 || thresholds.moderate < 0 || thresholds.high <= thresholds.good || thresholds.good <= thresholds.moderate))
    throw new Error('Category thresholds must be descending numbers from 0 to 100.');
  return { mode, window, folds, validation_horizon: horizon,
    ...(fitBudget ? { max_model_fits: fitBudget } : {}), ...(policy ? { policy } : {}),
    ...(weights ? { weights } : {}), ...(thresholds ? { thresholds } : {}) };
}

router.get('/health', authenticateToken, async (_req, res) => {
  try {
    const response = await agentFetch(`${SERVICE}/health`, { signal: AbortSignal.timeout(3000) });
    if (!response.ok) throw new Error('unavailable');
    return res.json({ success: true, service: await response.json() });
  } catch (_) { return res.status(503).json({ success: false, message: 'Evaluation service is unavailable.' }); }
});

router.get('/forecasts', authenticateToken, async (req, res) => {
  try {
    const found = await db.query(`SELECT fj.id, fj.processed_dataset_id, fj.winner_model, fj.horizon,
      fj.finished_at, pd.source_dataset_id, pd.date_column, pd.target_column, pd.frequency,
      ud.file_name AS source_file_name
      FROM forecast_jobs fj JOIN processed_datasets pd ON pd.id = fj.processed_dataset_id
      JOIN uploaded_datasets ud ON ud.id = pd.source_dataset_id
      WHERE fj.user_id = $1 AND pd.user_id = $1 AND fj.status = 'completed'
      ORDER BY fj.finished_at DESC`, [req.user.id]);
    return res.json({ success: true, forecasts: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list forecasts.' }); }
});

router.get('/precheck/:forecastId', authenticateToken, async (req, res) => {
  try {
    if (!validId(req.params.forecastId)) return res.status(400).json({ success: false, message: 'Invalid forecast ID.' });
    const forecast = await ownedForecast(req.params.forecastId, req.user.id);
    if (!forecast || forecast.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed forecast not found.' });
    const directory = path.join(FORECASTS, String(req.user.id), forecast.id);
    const report = readJson(path.join(directory, 'report.json'));
    const source = path.join(path.dirname(localFile(forecast.file_path)), 'evaluation_source.csv');
    const holdout = path.join(directory, 'holdout_predictions.csv');
    return res.json({ success: true, eligible: Boolean(report && fs.existsSync(holdout)),
      forecast: { id: forecast.id, dataset_id: forecast.processed_dataset_id, model: forecast.winner_model,
        frequency: forecast.frequency, horizon: forecast.horizon, readiness_score: forecast.readiness_score,
        quality_score: forecast.quality_score_after },
      split: report?.split_info || null, holdout_observations: report?.holdout_observed_targets ?? null,
      original_source_available: fs.existsSync(source),
      limitations: fs.existsSync(source) ? [] : ['Original evaluation source missing; leakage-safe cross-validation may be unavailable.'] });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not inspect forecast.' }); }
});

router.post('/run', authenticateToken, async (req, res) => {
  try {
    const forecastId = req.body?.forecastRunId;
    if (!validId(forecastId)) return res.status(400).json({ success: false, message: 'Valid forecast run ID required.' });
    let config;
    try { config = settings(req.body.config); } catch (err) { return res.status(400).json({ success: false, message: err.message }); }
    const forecast = await ownedForecast(forecastId, req.user.id);
    if (!forecast || forecast.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed forecast not found.' });
    const directory = path.join(FORECASTS, String(req.user.id), forecast.id);
    if (!fs.existsSync(path.join(directory, 'report.json')) || !fs.existsSync(path.join(directory, 'holdout_predictions.csv')))
      return res.status(422).json({ success: false, message: 'Forecast handoff artifacts are missing.' });
    const active = await db.query(`SELECT id FROM evaluation_jobs WHERE forecast_job_id = $1 AND user_id = $2
      AND status IN ('queued', 'running') ORDER BY created_at DESC`, [forecast.id, req.user.id]);
    if (active.rows.length) return res.status(202).json({ success: true, jobId: active.rows[0].id, reused: true });
    const id = crypto.randomUUID();
    const outputDir = path.join(EVALUATIONS, String(req.user.id), id);
    await db.query(`INSERT INTO evaluation_jobs (id, user_id, processed_dataset_id, forecast_job_id,
      selected_model, status, config_json, methodology_version, artifact_dir, started_at)
      VALUES ($1, $2, $3, $4, $5, 'queued', $6, $7, $8, CURRENT_TIMESTAMP)`,
      [id, req.user.id, forecast.processed_dataset_id, forecast.id, forecast.winner_model,
       JSON.stringify(config), 'evaluation-3.0', outputDir]);
    setImmediate(async () => {
      try {
        await db.query("UPDATE evaluation_jobs SET status = 'running' WHERE id = $1", [id]);
        const datasetPath = localFile(forecast.file_path);
        const sourcePath = path.join(path.dirname(datasetPath), 'evaluation_source.csv');
        const preprocessingReport = readJson(path.join(path.dirname(datasetPath), 'report.json'));
        const response = await agentFetch(`${SERVICE}/evaluate`, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, signal: AbortSignal.timeout(600000),
          body: JSON.stringify({ forecast_dir: directory, output_dir: outputDir,
            forecast_run_id: forecast.id, dataset_id: forecast.processed_dataset_id,
            winner_model: forecast.winner_model,
            readiness_score: forecast.readiness_score, quality_score: forecast.quality_score_after,
            evaluation_source_path: fs.existsSync(sourcePath) ? sourcePath : null,
            preprocessing_recipe: preprocessingReport?.transformation_recipe || {}, config }) });
        if (!response.ok) throw new Error(response.status === 422 ? (await response.json()).detail : 'Evaluation service failed');
        const body = await response.json();
        if (!body.success || !body.report) throw new Error('Evaluation service returned no report');
        await db.query(`UPDATE evaluation_jobs SET status = 'completed', reliability_score = $1,
          evidence_completeness = $2, decision = $3, finished_at = CURRENT_TIMESTAMP WHERE id = $4`,
          [body.report.reliability.score, body.report.reliability.evidence_completeness, body.report.decision.status, id]);
      } catch (err) {
        console.error('[Evaluation] Job failed:', err);
        await db.query(`UPDATE evaluation_jobs SET status = 'failed', error_message = $1,
          finished_at = CURRENT_TIMESTAMP WHERE id = $2`, [String(err.message).slice(0, 300), id]);
      }
    });
    return res.status(202).json({ success: true, jobId: id });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not start evaluation.' }); }
});

router.get('/jobs', authenticateToken, async (req, res) => {
  try {
    const found = await db.query(`SELECT id, forecast_job_id, processed_dataset_id, selected_model, status,
      reliability_score, evidence_completeness, decision, error_message, started_at, finished_at, created_at
      FROM evaluation_jobs WHERE user_id = $1 ORDER BY created_at DESC`, [req.user.id]);
    return res.json({ success: true, jobs: found.rows });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not list evaluations.' }); }
});
router.get('/jobs/:id', authenticateToken, async (req, res) => {
  try {
    if (!validId(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid evaluation ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job) return res.status(404).json({ success: false, message: 'Evaluation not found.' });
    return res.json({ success: true, job });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load evaluation.' }); }
});
router.get('/jobs/:id/report', authenticateToken, async (req, res) => {
  try {
    if (!validId(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid evaluation ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed evaluation not found.' });
    const report = readJson(path.join(EVALUATIONS, String(req.user.id), job.id, 'evaluation_report.json'));
    if (!report) return res.status(404).json({ success: false, message: 'Evaluation report missing.' });
    return res.json({ success: true, job, report });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not load report.' }); }
});
router.get('/jobs/:id/download', authenticateToken, async (req, res) => {
  try {
    if (!validId(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid evaluation ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job || job.status !== 'completed') return res.status(404).json({ success: false, message: 'Completed evaluation not found.' });
    const file = path.join(EVALUATIONS, String(req.user.id), job.id, 'evaluation_report.json');
    if (!fs.existsSync(file)) return res.status(404).json({ success: false, message: 'Evaluation report missing.' });
    return res.download(file, `evaluation_${job.id.slice(0, 8)}.json`);
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not download report.' }); }
});
router.delete('/jobs/:id', authenticateToken, async (req, res) => {
  try {
    if (!validId(req.params.id)) return res.status(400).json({ success: false, message: 'Invalid evaluation ID.' });
    const job = await ownedJob(req.params.id, req.user.id);
    if (!job) return res.status(404).json({ success: false, message: 'Evaluation not found.' });
    if (['queued', 'running'].includes(job.status)) return res.status(409).json({ success: false, message: 'An active evaluation cannot be deleted.' });
    await db.query('DELETE FROM evaluation_jobs WHERE id = $1 AND user_id = $2', [job.id, req.user.id]);
    fs.rmSync(path.join(EVALUATIONS, String(req.user.id), job.id), { recursive: true, force: true });
    return res.json({ success: true });
  } catch (err) { console.error(err); return res.status(500).json({ success: false, message: 'Could not delete evaluation.' }); }
});
module.exports = router;
