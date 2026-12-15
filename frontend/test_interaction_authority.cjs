'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const { WakeLifecycleController } = require('./desktop/services/wake_lifecycle.cjs');
const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
const quiet = { log() {}, warn() {}, error() {} };

function fixture() {
  const lifecycle = new WakeLifecycleController();
  const calls = [], requests = [];
  let spoken = 0;
  const utterances = [];
  const voice = { stopCurrentSpeech() {}, speak(text, done, options) { spoken++; utterances.push({text, done, options}); } };
  const http = { request(url, options, callback) {
    const request = new EventEmitter();
    Object.assign(request, { url, callback, write() {}, end() {}, destroy() { this.destroyed = true; } });
    requests.push(request);
    return request;
  } };
  const module = { exports: {} };
  vm.runInNewContext(read('desktop/services/command_executor.cjs'), {
    module, console: quiet, Buffer, setTimeout, clearTimeout,
    require: name => name === 'http' ? http : name.endsWith('nova_voice_manager.cjs') ? voice :
      name.endsWith('wake_lifecycle.cjs') ? { wakeLifecycle: lifecycle } : require(name),
  });
  const executor = module.exports;
  const bridge = { sendToOverlay: (...args) => calls.push(args), hideOverlay() {},
    showOverlay: () => calls.push('show'), resetVoiceSession: executor.resetVoiceSession,
    sendToBackground: (...args) => calls.push(args) };
  lifecycle.init(bridge);
  return { lifecycle, executor, bridge, requests, calls, utterances, spoken: () => spoken };
}

for (const [command, progress] of [['Research India semiconductor', 'Sources check kar rahi hoon.'], ['Coffee website banao', 'Task ka plan check kar rahi hoon.']]) {
  test(command + ' keeps the wake session until final playback', async () => {
    const f = fixture();
    f.lifecycle.onWakeDetected({wakePhrase:'Nova', sessionId:'active'});
    await f.executor.executeCommand(command, f.bridge, {sessionId:'active'});
    const res = new EventEmitter();
    res.statusCode = 200;
    f.requests[0].callback(res);
    const emit = event => res.emit('data', Buffer.from('data: ' + JSON.stringify(event) + '\n\n'));
    emit({type:'task_progress',text:progress});
    await new Promise(resolve => setTimeout(resolve,950));
    assert.equal(f.utterances[0].text,progress);
    f.utterances[0].done({success:true});
    f.lifecycle.onSpeakingDone();
    f.lifecycle.endInteractionSession({reason:'SILENCE_TIMEOUT'});
    assert.equal(f.lifecycle.isSessionActive('active'),true);
    assert.ok(!f.requests[0].destroyed);
    emit({type:'done',full_text:'Final result'});
    res.emit('end');
    assert.equal(f.utterances[1].text,'Final result');
    f.lifecycle.onSpeakingDone();
    assert.equal(f.lifecycle.commandInFlight,true);
    f.utterances[1].done({success:false});
    assert.equal(f.lifecycle.commandInFlight,false);
    assert.equal(f.lifecycle.isSessionActive('active'),true);
    f.lifecycle.endInteractionSession({reason:'DISMISS_BTN'});
  });
}

test('website input keeps Nova-prefixed project names; interrupted tasks report once', async () => {
  const f = fixture();
  const command = 'NovaSiteCheck naam ka folder banao aur usme website banao';
  assert.equal(f.executor.cleanCommandText(command), command);
  assert.equal(f.executor.cleanCommandText('Hey Nova, ' + command), command);
  f.lifecycle.onWakeDetected({ wakePhrase: 'Nova', sessionId: 'site' });
  await f.executor.executeCommand(command, f.bridge, {sessionId: 'site'});
  const req = f.requests[0], res = new EventEmitter();
  res.statusCode = 200;
  req.callback(res);
  res.emit('data', Buffer.from('data: {"type":"sentence","text":"Working"}\n\n'));
  res.emit('end');
  req.emit('error', new Error('disconnected'));
  assert.equal(f.spoken(), 1);
  assert.ok(f.calls.some(call => call[1]?.text?.includes('final result nahi mila')));
  f.lifecycle.endInteractionSession({ reason: 'DISMISS_BTN' });
});

