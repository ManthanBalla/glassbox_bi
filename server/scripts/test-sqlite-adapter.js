const assert = require('node:assert/strict');
const { test, before } = require('node:test');
process.env.DB_TYPE = 'sqlite';
const db = require('../db');

before(async () => { await db.initializeDatabase(); });

test('reused numbered parameter binds once in SQLite', async () => {
  const result = await db.query('SELECT $1 AS first, $1 AS second', [17]);
  assert.deepEqual(result.rows[0], { first: 17, second: 17 });
});

test('out-of-order numbered parameters keep their intended values', async () => {
  const result = await db.query('SELECT $2 AS second, $1 AS first', [11, 22]);
  assert.deepEqual(result.rows[0], { second: 22, first: 11 });
});

test('missing numbered parameter is reported clearly', async () => {
  await assert.rejects(db.query('SELECT $2 AS value', [11]), /Missing SQL parameter \$2/);
});

test('booleans bind as SQLite integers', async () => {
  const result = await db.query('SELECT $1 AS yes, $2 AS no', [true, false]);
  assert.deepEqual(result.rows[0], { yes: 1, no: 0 });
});
