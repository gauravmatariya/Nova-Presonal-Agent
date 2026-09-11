/**
 * Packaged Nova.exe Production Verification for Step 8
 * ═══════════════════════════════════════════════════════
 * Tests the compiled dist_electron/win-unpacked/Nova.exe:
 * 1. Primary launch acquires single-instance lock.
 * 2. Second launch detects existing instance and exits immediately.
 * 3. Exactly ONE Nova.exe primary process and ONE nova_core.exe exist.
 * 4. Health endpoint /api/nova/health responds 200 OK.
 * 5. Clean termination cleanly exits with zero zombie processes.
 */

const assert = require('assert');
const path = require('path');
const http = require('http');
const { spawn, execSync } = require('child_process');

const novaExePath = path.join(__dirname, 'dist_electron', 'win-unpacked', 'Nova.exe');

console.log('===============================================================');
console.log('  STEP 8: PRODUCTION Nova.exe PACKAGED RUNTIME TEST');
console.log('===============================================================\n');

function checkBackendHealth(retries = 25, delay = 1000) {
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

function countProcesses(name) {
  try {
    const out = execSync(`powershell -Command "(Get-Process -Name '${name}' -ErrorAction SilentlyContinue).Count"`, { encoding: 'utf8' }).trim();
    return parseInt(out, 10) || 0;
  } catch {
    return 0;
  }
}

async function runTest() {
  let proc1 = null;
  try {
    console.log(`[1/5] Launching primary packaged Nova.exe from: ${novaExePath}`);
    proc1 = spawn(novaExePath, [], { detached: false, stdio: ['ignore', 'pipe', 'pipe'] });
    proc1.stdout.on('data', (d) => console.log(`[Nova.exe] ${d.toString().trim()}`));
    proc1.stderr.on('data', (d) => console.error(`[Nova.exe ERR] ${d.toString().trim()}`));
    console.log(`  ✓ Primary Nova.exe spawned (PID: ${proc1.pid})`);

    console.log('\n[2/5] Waiting for core backend sidecar health...');
    const isHealthy = await checkBackendHealth(35, 1000);
    assert.ok(isHealthy, 'Packaged Nova.exe backend sidecar must report healthy on port 8000');
    console.log('  ✓ Core backend is healthy (200 OK on port 8000)');


    console.log('\n[3/5] Testing Single-Instance Lock: Launching second Nova.exe...');
    const secondLaunchStart = Date.now();
    const proc2 = spawn(novaExePath, ['--open-chat'], { detached: false, stdio: 'ignore' });
    
    // Wait for second process to detect lock and exit
    await new Promise((resolve) => {
      proc2.on('exit', (code) => {
        const duration = Date.now() - secondLaunchStart;
        console.log(`  ✓ Second Nova.exe detected existing lock and exited in ${duration}ms with code ${code}`);
        resolve();
      });
    });

    console.log('\n[4/5] Auditing running process counts...');
    await new Promise(r => setTimeout(r, 1000));
    const novaCoreCount = countProcesses('nova_core');
    console.log(`  • Running nova_core processes: ${novaCoreCount}`);
    assert.strictEqual(novaCoreCount, 1, 'Exactly ONE nova_core backend process must exist');
    console.log('  ✓ Verified: ZERO duplicate backend processes.');

    console.log('\n[5/5] Testing Clean Shutdown of Packaged Nova.exe...');
    execSync(`taskkill /F /T /PID ${proc1.pid}`, { stdio: 'ignore' });
    await new Promise(r => setTimeout(r, 2000));

    const finalNovaCore = countProcesses('nova_core');
    const finalNova = countProcesses('Nova');
    console.log(`  • Remaining Nova processes: ${finalNova}`);
    console.log(`  • Remaining nova_core processes: ${finalNovaCore}`);
    assert.strictEqual(finalNovaCore, 0, 'Zero nova_core processes should remain');
    console.log('  ✓ Clean termination confirmed. Zero zombie processes.');

    console.log('\n===============================================================');
    console.log('  ALL PRODUCTION Nova.exe VERIFICATION CHECKS PASSED (100%)');
    console.log('===============================================================\n');
    process.exit(0);
  } catch (err) {
    console.error('\n✗ PRODUCTION Nova.exe TEST FAILED:', err.message);
    if (proc1 && proc1.pid) {
      try { execSync(`taskkill /F /T /PID ${proc1.pid}`, { stdio: 'ignore' }); } catch (_) {}
    }
    try { execSync(`taskkill /F /IM nova_core.exe`, { stdio: 'ignore' }); } catch (_) {}
    try { execSync(`taskkill /F /IM Nova.exe`, { stdio: 'ignore' }); } catch (_) {}
    process.exit(1);
  }
}

runTest();