test('old speech settling timer cannot reopen capture during a newer utterance', () => {
  const html = read('public/wake_background.html');
  const source = html.slice(html.indexOf('var aecWatchdog = null;'), html.indexOf('// Live Mode state synchronization'));
  const handlers = {}, timers = [];
  const context = vm.createContext({
    window: { __novaWakeIPC: { on: (name, fn) => { handlers[name] = fn; } } },
    log() {}, setTimeout: (fn, ms) => { timers.push({fn, ms}); }, clearTimeout() {},
    isSpeaking: false, isCapturing: false, activePcm: [], captureGeneration: 1,
    activeMp3Audio: null, activePuterAudio: null, preRoll: [], bargeInCandidateFrames: 0,
    runningNoiseFloor: 0.012, isLiveModeActive: true, isCommandCaptureActive: false,
    isPaused: false, wakeWs: null, sendToMain() {},
  });
  vm.runInContext(source, context);
  handlers['wake:nova-speaking-done']();
  handlers['wake:nova-speaking-start']();
  timers.find(t => t.ms === 350).fn();
  assert.equal(context.isSpeaking, true);
  assert.equal(context.isCommandCaptureActive, false);
  handlers['wake:nova-speaking-done']();
  timers.at(-1).fn();
  assert.equal(context.isSpeaking, false);
  assert.equal(context.isCommandCaptureActive, true);
});

test('ambient/late TTS and Live toggle cannot authorize a standby interaction', () => {
  const f = fixture();
  f.lifecycle.onSpeakingStart();
  f.lifecycle.onSpeakingDone({ isLive: true });
  f.lifecycle.setLiveMode(true);
  assert.equal(f.lifecycle.onWakeDetected({ wakePhrase: 'background noise' }), false);
  for (const wakePhrase of ['noahs', 'hey', 'wake up', 'wack up', '']) {
    assert.equal(f.lifecycle.onWakeDetected({ wakePhrase }), false);
  }
  assert.equal(f.lifecycle.onWakeDetected({ wakePhrase: 'Nova', rawText: 'we mentioned noah' }), false);
  assert.equal(f.lifecycle.getState(), 'ARMED');
  assert.equal(f.lifecycle.isSessionActive(), false);
  assert.equal(f.calls.length, 0);
});

test('Noah aliases authorize canonical wake but never self TTS', () => {
  for (const rawText of ['noah', 'hey noah', 'novah', 'wack up noah', 'हे नोआ']) {
    const f = fixture();
    assert.equal(f.lifecycle.onWakeDetected({ wakePhrase: 'Nova', rawText, sessionId: rawText }), true);
    assert.equal(f.lifecycle.isSessionActive(rawText), true);
    f.lifecycle.onSpeakingStart();
    assert.equal(f.lifecycle.onWakeDetected({ wakePhrase: 'Noah', rawText: 'noah' }), false);
    f.lifecycle.endInteractionSession({ reason: 'DISMISS_BTN' });
  }
});

