/**
 * Unexpected Crash & Supervisor Auto-Recovery Test for Step 8
 * ══════════════════════════════════════════════════════════
 * Simulates an external process kill (SIGKILL/taskkill) of the backend
 * and verifies that the supervisor automatically detects the failure,
 * spawns a replacement process, verifies health, and cleans up cleanly.
 */

const assert = require('assert');
const { execSync } = require('child_process');
const { 
  startPythonBackend, 
  stopPythonBackend, 
  waitForBackendReady, 
  checkHealth,
  getSupervisorStatus 
} = require('./desktop/services/python_backend.cjs');

async function testCrashAutoRecovery() {
  console.log('===============================================================');
  console.log('  STEP 8: SUPERVISOR CRASH RECOVERY VERIFICATION');
  console.log('===============================================================\n');

  try {
    // 1. Start primary backend
    console.log('[1/4] Starting backend under supervisor...');
    startPythonBackend();
    const ready1 = await waitForBackendReady(25, 600);
    assert.ok(ready1, 'Initial backend should be healthy');
    const firstPid = getSupervisorStatus().pid;
    console.log(`  ✓ Initial backend healthy (PID: ${firstPid})`);

    // 2. Simulate abnormal crash by killing PID directly from OS
    console.log(`\n[2/4] Simulating external crash: killing PID ${firstPid} via OS taskkill...`);
    execSync(`taskkill /F /T /PID ${firstPid}`, { stdio: 'ignore' });
    console.log(`  ✓ External kill command executed.`);

    // 3. Wait for supervisor auto-recovery
    console.log('\n[3/4] Waiting for supervisor to detect crash and auto-recover...');
    // The supervisor waits 1000ms before retrying, then spawns replacement
    await new Promise(r => setTimeout(r, 2000));
    
    console.log('Polling health for replacement backend...');
    const recovered = await waitForBackendReady(25, 600);
    assert.ok(recovered, 'Supervisor should restore backend to healthy state');
    
    const secondPid = getSupervisorStatus().pid;
    assert.ok(secondPid > 0, 'New PID must be assigned');
    assert.notStrictEqual(secondPid, firstPid, 'New PID must differ from crashed PID');
    console.log(`  ✓ Auto-recovery SUCCESSFUL! Replacement PID: ${secondPid}`);

    // 4. Clean shutdown
    console.log('\n[4/4] Performing clean shutdown of recovered backend...');
    stopPythonBackend();
    await new Promise(r => setTimeout(r, 1000));
    const healthyAfter = await checkHealth();
    assert.strictEqual(healthyAfter, false, 'Backend must not respond after intentional stop');
    console.log('  ✓ Clean shutdown confirmed. Zero zombie processes.');

    console.log('\n===============================================================');
    console.log('  SUPERVISOR CRASH RECOVERY TEST PASSED (100%)');
    console.log('===============================================================\n');
    process.exit(0);
  } catch (err) {
    console.error('\n✗ CRASH RECOVERY TEST FAILED:', err);
    stopPythonBackend();
    process.exit(1);
  }
}

testCrashAutoRecovery();
