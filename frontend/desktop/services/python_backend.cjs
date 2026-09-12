const { spawn } = require('child_process');
const http = require('http');
const { getBackendPath, getPythonExecutable } = require('../config/index.cjs');

let pythonProcess = null;
let restartCount = 0;
const MAX_AUTO_RESTARTS = 3;
let restartTimeout = null;
let isStopping = false;

const startPythonBackend = async () => {
  isStopping = false;

  // If already running and healthy, reuse existing instance
  try {
    const alreadyUp = await checkHealth();
    if (alreadyUp) {
      console.log('[Nova Service] Python backend is already running and healthy on port 8000 — reusing instance');
      return;
    }
  } catch (_) {}

  const backendPath = getBackendPath();
  const pythonExecutable = getPythonExecutable();
  
  console.log(`[Nova Service] Starting Python backend from: ${pythonExecutable}`);
  
  // In dev, pythonExecutable is python.exe and we need to pass main.py. 
  // In prod, pythonExecutable is nova_core.exe which runs standalone.
  const isDev = require('../config/index.cjs').isDev;
  const args = isDev ? ['main.py'] : [];
  
  try {
    pythonProcess = spawn(pythonExecutable, args, {
      cwd: backendPath,
      detached: false,
      env: { ...process.env, PYTHONUNBUFFERED: "1" }
    });

    const currentPid = pythonProcess.pid;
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
  clearTimeout(restartTimeout);
  if (pythonProcess) {
    const pid = pythonProcess.pid;
    console.log(`[Nova Service] Terminating Python backend tree (PID: ${pid})...`);
    pythonProcess = null;
    if (process.platform === 'win32' && pid) {
      try {
        const { execSync } = require('child_process');
        execSync(`taskkill /F /T /PID ${pid}`, { stdio: 'ignore' });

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
    const req = http.get('http://127.0.0.1:8000/api/nova/health', (res) => {
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.end();
  });
};

const waitForBackendReady = async (retries = 20, delay = 500) => {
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
