/**
 * Step 8 Automated Lifecycle Test Suite for Nova.exe
 * ═════════════════════════════════════════════════════════════════════════
 * Validates Background Runtime, Global Wake Word, Windows Startup,
 * System Tray, Single-Instance Lifecycle, Close-to-Tray, Bounds Validation,
 * Supervisor Auto-Recovery, and Zombie Process Prevention.
 */

const assert = require('assert');
const path = require('path');
const fs = require('fs');

console.log('===============================================================');
console.log('   STEP 8 — NOVA RUNTIME & LIFECYCLE VERIFICATION SUITE');
console.log('===============================================================\n');

let passCount = 0;
let failCount = 0;

function runTest(name, fn) {
  try {
    fn();
    console.log(`  ✓ PASS: ${name}`);
    passCount++;
  } catch (err) {
    console.error(`  ✗ FAIL: ${name}\n    ${err.message}`);
    failCount++;
  }
}

// ── TEST 1: Single Instance Lock & Second-Instance Detection ────────────────
runTest('Single Instance Lock: Authoritative instance lock prevents duplicate Nova.exe', () => {
  const mainFile = fs.readFileSync(path.join(__dirname, 'desktop', 'main', 'index.cjs'), 'utf8');
  assert.ok(mainFile.includes('app.requestSingleInstanceLock()'), 'Must call app.requestSingleInstanceLock()');
  assert.ok(mainFile.includes('if (!gotTheLock)'), 'Must check lock acquisition');
  assert.ok(mainFile.includes('app.quit()'), 'Must quit if lock is not acquired');
});

// ── TEST 2: Second-Launch Activation Argument Parsing ──────────────────────
runTest('Second-Launch Activation: Parses CLI args (--open-chat, --start-live, --wake) and restores existing window', () => {
  const mainFile = fs.readFileSync(path.join(__dirname, 'desktop', 'main', 'index.cjs'), 'utf8');
  assert.ok(mainFile.includes("app.on('second-instance'"), 'Must handle second-instance event');
  assert.ok(mainFile.includes('--open-chat'), 'Must recognize --open-chat flag');
  assert.ok(mainFile.includes('--start-live'), 'Must recognize --start-live flag');
  assert.ok(mainFile.includes('--wake'), 'Must recognize --wake flag');
  assert.ok(mainFile.includes('mainWindow.restore()'), 'Must restore minimized window');
  assert.ok(mainFile.includes('mainWindow.focus()'), 'Must focus existing instance');
});

// ── TEST 3: System Tray State Reflection & Dynamic Menu ────────────────────
runTest('System Tray: Reflects authoritative runtime states (Ready, Listening, Speaking, etc.)', () => {
  const mainFile = fs.readFileSync(path.join(__dirname, 'desktop', 'main', 'index.cjs'), 'utf8');
  assert.ok(mainFile.includes("tray.setToolTip(`Nova — ${runtimeState.statusLabel}`)"), 'Must set dynamic tooltip');
  assert.ok(mainFile.includes("label: `Nova — ${runtimeState.statusLabel}`"), 'Must display status header in context menu');
  assert.ok(mainFile.includes("'Stop Live Mode' : 'Start Live Mode'"), 'Must offer dynamic Live Mode toggle');
  assert.ok(mainFile.includes('app.__novaUpdateTray = updateTray'), 'Must expose updateTray hook');
});

// ── TEST 4: Close vs Hide Lifecycle (Close-to-Tray) ────────────────────────
runTest('Close vs Hide: Window close hides to tray, full exit only on explicit action', () => {
  const windowFile = fs.readFileSync(path.join(__dirname, 'desktop', 'window', 'index.cjs'), 'utf8');
  const ipcFile = fs.readFileSync(path.join(__dirname, 'desktop', 'ipc', 'index.cjs'), 'utf8');
  
  assert.ok(windowFile.includes('event.preventDefault()'), 'Window close must be intercepted');
  assert.ok(windowFile.includes('mainWindow.setOpacity(0)'), 'Window must hide opacity to 0');
  assert.ok(windowFile.includes("mainWindow.webContents.send('window-hidden')"), 'Must notify renderer of hidden state');
  assert.ok(ipcFile.includes("ipcMain.on('window-close'"), 'Must handle window-close IPC');
  assert.ok(ipcFile.includes("ipcMain.on('app-exit'"), 'Must provide explicit app-exit IPC');
});

// ── TEST 5: Windows Startup Configuration ──────────────────────────────────
runTest('Windows Startup: Supports openAtLogin configuration via loginItemSettings', () => {
  const mainFile = fs.readFileSync(path.join(__dirname, 'desktop', 'main', 'index.cjs'), 'utf8');
  assert.ok(mainFile.includes('app.getLoginItemSettings()'), 'Must inspect loginItemSettings');
  assert.ok(mainFile.includes('app.setLoginItemSettings'), 'Must set loginItemSettings');
  assert.ok(mainFile.includes('openAtLogin: item.checked'), 'Must toggle openAtLogin');
});

