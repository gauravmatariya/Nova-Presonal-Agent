import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..', '..');

test('wake_background quick-task matcher supports Hinglish commands and never truncates trailing conjunctions', () => {
  const html = fs.readFileSync(path.join(root, 'frontend/public/wake_background.html'), 'utf8');
  const fastFn = html.match(/function isFastLiveControl[\s\S]*?\n  \}/);
  const quickFn = html.match(/function isQuickTask[\s\S]*?\n  \}/);
  assert.ok(fastFn && quickFn, 'Expected isFastLiveControl and isQuickTask definitions');

  const loader = new Function(`
    var WAKE_NAME_RE = '(?:nova|noah|novah)';
    var WAKE_PREFIX_WORDS = '(?:hey|hay|hi|hello|ok|okay|wake\\\\s*up)';
    var WAKE_PREFIX_RE = new RegExp('^(?:(?:' + WAKE_PREFIX_WORDS + '\\\\s+)*' + WAKE_NAME_RE + ')(?=$|[\\\\s,.!?:;])[\\\\s,.!?:;]*', 'i');
    ${fastFn[0]}
    ${quickFn[0]}
    return { isQuickTask, isFastLiveControl };
  `);
  const { isQuickTask } = loader();

  assert.equal(isQuickTask('volume badhao'), true);
  assert.equal(isQuickTask('awaaz kam karo'), true);
  assert.equal(isQuickTask('battery kitni hai'), true);
  assert.equal(isQuickTask('bluetooth status batao'), true);
  assert.equal(isQuickTask('chautha video chalao'), true);
  assert.equal(isQuickTask('scroll down'), true);

  // Incomplete pauses with trailing conjunctions must stay on long timeout (false here)
  assert.equal(isQuickTask('YouTube kholo aur'), false);
  assert.equal(isQuickTask('aur'), false);
  assert.equal(isQuickTask('Bluetooth on karo and'), false);
  assert.equal(isQuickTask('coffee website banao phir'), false);
});

test('wake_background fixes muted track loop, sleep stall shadowing, REST STT fallback, and node teardown', () => {
  const html = fs.readFileSync(path.join(root, 'frontend/public/wake_background.html'), 'utf8');
  assert.ok(html.includes("tracks.some(track => track.readyState === 'live' && track.enabled)"), 'Must ignore muted bit in reinit check');
  assert.ok(html.indexOf('Date.now() - lastAudioFrameAt > 8000') < html.indexOf("audioContext.state === 'suspended'\n    ) {\n      audioContext.resume") ||
    html.indexOf('Date.now() - lastAudioFrameAt > 8000') < html.indexOf("else if (audioContext.state === 'suspended')"), 'Stall check must precede suspended resume');
  assert.ok(html.includes('hasSustainedSpeech(pcmChunks, sampleRate)'), 'Must fallback to REST STT when WS final empty on sustained speech');
  assert.ok(html.includes('processorNode.disconnect()'), 'Must disconnect ScriptProcessorNode on cleanup');
  assert.ok(html.includes("wake:system-resume"), 'Must handle wake:system-resume recovery');
});

test('wake_overlay retains FINALIZING transcripts and #research-reader in Live Mode without stealing focus', () => {
  const overlayHtml = fs.readFileSync(path.join(root, 'frontend/public/wake_overlay.html'), 'utf8');
  const overlayWin = fs.readFileSync(path.join(root, 'frontend/desktop/window/wake_overlay.cjs'), 'utf8');

  assert.match(overlayHtml, /CAPTURE_STATES = new Set\(\[[^\]]*'FINALIZING'/);
  assert.ok(!overlayHtml.includes('data?.isPartial || data?.finalAnswer'), 'isPartial must not hide #research-reader');
  assert.ok(overlayWin.includes('showInactive()'), 'Overlay must use showInactive() to preserve foreground window focus');
  assert.ok(!overlayWin.includes("data?.isPartial || ['COLLAPSING'"), 'Overlay window height must not snap to 0 on partial speech');
});

test('ipc, tray, python timeout, command executor, and voice manager contracts are wired cleanly', () => {
  const ipc = fs.readFileSync(path.join(root, 'frontend/desktop/ipc/index.cjs'), 'utf8');
  const preload = fs.readFileSync(path.join(root, 'frontend/desktop/preload/wake_preload.cjs'), 'utf8');
  const main = fs.readFileSync(path.join(root, 'frontend/desktop/main/index.cjs'), 'utf8');
  const backendSvc = fs.readFileSync(path.join(root, 'frontend/desktop/services/python_backend.cjs'), 'utf8');
  const execSvc = fs.readFileSync(path.join(root, 'frontend/desktop/services/command_executor.cjs'), 'utf8');

  assert.ok(ipc.includes("ipcMain.on('wake:nova-speaking-done'"), 'Must handle wake:nova-speaking-done');
  assert.ok(ipc.includes("ipcMain.handle('wake:stt-transcribe'"), 'Must bridge authenticated wake STT transcribe');
  assert.ok(preload.includes("'wake:stt-transcribe'") && preload.includes("'wake:system-resume'"));
  assert.ok(main.includes("sendToWakeBackground('wake:system-resume'") && main.includes('stateData.statusLabel'));
  assert.ok(!backendSvc.includes('waitForBackendReady = async (retries = 20, delay = 500)'), 'Cold backend readiness must allow >10s');
  assert.ok(execSvc.includes('playback?.cancelled && !wakeLifecycle.isLiveMode'), 'Cancelled speech must not display ERROR');
  assert.ok(execSvc.includes('res.statusCode >= 400'), 'HTTP >=400 detail must be parsed and surfaced');
  assert.ok(execSvc.includes('taskSuccess: resultSuccess'), 'Failed backend result must propagate to overlay state');
});
