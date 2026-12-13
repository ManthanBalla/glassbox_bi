const assert = require('node:assert/strict');
const { test, after } = require('node:test');
const express = require('express');
const db = require('../db');
const { generateAuthToken } = require('../middleware/auth');
const router = require('../routes/xai');

const originalQuery = db.query;
const app = express();
app.use(express.json());
app.use('/api/agents/xai', router);
const server = app.listen(0);
after(() => { db.query = originalQuery; server.close(); });
const url = () => `http://127.0.0.1:${server.address().port}/api/agents/xai`;
const token = generateAuthToken({ id: 42, email: 'owner@example.test', full_name: 'Owner', auth_provider: 'local' });
const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
const forecastId = '00000000-0000-4000-8000-000000000001';
const evaluationId = '00000000-0000-4000-8000-000000000002';

test('anonymous XAI requests are rejected', async () => {
  const response = await fetch(`${url()}/jobs`);
  assert.equal(response.status, 401);
});

test('invalid forecast ID is rejected before database access', async () => {
  db.query = async () => { throw new Error('query should not run'); };
  const response = await fetch(`${url()}/precheck/invalid`, { headers });
  assert.equal(response.status, 400);
});

test('forecast ownership is enforced', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  const response = await fetch(`${url()}/precheck/${forecastId}`, { headers });
  assert.equal(response.status, 404);
});

test('explanation report ownership is enforced', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  const response = await fetch(`${url()}/jobs/${forecastId}/report`, { headers });
  assert.equal(response.status, 404);
});

test('invalid mode does not create a job', async () => {
  db.query = async () => { throw new Error('query should not run'); };
  const response = await fetch(`${url()}/run`, { method: 'POST', headers,
    body: JSON.stringify({ forecastRunId: forecastId, mode: 'unsupported' }) });
  assert.equal(response.status, 400);
});

test('evaluation from a different forecast is rejected', async () => {
  db.query = async (sql, params) => {
    assert.equal(params[1], 42);
    if (sql.includes('FROM forecast_jobs')) return { rows: [{ id: forecastId, status: 'completed',
      processed_dataset_id: '00000000-0000-4000-8000-000000000003', winner_model: 'Seasonal Naive' }] };
    if (sql.includes('FROM evaluation_jobs')) return { rows: [{ id: evaluationId, status: 'completed',
      forecast_job_id: '00000000-0000-4000-8000-000000000004',
      processed_dataset_id: '00000000-0000-4000-8000-000000000003', selected_model: 'Seasonal Naive' }] };
    throw new Error('Unexpected query');
  };
  const response = await fetch(`${url()}/run`, { method: 'POST', headers,
    body: JSON.stringify({ forecastRunId: forecastId, evaluationRunId: evaluationId }) });
  assert.equal(response.status, 422);
});