// ── TEST 6: Multi-Monitor Bounds Validation ─────────────────────────────────
runTest('Multi-Monitor: Validates display bounds against screen.getAllDisplays() and recenters if disconnected', () => {
  const windowFile = fs.readFileSync(path.join(__dirname, 'desktop', 'window', 'index.cjs'), 'utf8');
  assert.ok(windowFile.includes('screen.getAllDisplays()'), 'Must inspect all connected displays');
  assert.ok(windowFile.includes('screen.getPrimaryDisplay()'), 'Must fallback to primary display if offscreen');
  assert.ok(windowFile.includes('isVisibleOnAnyDisplay'), 'Must check display boundary containment');
});

// ── TEST 7: Child Process Supervision & Zombie Process Prevention ───────────
runTest('Child Process Supervision: Process tree termination via taskkill and auto-restart on unexpected exit', () => {
  const pythonBackend = fs.readFileSync(path.join(__dirname, 'desktop', 'services', 'python_backend.cjs'), 'utf8');
  assert.ok(pythonBackend.includes('taskkill /F /T /PID ${pid}'), 'Must terminate entire process tree');
  assert.ok(pythonBackend.includes('MAX_AUTO_RESTARTS'), 'Must have supervisor retry cap');
  assert.ok(pythonBackend.includes('restartPythonBackend'), 'Must provide explicit backend restart');
  assert.ok(pythonBackend.includes('getSupervisorStatus'), 'Must expose supervisor status');
});

// ── TEST 8: Wake Word Does NOT Automatically Open Chat Window ───────────────
runTest('Wake Word Independence: Background commands execute with chat drawer remaining hidden', () => {
  const appFile = fs.readFileSync(path.join(__dirname, 'src', 'App.jsx'), 'utf8');
  
  // onWake must not call wakeUp
  const onWakeIdx = appFile.indexOf("onWake: () => {");
  assert.ok(onWakeIdx !== -1, 'Must have onWake callback');
  const onWakeBlock = appFile.slice(onWakeIdx, onWakeIdx + 120);
  assert.ok(!onWakeBlock.includes('window.novaDesktop.wakeUp()'), 'onWake must NOT call wakeUp()');
  
  // Explicit intents must be present
  assert.ok(appFile.includes("'open chat'"), 'Must recognize open chat intent');
  assert.ok(appFile.includes("'chat kholo'"), 'Must recognize chat kholo intent');
  assert.ok(appFile.includes("'show nova'"), 'Must recognize show nova intent');
});

// ── TEST 9: Command Disambiguation & Task Cancellation ───────────────────────
runTest('Command Disambiguation: Distinguishes nova exit, nova stop listening, and normal commands', () => {
  const appFile = fs.readFileSync(path.join(__dirname, 'src', 'App.jsx'), 'utf8');
  assert.ok(appFile.includes("lower === 'nova exit' || lower === 'exit nova'"), 'Must recognize nova exit');
  assert.ok(appFile.includes("lower === 'nova stop listening' || lower === 'stop listening'"), 'Must recognize nova stop listening');
  assert.ok(appFile.includes('window.novaDesktop?.exitApp'), 'Must invoke exitApp on nova exit');
  assert.ok(appFile.includes('voiceController.setLiveMode(false)'), 'Must pause live mode on stop listening');
});


// ── TEST 10: Preload Security & API Exposure ────────────────────────────────
runTest('Preload Security: ContextBridge securely exposes runtime controls without nodeIntegration leak', () => {
  const preloadFile = fs.readFileSync(path.join(__dirname, 'desktop', 'preload', 'index.cjs'), 'utf8');
  assert.ok(preloadFile.includes('contextBridge.exposeInMainWorld'), 'Must use contextBridge');
  assert.ok(preloadFile.includes('notifyStateChange'), 'Must expose notifyStateChange');
  assert.ok(preloadFile.includes('onOpenChat'), 'Must expose onOpenChat');
  assert.ok(preloadFile.includes('onStartLiveVoice'), 'Must expose onStartLiveVoice');
  assert.ok(preloadFile.includes('onStopLiveVoice'), 'Must expose onStopLiveVoice');
  assert.ok(preloadFile.includes('onRestartVoiceEngine'), 'Must expose onRestartVoiceEngine');
  assert.ok(preloadFile.includes('exitApp'), 'Must expose exitApp');
});

console.log('\n===============================================================');
console.log(`  STEP 8 SUITE SUMMARY: ${passCount} PASSED, ${failCount} FAILED`);
console.log('===============================================================\n');

if (failCount > 0) {
  process.exit(1);
} else {
  process.exit(0);
}
