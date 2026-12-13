const assert = require('node:assert/strict');
const { test, after } = require('node:test');
const express = require('express');
const db = require('../db');
const { generateAuthToken } = require('../middleware/auth');
const router = require('../routes/evaluation');

const originalQuery = db.query;
const app = express();
app.use(express.json());
app.use('/api/agents/evaluation', router);
const server = app.listen(0);
after(() => { db.query = originalQuery; server.close(); });
const url = () => `http://127.0.0.1:${server.address().port}/api/agents/evaluation`;
const token = generateAuthToken({ id: 42, email: 'owner@example.test', full_name: 'Owner', auth_provider: 'local' });
const headers = { Authorization: `Bearer ${token}` };

test('anonymous requests are rejected', async () => {
  const response = await fetch(`${url()}/jobs`);
  assert.equal(response.status, 401);
});

test('invalid identifiers are rejected before database access', async () => {
  db.query = async () => { throw new Error('query should not run'); };
  const response = await fetch(`${url()}/precheck/not-an-id`, { headers });
  assert.equal(response.status, 400);
});

test('forecast ownership is enforced', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  const response = await fetch(`${url()}/precheck/00000000-0000-4000-8000-000000000001`, { headers });
  assert.equal(response.status, 404);
});

test('evaluation report ownership is enforced', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  const response = await fetch(`${url()}/jobs/00000000-0000-4000-8000-000000000001/report`, { headers });
  assert.equal(response.status, 404);
});

test('invalid run settings do not create a job', async () => {
  db.query = async () => { throw new Error('query should not run'); };
  const response = await fetch(`${url()}/run`, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' },
    body: JSON.stringify({ forecastRunId: '00000000-0000-4000-8000-000000000001', config: { folds: 20 } }) });
  assert.equal(response.status, 400);
});
