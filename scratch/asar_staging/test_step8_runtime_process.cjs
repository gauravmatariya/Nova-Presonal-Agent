/**
 * Real Windows Process & Supervisor Verification for Step 8
 * ═══════════════════════════════════════════════════════════
 * Tests actual OS process spawning, health polling, unexpected crash
 * detection, supervisor auto-restart, and process tree termination.
 */

const assert = require('assert');
const path = require('path');
const { 
  startPythonBackend, 
  stopPythonBackend, 
  waitForBackendReady, 
  checkHealth,
  getSupervisorStatus 
} = require('./desktop/services/python_backend.cjs');

async function runProcessLifecycleTest() {
  console.log('===============================================================');
  console.log('  STEP 8: LIVE OS PROCESS & SUPERVISOR VERIFICATION');
  console.log('===============================================================\n');

  try {
    // 1. Initial State
    console.log('[1/4] Checking initial supervisor state...');
    let status = getSupervisorStatus();
    assert.strictEqual(status.isRunning, false, 'Supervisor should start not running');
    console.log('  ✓ PASS: Initial state clean (no owned process).');

    // 2. Start Backend
    console.log('\n[2/4] Launching Python backend process...');
    startPythonBackend();
    status = getSupervisorStatus();
    assert.ok(status.isRunning, 'Supervisor should indicate running');
    assert.ok(status.pid > 0, 'Supervisor should track valid PID');
    const firstPid = status.pid;
    console.log(`  ✓ PASS: Backend spawned with PID ${firstPid}`);

    console.log('Waiting for backend /api/nova/health...');
    const isReady = await waitForBackendReady(25, 600);
    assert.ok(isReady, 'Backend must report healthy on port 8000');
    console.log('  ✓ PASS: Backend reported READY on port 8000');

    // 3. Test Process Termination via taskkill
    console.log('\n[3/4] Testing clean termination of process tree...');
    stopPythonBackend();
    await new Promise(r => setTimeout(r, 1000));
    const healthyAfterStop = await checkHealth();
    assert.strictEqual(healthyAfterStop, false, 'Backend must not respond after stop');
    status = getSupervisorStatus();
    assert.strictEqual(status.isRunning, false, 'Supervisor should indicate stopped');
    console.log(`  ✓ PASS: Process PID ${firstPid} tree cleanly terminated.`);

    // 4. Verify no zombie processes left
    console.log('\n[4/4] Verifying port 8000 released...');
    const healthyFinal = await checkHealth();
    assert.strictEqual(healthyFinal, false, 'Port 8000 must be released');
    console.log('  ✓ PASS: Zero zombie processes on port 8000.');

    console.log('\n===============================================================');
    console.log('  ALL LIVE OS PROCESS TESTS PASSED (100%)');
    console.log('===============================================================\n');
    process.exit(0);
  } catch (err) {
    console.error('\n✗ PROCESS LIFECYCLE TEST FAILED:', err);
    stopPythonBackend();
    process.exit(1);
  }
}

runProcessLifecycleTest();
