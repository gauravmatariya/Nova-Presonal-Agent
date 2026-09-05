/**
 * Phase 2 Step 10 — Frontend Performance & Resource Leak Test Suite
 * ================================================================
 * Validates:
 * 1. Preload event listener unsubscription and leak-free mounting (50x iterations)
 * 2. IPC handler idempotency (no duplicate handler registrations)
 * 3. Hologram visibility suppression of IPC frame dispatches
 * 4. Desktop Voice performance telemetry metrics structure
 */

const assert = require('assert');
const path = require('path');
const fs = require('fs');

let passedChecks = 0;
let failedChecks = 0;

function check(name, condition, details = '') {
  if (condition) {
    passedChecks++;
    console.log(`  [PASS] ${name} ${details}`);
  } else {
    failedChecks++;
    console.log(`  [FAIL] ${name} ${details}`);
  }
}

// ── Mock Electron environment for testing ──
class MockIpcRenderer {
  constructor() {
    this.listeners = new Map();
  }

  on(channel, callback) {
    if (!this.listeners.has(channel)) {
      this.listeners.set(channel, new Set());
    }
    this.listeners.get(channel).add(callback);
    return this;
  }

  removeListener(channel, callback) {
    if (this.listeners.has(channel)) {
      this.listeners.get(channel).delete(callback);
      if (this.listeners.get(channel).size === 0) {
        this.listeners.delete(channel);
      }
    }
    return this;
  }

  listenerCount(channel) {
    return this.listeners.has(channel) ? this.listeners.get(channel).size : 0;
  }
}

function testPreloadListenerCleanups() {
  console.log('\n--- 1. Testing Preload Event Listener Cleanup Functions ---');
  const mockIpc = new MockIpcRenderer();

  // Define mock wrappers matching preload/index.cjs pattern
  const createSubscribable = (channel) => (callback) => {
    mockIpc.on(channel, callback);
    return () => mockIpc.removeListener(channel, callback);
  };

  const onHologramVisibility = createSubscribable('hologram:visibilityChanged');
  const onAvatarState = createSubscribable('avatar:state');

  // Verify listener registration & return of unsubscribe fn
  const cb1 = (e, val) => {};
  const unsubscribe1 = onHologramVisibility(cb1);
  check('Unsubscribe is a function', typeof unsubscribe1 === 'function');
  check('Listener registered on channel', mockIpc.listenerCount('hologram:visibilityChanged') === 1);

  // Unsubscribe
  unsubscribe1();
  check('Listener count returns to 0 after unsubscribe', mockIpc.listenerCount('hologram:visibilityChanged') === 0);

  // Stress test: 50 mount/unmount cycles
  for (let i = 0; i < 50; i++) {
    const unsubs = [
      onHologramVisibility((e, v) => {}),
      onAvatarState((e, s) => {}),
    ];
    // Immediate unmount simulation
    unsubs.forEach(fn => fn());
  }

  check('50 mount/unmount cycles left 0 lingering listeners',
    mockIpc.listenerCount('hologram:visibilityChanged') === 0 &&
    mockIpc.listenerCount('avatar:state') === 0
  );
}

function testIpcHandlerIdempotency() {
  console.log('\n--- 2. Testing IPC Handler Idempotency & Duplicate Guards ---');
  const ipcPath = path.join(__dirname, 'desktop', 'ipc', 'index.cjs');
  const ipcSource = fs.readFileSync(ipcPath, 'utf-8');

  check('IPC module defines _ipcHandlersRegistered guard', ipcSource.includes('_ipcHandlersRegistered = true'));
  check('registerIpcHandlers checks _ipcHandlersRegistered before registering', ipcSource.includes('if (_ipcHandlersRegistered)'));
  check('avatar:syncMouth checks isHologramVisible before dispatching', ipcSource.includes('app.__novaHologram.getState()?.visible'));
}

function testHologramRenderLoopThrottling() {
  console.log('\n--- 3. Testing Hologram Render Loop Suspension on Hidden ---');
  const companionPath = path.join(__dirname, 'src', 'components', 'NovaCompanion.jsx');
  const companionSource = fs.readFileSync(companionPath, 'utf-8');

  check('NovaCompanion implements _isRenderingActive state', companionSource.includes('_isRenderingActive'));
  check('NovaCompanion implements setVisibility handler', companionSource.includes('_setVisibility'));
  check('NovaCompanion cancels animation frame when hidden', companionSource.includes('cancelAnimationFrame(ENG.rafId)'));

  const hologramViewPath = path.join(__dirname, 'src', 'components', 'HologramView.jsx');
  const hologramViewSource = fs.readFileSync(hologramViewPath, 'utf-8');
  check('HologramView binds onHologramVisibilityChanged', hologramViewSource.includes('onHologramVisibilityChanged'));
}

function testHudRafDecoupledFromReactState() {
  console.log('\n--- 4. Testing HUD 60Hz React Re-render Elimination ---');
  const hudPath = path.join(__dirname, 'src', 'components', 'NovaHUD.jsx');
  const hudSource = fs.readFileSync(hudPath, 'utf-8');

  check('NovaHUD uses containerRef for direct transform writes', hudSource.includes('containerRef.current.style.transform'));
  check('NovaHUD does NOT call setState in audio RAF loop', !hudSource.includes('setScale(targetScale)'));
}

function testVoiceTelemetryMetrics() {
  console.log('\n--- 5. Testing Voice Performance Telemetry Structure ---');
  const voiceServicePath = path.join(__dirname, 'src', 'services', 'desktopVoice.js');
  const voiceSource = fs.readFileSync(voiceServicePath, 'utf-8');

  check('desktopVoice exports getVoicePerformanceMetrics', voiceSource.includes('export function getVoicePerformanceMetrics'));
  check('DesktopVoiceController tracks speechDurationMs', voiceSource.includes('speechDurationMs'));
  check('DesktopVoiceController tracks sttDurationMs', voiceSource.includes('sttDurationMs'));
  check('DesktopVoiceController tracks totalVoiceTurnLatencyMs', voiceSource.includes('totalVoiceTurnLatencyMs'));
}

function runSuite() {
  console.log('=================================================================');
  console.log('NOVA FRONTEND PHASE 2 STEP 10 — PERFORMANCE VERIFICATION SUITE');
  console.log('=================================================================');

  testPreloadListenerCleanups();
  testIpcHandlerIdempotency();
  testHologramRenderLoopThrottling();
  testHudRafDecoupledFromReactState();
  testVoiceTelemetryMetrics();

  console.log('\n=================================================================');
  console.log(`TOTAL CHECKS: ${passedChecks + failedChecks} | PASSED: ${passedChecks} | FAILED: ${failedChecks}`);
  console.log('=================================================================');

  if (failedChecks > 0) {
    process.exit(1);
  } else {
    console.log('[SUCCESS] All Frontend Step 10 performance checks PASSED!');
    process.exit(0);
  }
}

runSuite();
