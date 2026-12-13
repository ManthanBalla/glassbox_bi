/** Run the full locally available suite without requiring PostgreSQL for SQLite users. */
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
require('dotenv').config();

const root = path.resolve(__dirname, '..', '..');
const virtualPython = process.platform === 'win32'
  ? path.join(root, '.venv', 'Scripts', 'python.exe')
  : path.join(root, '.venv', 'bin', 'python');
const python = process.env.PYTHON_BIN || (fs.existsSync(virtualPython) ? virtualPython : 'python');
const steps = [
  [python, ['agents/preprocessing/test_pipeline.py']],
  [python, ['agents/preprocessing/test_intelligence.py']],
  [python, ['agents/forecasting/test_pipeline.py']],
  [python, ['agents/forecasting/test_refinement.py']],
  [python, ['agents/forecasting/test_lstm.py']],
  [python, ['agents/evaluation/test_evaluation.py']],
  [python, ['agents/evaluation/test_generalization.py']],
  [python, ['-m', 'unittest', 'discover', '-s', 'agents/xai', '-p', 'test_*.py']],
  [python, ['-m', 'unittest', 'discover', '-s', 'agents/business_intelligence', '-p', 'test_*.py']],
  [process.execPath, ['--test', 'server/scripts/test-sqlite-adapter.js', 'server/scripts/test-evaluation-gateway.js', 'server/scripts/test-xai-gateway.js', 'server/scripts/test-bi-gateway.js']],
  [process.execPath, ['server/scripts/test-sqlite-workflow.js']]
];
if ((process.env.DB_TYPE || '').toLowerCase() === 'postgres') {
  steps.push([process.execPath, ['server/scripts/test-e2e.js']],
             [process.execPath, ['server/scripts/test-preprocessing-e2e.js']],
             [process.execPath, ['server/scripts/test-forecasting-e2e.js']]);
}
for (const [command, args] of steps) {
  console.log(`\n[Tests] ${path.basename(command)} ${args.join(' ')}`);
  const result = spawnSync(command, args, { cwd: root, env: process.env, stdio: 'inherit', windowsHide: true });
  if (result.error || result.status !== 0) {
    console.error(`[Tests] Failed: ${result.error?.message || `exit code ${result.status}`}`);
    process.exit(1);
  }
}
console.log('\n[Tests] All selected suites passed.');
