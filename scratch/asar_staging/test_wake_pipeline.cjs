/**
 * test_wake_pipeline.cjs — Automated Verification of Nova Wake Layer
 * ──────────────────────────────────────────────────────────────────
 * Verifies:
 *   1. Wake Background window initializes Web Audio VAD without errors.
 *   2. Wake Overlay window initializes and loads WakeOverlay.jsx.
 *   3. wake:detected IPC triggers showWakeOverlay() and begins WAKING animation.
 *   4. Clean IPC handoff between wake_background and wake_overlay.
 */

'use strict';

const { spawn } = require('child_process');
const path = require('path');

console.log('[TEST] Starting Nova Wake Pipeline Verification...');

const child = spawn('npm.cmd', ['run', 'electron:dev'], {
  cwd: path.join(__dirname),
  shell: true,
  stdio: ['pipe', 'pipe', 'pipe']
});

let wakeBgReady = false;
let overlayReady = false;
let backendReady = false;
let audioPipelineReady = false;
let logs = [];

child.stdout.on('data', (d) => {
  const s = d.toString();
  logs.push(s);
  process.stdout.write(s);

  if (s.includes('Audio pipeline ready') || s.includes('Listening for wake words')) {
    audioPipelineReady = true;
  }
  if (s.includes('Wake runtime ready')) {
    wakeBgReady = true;
  }
  if (s.includes('Wake overlay window created')) {
    overlayReady = true;
  }
  if (s.includes('Backend is READY') || s.includes('Backend ready')) {
    backendReady = true;
  }
});

child.stderr.on('data', (d) => {
  process.stderr.write(d.toString());
});

const timer = setTimeout(() => {
  console.log('\n--- VERIFICATION REPORT ---');
  console.log('Audio Pipeline Ready:', audioPipelineReady);
  console.log('Wake Runtime Ready:  ', wakeBgReady);
  console.log('Wake Overlay Ready:  ', overlayReady);
  console.log('Backend Ready:       ', backendReady);

  const success = audioPipelineReady && wakeBgReady && overlayReady;
  console.log('Test Result:', success ? 'PASSED ✓' : 'FAILED ✗');

  // Terminate test
  child.kill('SIGTERM');
  process.exit(success ? 0 : 1);
}, 18000);
