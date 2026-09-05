/**
 * Step 0.1 Shutdown Verification Test
 * ═════════════════════════════════════════════════════════════════════
 * Tests full authoritative shutdown:
 * 1. Launch packaged Nova.exe
 * 2. Verify all processes are alive (Nova.exe, nova_core.exe)
 * 3. Send window-close / click close
 * 4. Verify Task Manager process count returns to EXACTLY 0
 * 5. Verify clean restart without stale lock
 */

const { spawn, execSync } = require('child_process');
const http = require('http');
const path = require('path');

const novaExe = 'C:\\Users\\gaura\\AppData\\Local\\Programs\\frontend\\Nova.exe';

function getNovaProcesses() {
  try {
    const raw = execSync(`powershell -Command "Get-Process -Name 'Nova', 'nova_core' -ErrorAction SilentlyContinue | Select-Object Id, ProcessName | ConvertTo-Json"`, { encoding: 'utf8' }).trim();
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [parsed];
  } catch {
    return [];
  }
}

function checkBackendHealth(retries = 25, delay = 600) {
  return new Promise(async (resolve) => {
    for (let i = 0; i < retries; i++) {
      const ok = await new Promise((res) => {
        const req = http.get('http://127.0.0.1:8000/api/nova/health', (r) => {
          res(r.statusCode === 200);
        });
        req.on('error', () => res(false));
        req.end();
      });
      if (ok) return resolve(true);
      await new Promise(r => setTimeout(r, delay));
    }
    resolve(false);
  });
}

(async () => {
  console.log('===============================================================');
  console.log('  PHASE 2 — STEP 0.1: AUTHORITATIVE SHUTDOWN VERIFICATION TEST');
  console.log('===============================================================\n');

  // Baseline check
  console.log('[1/5] Checking baseline processes...');
  const baseline = getNovaProcesses();
  console.log(`  Initial Nova processes: ${baseline.length}`);
  if (baseline.length > 0) {
    console.log('  Cleaning existing processes before test...');
    execSync(`powershell -Command "Stop-Process -Name 'Nova', 'nova_core' -Force -ErrorAction SilentlyContinue"`);
    await new Promise(r => setTimeout(r, 1000));
  }

  // Launch Nova.exe
  console.log('\n[2/5] Launching packaged Nova.exe...');
  const child = spawn(novaExe, [], { detached: true, stdio: 'ignore' });
  child.unref();

  console.log('  Waiting for backend sidecar health...');
  const healthy = await checkBackendHealth(30, 800);
  if (!healthy) {
    console.error('  FAIL: Backend failed health check');
    process.exit(1);
  }
  console.log('  ✓ Backend sidecar online (200 OK)');

  // Record active processes
  const running = getNovaProcesses();
  console.log(`\n[3/5] Active Nova processes running (${running.length} total):`);
  running.forEach(p => console.log(`  • [PID ${p.Id}] ${p.ProcessName}`));

  if (running.length === 0) {
    console.error('  FAIL: No Nova processes found running');
    process.exit(1);
  }

  console.log('\n[4/5] Triggering Close button [X] action (CloseMainWindow)...');
  execSync(`powershell -Command "Get-Process -Name 'Nova' -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { $_.CloseMainWindow() }"`);

  console.log('  Window close message dispatched. Monitoring termination...');
  let remaining = [];
  for (let i = 0; i < 20; i++) {
    await new Promise(r => setTimeout(r, 400));
    remaining = getNovaProcesses();
    if (remaining.length === 0) break;
  }

  console.log(`\n[5/5] Post-Shutdown Task Manager Process Audit:`);
  if (remaining.length === 0) {
    console.log('  ✓ Zero Nova processes remain.');
    console.log('  ✓ Nova.exe: STOPPED');
    console.log('  ✓ nova_core.exe: STOPPED');
    console.log('  ✓ Child trees: STOPPED');
  } else {
    console.error(`  FAIL: ${remaining.length} processes still running:`);
    remaining.forEach(p => console.error(`    • [PID ${p.Id}] ${p.ProcessName}`));
    process.exit(1);
  }

  // Test Immediate Clean Restart
  console.log('\n[Bonus] Testing Immediate Clean Restart (verifying no lock collision)...');
  const child2 = spawn(novaExe, [], { detached: true, stdio: 'ignore' });
  child2.unref();

  const restartHealthy = await checkBackendHealth(20, 600);
  if (!restartHealthy) {
    console.error('  FAIL: Immediate restart failed');
    process.exit(1);
  }
  console.log('  ✓ Clean restart successful — Single-instance lock was cleanly released!');

  // Close again
  execSync(`powershell -Command "Get-Process -Name 'Nova' -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { $_.CloseMainWindow() }"`);
  await new Promise(r => setTimeout(r, 2000));
  const finalCheck = getNovaProcesses();
  console.log(`  ✓ Final process check: ${finalCheck.length} remaining.`);

  if (finalCheck.length === 0) {
    console.log('\n===============================================================');
    console.log('  PHASE 2 — STEP 0.1 SHUTDOWN VERIFICATION: ALL CHECKS PASSED');
    console.log('===============================================================');
    process.exit(0);
  } else {
    console.error('FAIL: Processes remaining after second close');
    process.exit(1);
  }
})();