test('Close revokes Live authority synchronously; late stream cannot speak, replay or reopen', async () => {
  const f = fixture();
  f.lifecycle.onWakeDetected({ wakePhrase: 'Hey Nova', sessionId: 'old' });
  f.lifecycle.setLiveMode(true);
  await f.executor.executeCommand('Calculator kholo', f.bridge, { isLiveMode: true, sessionId: 'old' });
  const req = f.requests[0];
  const response = new EventEmitter();
  response.statusCode = 200;
  req.callback(response);
  f.lifecycle.endInteractionSession({ reason: 'DISMISS_BTN' });
  assert.equal(f.lifecycle.currentSessionId, null);
  assert.equal(f.lifecycle.isLiveMode, false);
  assert.equal(req.destroyed, true);
  assert.ok(f.calls.some(x => x[0] === 'wake:reset-to-standby'));
  const count = f.calls.length;
  response.emit('data', Buffer.from('data: {"type":"done","full_text":"Done"}\n\n'));
  response.emit('end');
  response.emit('error', new Error('late response'));
  req.emit('error', new Error('socket closed'));
  assert.equal(f.calls.length, count);
  assert.equal(f.spoken(), 0);
  assert.equal(f.requests.filter(r => r.url.endsWith('/api/chat')).length, 0);
  await new Promise(r => setTimeout(r, 600));
  assert.equal(f.lifecycle.getState(), 'ARMED');
  f.lifecycle.onWakeDetected({ wakePhrase: 'Nova', sessionId: 'new' });
  await f.executor.executeCommand('old late command', f.bridge, { sessionId: 'old' });
  assert.equal(f.requests.length, 2); // stream + close notification only
  assert.equal(f.lifecycle.isSessionActive('new'), true);
  f.lifecycle.endInteractionSession({ reason: 'DISMISS_BTN' });
});

test('stream interruption never replays an already dispatched computer action', async () => {
  const f = fixture();
  f.lifecycle.onWakeDetected({ wakePhrase: 'Nova', sessionId: 'retry-test' });
  await f.executor.executeCommand('Calculator kholo', f.bridge, { sessionId: 'retry-test' });
  f.requests[0].emit('error', new Error('connection reset after execution'));
  assert.equal(f.requests.length, 1);
  f.lifecycle.endInteractionSession({ reason: 'DISMISS_BTN' });
});

test('Close while synthesis is pending discards late audio and never calls a fallback', async () => {
  const module = { exports: {} };
  let request, responseCallback, playback = 0, fallback = 0, visible = true;
  const background = { sendTtsStop() {}, notifySpeakingStart() {}, notifySpeakingDone() {},
    getWakeBackgroundWindow: () => ({}), sendPlayMp3: () => playback++, sendPuterSpeak: () => fallback++ };
  vm.runInNewContext(read('desktop/services/nova_voice_manager.cjs'), {
    module, console: quiet, Buffer, setTimeout, clearTimeout, setInterval, clearInterval, __dirname,
    process: { env: { NOVA_TTS_PROVIDER: 'edge-tts' } },
    require: name => name === 'electron' ? { BrowserWindow: { getAllWindows: () => [{ isDestroyed: () => false, isVisible: () => visible, isMinimized: () => false, webContents: { getURL: () => 'wake_overlay.html' } }] } } : name === 'fs' ? { existsSync: () => false } : name === 'http' ? {
      request(url, options, callback) {
        responseCallback = callback;
        request = new EventEmitter();
        Object.assign(request, { write() {}, end() {}, destroy() { this.destroyed = true; } });
        return request;
      },
    } : name.endsWith('wake_background.cjs') ? background :
      name.endsWith('wake_lifecycle.cjs') ? { wakeLifecycle: { isSessionActive: () => true } } : require(name),
  });
  const voice = module.exports;
  visible = false;
  let hidden;
  await voice.speak('Hidden must stay silent', result => { hidden = result; });
  assert.equal(hidden.reason, 'nova_hidden');
  assert.equal(request, undefined);
  visible = true;
  const pending = voice.speak('Test pending synthesis');
  voice.stopCurrentSpeech();
  assert.equal(request.destroyed, true);
  const response = new EventEmitter();
  response.statusCode = 200;
  responseCallback(response);
  response.emit('data', Buffer.alloc(500));
  response.emit('end');
  await pending;
  assert.equal(playback, 0);
  assert.equal(fallback, 0);
  let outcome;
  const failed = voice.speak('Canonical provider unavailable', result => { outcome = result; });
  responseCallback({ statusCode: 503, resume() {} });
  await failed;
  assert.equal(outcome.success, false);
  assert.equal(outcome.status, 'DEGRADED');
  assert.equal(fallback, 0, 'an unavailable canonical voice must not switch providers');
});
