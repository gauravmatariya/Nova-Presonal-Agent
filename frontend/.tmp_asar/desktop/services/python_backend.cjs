const { spawn } = require('child_process');
const http = require('http');
const { getBackendPath, getPythonExecutable } = require('../config/index.cjs');

let pythonProcess = null;

const startPythonBackend = () => {
  const backendPath = getBackendPath();
  const pythonExecutable = getPythonExecutable();
  
  console.log(`[Nova Service] Starting Python backend from: ${pythonExecutable}`);
  
  // In dev, pythonExecutable is python.exe and we need to pass main.py. 
  // In prod, pythonExecutable is nova_core.exe which runs standalone.
  const isDev = require('../config/index.cjs').isDev;
  const args = isDev ? ['main.py'] : [];
  
  pythonProcess = spawn(pythonExecutable, args, {
    cwd: backendPath,
    detached: false,
    env: { ...process.env, PYTHONUNBUFFERED: "1" }
  });

  pythonProcess.stdout.on('data', (data) => {
    // Avoid spamming stdout in prod, but helpful in dev
    console.log(`[Python] ${data}`);
  });

  pythonProcess.stderr.on('data', (data) => {
    console.error(`[Python Err] ${data}`);
  });

  pythonProcess.on('close', (code) => {
    console.log(`[Nova Service] Backend exited with code ${code}`);
  });
};

const stopPythonBackend = () => {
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
  waitForBackendReady
};
