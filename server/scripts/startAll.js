/**
 * Start the five Python agents and the Express gateway together.
 */

const { spawn } = require('child_process');
const path = require('path');
require('dotenv').config();

const projectRoot = path.join(__dirname, '..', '..');
const pythonBin = process.env.PYTHON_BIN || 'python';

console.log('============================================================');
console.log('  Starting GlassBox-BI Platform Services');
console.log('============================================================');

// 1. Start Python Preprocessing Microservice (port 8001)
const preprocessingProcess = spawn(pythonBin, ['agents/preprocessing/service.py'], {
  cwd: projectRoot,
  env: { ...process.env, PYTHONPATH: path.join(projectRoot, 'agents', 'preprocessing') },
  stdio: 'inherit'
});


// 2. Start Python Forecasting Microservice (port 8002)
const forecastingProcess = spawn(pythonBin, ['agents/forecasting/service.py'], {
  cwd: projectRoot,
  env: { ...process.env, PYTHONPATH: path.join(projectRoot, 'agents', 'forecasting') },
  stdio: 'inherit'
});

const evaluationProcess = spawn(pythonBin, ['agents/evaluation/service.py'], {
  cwd: projectRoot,
  env: { ...process.env, PYTHONPATH: path.join(projectRoot, 'agents', 'evaluation') },
  stdio: 'inherit'
});

const xaiProcess = spawn(pythonBin, ['agents/xai/service.py'], {
  cwd: projectRoot,
  env: { ...process.env, PYTHONPATH: path.join(projectRoot, 'agents', 'xai') },
  stdio: 'inherit'
});

const biProcess = spawn(pythonBin, ['agents/business_intelligence/service.py'], {
  cwd: projectRoot,
  env: { ...process.env, PYTHONPATH: path.join(projectRoot, 'agents', 'business_intelligence') },
  stdio: 'inherit'
});


// 3. Start Express Backend (port 3000)
const nodeProcess = spawn('node', ['server/server.js'], {
  cwd: projectRoot,
  env: process.env,
  stdio: 'inherit'
});

let shuttingDown = false;
function shutdown(exitCode = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log('\nShutting down all GlassBox-BI services...');
  try { preprocessingProcess.kill('SIGTERM'); } catch (e) {}
  try { forecastingProcess.kill('SIGTERM'); } catch (e) {}
  try { evaluationProcess.kill('SIGTERM'); } catch (e) {}
  try { xaiProcess.kill('SIGTERM'); } catch (e) {}
  try { biProcess.kill('SIGTERM'); } catch (e) {}
  try { nodeProcess.kill('SIGTERM'); } catch (e) {}
  process.exit(exitCode);
}

for (const [name, child] of [
  ['Preprocessing Agent', preprocessingProcess],
  ['Forecasting Agent', forecastingProcess],
  ['Evaluation Agent', evaluationProcess],
  ['XAI Agent', xaiProcess],
  ['BI Agent', biProcess],
  ['Express Backend', nodeProcess]
]) {
  child.on('error', err => {
    console.error(`[${name}] Failed to start: ${err.message}`);
    shutdown(1);
  });
  child.on('exit', (code, signal) => {
    if (!shuttingDown) {
      console.error(`[${name}] Exited unexpectedly (code ${code}, signal ${signal}).`);
      shutdown(1);
    }
  });
}

process.on('SIGINT', () => shutdown());
process.on('SIGTERM', () => shutdown());

if (process.send) {
  process.on('message', message => { if (message === 'shutdown') shutdown(); });
  process.on('disconnect', () => shutdown());
}
