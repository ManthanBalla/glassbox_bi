const assert = require('node:assert/strict');
const { test, after } = require('node:test');
const express = require('express');
const db = require('../db');
const { generateAuthToken } = require('../middleware/auth');
const router = require('../routes/businessIntelligence');

const originalQuery = db.query;
const app = express();
app.use(express.json());
app.use('/api/agents/bi', router);
const server = app.listen(0);
after(() => { db.query = originalQuery; server.close(); });
const url = () => `http://127.0.0.1:${server.address().port}/api/agents/bi`;
const token = generateAuthToken({ id: 42, email: 'owner@example.test', full_name: 'Owner', auth_provider: 'local' });
const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
const id = '00000000-0000-4000-8000-000000000001';

test('anonymous BI requests are rejected', async () => {
  assert.equal((await fetch(`${url()}/jobs`)).status, 401);
});

test('invalid run ID is rejected before database access', async () => {
  db.query = async () => { throw Error('Unexpected query'); };
  assert.equal((await fetch(`${url()}/jobs/invalid/report`, { headers })).status, 400);
});

test('BI report ownership is enforced', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  assert.equal((await fetch(`${url()}/jobs/${id}/report`, { headers })).status, 404);
});

test('BI data operations require owned completed run', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  assert.equal((await fetch(`${url()}/jobs/${id}/question`, { method: 'POST', headers,
    body: JSON.stringify({ question: 'How many rows?' }) })).status, 404);
});

test('invalid full-mode selection is rejected without database access', async () => {
  db.query = async () => { throw Error('Unexpected query'); };
  assert.equal((await fetch(`${url()}/run`, { method: 'POST', headers,
    body: JSON.stringify({ datasetId: 1, mode: 'full' }) })).status, 400);
});

test('deleting a BI run requires ownership', async () => {
  db.query = async (_sql, params) => { assert.equal(params[1], 42); return { rows: [] }; };
  assert.equal((await fetch(`${url()}/jobs/${id}`, { method: 'DELETE', headers })).status, 404);
});

test('exploration and history require run ownership', async () => {
  db.query = async (sql,params) => {
    assert.match(sql,/bj.user_id = \$2/);
    assert.deepEqual(params,[id,42]);
    return {rows:[]};
  };
  const job = url()+'/jobs/'+id;
  assert.equal((await fetch(job+'/explore',{method:'POST',headers,
    body:JSON.stringify({plan:{measure:'sales'},user_id:1,dataset_path:'ignored'})})).status,404);
  assert.equal((await fetch(job+'/events',{headers})).status,404);
});

test('inherited property names are invalid operations', async () => {
  db.query = async () => { throw Error('Unexpected query'); };
  assert.equal((await fetch(url()+'/jobs/'+id+'/constructor',{method:'POST',headers})).status,400);
});
