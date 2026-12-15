const { spawn } = require('child_process');
const http = require('http');
const endpoint = require('./local_endpoint.cjs');
const { getBackendPath, getPythonExecutable } = require('../config/index.cjs');

let pythonProcess = null;
let restartCount = 0;
const MAX_AUTO_RESTARTS = 3;
let restartTimeout = null;
let isStopping = false;

const { managedEnvironment } = require('./managed_environment.cjs');
const startPythonBackend = async () => {
  isStopping = false;

  // Never reuse a process from another account or an older installation.
  if (pythonProcess) return;
  const backendPath = getBackendPath();
  const pythonExecutable = getPythonExecutable();
  
  console.log(`[Nova Service] Starting Python backend from: ${pythonExecutable}`);
  
  // If using python.exe (dev or local venv), pass main.py. If using compiled nova_core.exe, it runs standalone.
  const args = pythonExecutable.toLowerCase().endsWith('python.exe') ? ['main.py'] : [];
  
  try {
    pythonProcess = spawn(pythonExecutable, args, {
      cwd: backendPath,
      detached: false, windowsHide: true,
      env: managedEnvironment(process.env, endpoint.port())
    });

    const child = pythonProcess;
    const currentPid = child.pid;
    console.log(`[Nova Service] Core backend spawned (PID: ${currentPid})`);

    pythonProcess.stdout.on('data', (data) => {
      // Diagnostic tracking
      console.log(`[Python] ${data}`);
    });

    pythonProcess.stderr.on('data', (data) => {
      console.error(`[Python Err] ${data}`);
    });

    pythonProcess.on('close', (code) => {
      console.log(`[Nova Service] Backend process ${currentPid} exited with code ${code}`);
      if (pythonProcess !== child) return;
      pythonProcess = null;

      // Component Supervisor & Auto-Recovery:
      // If backend crashed unexpectedly and Nova is not stopping/quitting, attempt automatic recovery
      if (!global.isQuitting && !isStopping) {
        if (restartCount < MAX_AUTO_RESTARTS) {
          restartCount++;
          const delay = restartCount * 1000;
          console.warn(`[Nova Service] Unexpected backend termination (code: ${code}). Auto-recovering in ${delay}ms (Attempt ${restartCount}/${MAX_AUTO_RESTARTS})...`);
          clearTimeout(restartTimeout);
          restartTimeout = setTimeout(async () => {
            startPythonBackend();
            const ready = await waitForBackendReady(15, 600);
            if (ready) {
              console.log('[Nova Service] Auto-recovery SUCCESSFUL. Backend restored.');
              restartCount = 0;
            } else {
              console.error('[Nova Service] Auto-recovery FAILED to restore backend.');
            }
          }, delay);
        } else {
          console.error(`[Nova Service] Max auto-restart attempts reached (${MAX_AUTO_RESTARTS}). Backend marked UNAVAILABLE.`);
        }
      }
    });

    pythonProcess.on('error', (err) => {
      console.error(`[Nova Service] Failed to spawn backend process: ${err.message}`);
    });
  } catch (err) {
    console.error(`[Nova Service] Exception during backend spawn: ${err.message}`);
  }
};

const stopPythonBackend = () => {
  isStopping = true;
  restartCount = 0;
  clearTimeout(restartTimeout);
  if (pythonProcess) {
    const pid = pythonProcess.pid;
    console.log(`[Nova Service] Terminating Python backend tree (PID: ${pid})...`);
    pythonProcess = null;
    if (process.platform === 'win32' && pid) {
      try {
        const { execSync } = require('child_process');
        execSync(`taskkill /F /T /PID ${pid}`, { stdio: 'ignore', timeout: 2500, windowsHide: true });

        console.log(`[Nova Service] Cleanly terminated Python process tree (PID ${pid})`);
      } catch (err) {
        console.warn(`[Nova Service] taskkill PID ${pid}: ${err.message}`);
      }
    } else if (pid) {
      try {
        process.kill(-pid);
      } catch (_) {
        try { process.kill(pid); } catch (__) {}
      }
    }
  }
};

const restartPythonBackend = async () => {
  console.log('[Nova Service] Explicit restart requested for backend sidecar...');
  stopPythonBackend();
  restartCount = 0;
  await new Promise(r => setTimeout(r, 600));
  startPythonBackend();
  return waitForBackendReady(20, 500);
};

const checkHealth = () => {
  return new Promise((resolve) => {
    const req = http.get(endpoint.origin() + '/health', {headers:{...(globalThis.process?.env?.NOVA_SESSION_TOKEN ? {'X-Nova-Session':globalThis.process.env.NOVA_SESSION_TOKEN} : {}),}}, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.setTimeout(2500, () => req.destroy());
    req.on('error', () => resolve(false));
  });
};

const waitForBackendReady = async (retries = 50, delay = 500) => {
  console.log('[Nova Service] Checking backend health...');
  for (let i = 0; i < retries; i++) {
    const isHealthy = await checkHealth();
    if (isHealthy) {
      console.log('[Nova Service] Backend is READY.');
      return true;
    }
    await new Promise(r => setTimeout(r, delay));
  }
  console.error('[Nova Service] Backend failed to start or report health.');
  return false;
};

module.exports = {
  startPythonBackend,
  stopPythonBackend,
  restartPythonBackend,
  waitForBackendReady,
  checkHealth,
  getSupervisorStatus: () => ({
    isRunning: pythonProcess !== null,
    pid: pythonProcess?.pid || null,
    restartCount
  })
};
