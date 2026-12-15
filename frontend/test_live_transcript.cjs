'use strict';

// Run with node --test test_live_transcript.cjs. No microphone/network/OS actions.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const read = file => fs.readFileSync(path.join(__dirname, file), 'utf8');
const script = file => read(file).match(/<script>([\s\S]*?)<\/script>/)[1];
const quiet = { log() {}, warn() {}, error() {} };

function setup() {
  const ipc = new EventEmitter();
  ipc.handle = () => {};
  const calls = [];
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) {
      const classes = new Set();
      elements.set(id, {
        textContent: id === 'transcript-text' ? 'Listening for command...' : '',
        style: {}, scrollTop: 0, scrollHeight: 48, clientHeight: 48,
        classList: { add: x => classes.add(x), remove: x => classes.delete(x),
          contains: x => classes.has(x), toggle() {} },
        setAttribute() {}, addEventListener() {}, getContext: () => ({}),
      });
    }
    return elements.get(id);
  }
  const callbacks = {};
  const registrations = {};
  const frames = new Map();
  let frameId = 0;
  const renderer = vm.createContext({
    window: { devicePixelRatio: 1, novaDesktop: new Proxy({}, {
      get: (_, name) => callback => {
        registrations[name] = (registrations[name] || 0) + 1;
        callbacks[name] = callback;
      },
    }) },
    document: { getElementById: element, querySelectorAll: () => [] },
    requestAnimationFrame: fn => { frames.set(++frameId, fn); return frameId; },
    cancelAnimationFrame: id => frames.delete(id),
  });
  vm.runInContext(read('public/wake-orb.js'), renderer);
  vm.runInContext(script('public/wake_overlay.html'), renderer);
  const channels = {
    'overlay:setState': 'onOverlayStateUpdate',
    'overlay:setTranscript': 'onOverlayTranscriptUpdate',
    'overlay:setVadState': 'onOverlayVadUpdate',
    'overlay:setLiveMode': 'onOverlayLiveModeUpdate',
  };
  const sendToOverlay = (channel, data) => callbacks[channels[channel]]?.(data);
  const lifecycle = {
    init() {}, resetSessionWatchdog() {}, clearSessionWatchdog() {},
    getState: () => 'INTERACTION', onWakeDetected: () => true,
    isSessionActive: () => true,
  };
  const mainModule = { exports: {} };
  vm.runInNewContext(read('desktop/ipc/index.cjs'), {
    module: mainModule, console: quiet,
    require: name => {
      if (name === 'electron') return { ipcMain: ipc, app: {}, BrowserWindow: {} };
      if (name.endsWith('/wake_lifecycle.cjs')) return { wakeLifecycle: lifecycle };
      if (name.endsWith('/wake_overlay.cjs')) return { sendToOverlay };
      if (name.endsWith('/command_executor.cjs')) return { executeCommand: text => calls.push(text) };
      if (name.endsWith('/wake_background.cjs') || name.endsWith('/nova_voice_manager.cjs')) return {};
      return require(name);
    },
  });
  mainModule.exports.registerIpcHandlers(null);
  let bridge;
  vm.runInNewContext(read('desktop/preload/wake_preload.cjs'), {
    require: () => ({
      contextBridge: { exposeInMainWorld: (_, value) => { bridge = value; } },
        ipcRenderer: { sendSync: () => 8000, send: (channel, data) => ipc.emit(channel, {}, { sessionId: 'test', ...data }), on() {} },
    }),
  });
  return { bridge, ipc, calls, callbacks, registrations, element, frames, sendToOverlay,
    text: () => element('transcript-text').textContent };
}

test('real preload and main IPC deliver partials only to NBR; final alone executes', () => {
  const h = setup();
  assert.equal(h.text(), 'Listening for command...');
  for (const text of ['Nova', 'Nova YouTube', 'Nova YouTube kholo aur Jethalal search karo']) {
    h.bridge.send('wake:partial-transcript', { text });
    assert.equal(h.text(), text);
    assert.deepEqual(h.calls, []);
  }
  h.bridge.send('wake:vad-state', { state: 'WAITING_FOR_ENDPOINT', remainingMs: 2000 });
  h.bridge.send('wake:partial-transcript', { text: '' });
  assert.equal(h.text(), 'Nova YouTube kholo aur Jethalal search karo');
  h.bridge.send('wake:command-captured', { command: 'YouTube kholo aur Jethalal search karo' });
  assert.deepEqual(h.calls, ['YouTube kholo aur Jethalal search karo']);
  assert.equal(h.ipc.listenerCount('wake:partial-transcript'), 1);
});

test('twenty normal/Live interactions reset text without accumulating listeners or executing partials', () => {
  const h = setup();
  const initialRegistrations = { ...h.registrations };
  for (let turn = 0; turn < 20; turn++) {
    const live = turn >= 10;
    h.callbacks.onOverlayLiveModeUpdate({ isLive: live });
    if (!live) h.callbacks.onWakeOverlayShow();
    h.sendToOverlay('overlay:setState', { state: live ? 'LIVE_LISTENING' : 'LISTENING', command: '' });
    assert.equal(h.text(), 'Listening for command...');
    h.bridge.send('wake:partial-transcript', { text: 'Delete the' });
    assert.equal(h.calls.length, turn);
    h.bridge.send('wake:vad-state', { state: 'WAITING_FOR_ENDPOINT', remainingMs: 2000 });
    assert.equal(h.text(), 'Delete the');
    h.bridge.send('wake:partial-transcript', { text: `note ${turn}` });
    h.bridge.send('wake:command-captured', { command: `note ${turn}` });
    assert.equal(h.calls.length, turn + 1);
    assert.equal(h.calls[turn], `note ${turn}`);
    h.sendToOverlay('overlay:setState', { state: live ? 'LIVE_THINKING' : 'THINKING', command: `note ${turn}` });
    h.bridge.send('wake:partial-transcript', { text: 'late preview' });
    assert.equal(h.text(), `note ${turn}`);
  }
  assert.deepEqual(h.registrations, initialRegistrations);
  assert.equal(h.ipc.listenerCount('wake:partial-transcript'), 1);
  assert.equal(h.registrations.onOverlayTranscriptUpdate, 1);
});

test('actual overlay preload subscriptions remove their IPC listeners on cleanup', () => {
  const rendererIpc = new EventEmitter();
  rendererIpc.sendSync = () => 8000;
  let api;
  vm.runInNewContext(read('desktop/preload/index.cjs'), {
    require: () => ({ contextBridge: { exposeInMainWorld: (_, value) => { api = value; } }, ipcRenderer: rendererIpc }),
  });
  let updates = 0;
  for (let mount = 0; mount < 20; mount++) {
    const unsubscribe = api.onOverlayTranscriptUpdate(() => updates++);
    assert.equal(rendererIpc.listenerCount('overlay:setTranscript'), 1);
    rendererIpc.emit('overlay:setTranscript', {}, { text: 'Nova' });
    unsubscribe();
    assert.equal(rendererIpc.listenerCount('overlay:setTranscript'), 0);
  }
  assert.equal(updates, 20);
});

test('short pauses preserve text; normal and Live turns reset explicitly', () => {
  const h = setup();
  h.bridge.send('wake:partial-transcript', { text: 'Nova YouTube' });
  h.bridge.send('wake:vad-state', { state: 'WAITING_FOR_ENDPOINT', remainingMs: 2500 });
  h.bridge.send('wake:vad-state', { state: 'USER_SPEAKING' });
  assert.equal(h.text(), 'Nova YouTube');
  h.sendToOverlay('overlay:setState', { state: 'THINKING', command: 'YouTube kholo' });
  h.bridge.send('wake:partial-transcript', { text: 'late partial must not overwrite final' });
  assert.equal(h.text(), 'YouTube kholo');
  h.sendToOverlay('overlay:setTranscript', { text: 'Checking the result' });
  assert.equal(h.text(), 'Checking the result');
  h.sendToOverlay('overlay:setState', { state: 'LIVE_LISTENING', command: '' });
  assert.equal(h.text(), 'Listening for command...');
  h.bridge.send('wake:partial-transcript', { text: 'Chrome me Instagram search karo' });
  assert.equal(h.text(), 'Chrome me Instagram search karo');
  h.sendToOverlay('overlay:setState', { state: 'LISTENING', rawText: '' });
  assert.equal(h.text(), 'Listening for command...');
});

test('visibility refresh preserves current speech and replies; explicit new turns still reset', () => {
  const h = setup();
  h.bridge.send('wake:partial-transcript', { text: 'Nova YouTube kholo' });
  h.callbacks.onWakeOverlayShow();
  assert.equal(h.text(), 'Nova YouTube kholo');
  h.sendToOverlay('overlay:setState', { state: 'SPEAKING', command: 'Here is your answer' });
  h.callbacks.onWakeOverlayShow();
  assert.equal(h.text(), 'Here is your answer');
  assert.equal(h.element('status-label').textContent, 'SPEAKING...');
  h.bridge.send('wake:partial-transcript', { text: 'late speech' });
  assert.equal(h.text(), 'Here is your answer');
  h.bridge.send('wake:detected', { command: '', rawText: 'hey nova' });
  assert.equal(h.text(), 'Listening for command...');
});

test('same-breath wake previews the actual recognizer text without stripping or executing it', () => {
  const h = setup();
  h.bridge.send('wake:detected', { command: 'YouTube kholo', rawText: 'nova YouTube kholo' });
  assert.equal(h.text(), 'nova YouTube kholo');
  assert.deepEqual(h.calls, []);
});

test('frequent long partials use one scroll frame, preserve script and never execute', () => {
  const h = setup();
  const text = 'Nova Desktop par CD naam ka folder banao usko VS Code me open karo aur usme Python calculator ka code likho';
  for (let i = 1; i <= text.length; i++) h.bridge.send('wake:partial-transcript', { text: text.slice(0, i) });
  assert.equal(h.text(), text);
  assert.equal(h.frames.size, 2); // Existing orb frame + at most one text scroll.
  assert.deepEqual(h.calls, []);
  h.bridge.send('wake:partial-transcript', { text: '  nova YouTube खोलो  ' });
  assert.equal(h.text(), 'nova YouTube खोलो');
});

test('long speech preserves pauses and uses REST only without stream finalization', async () => {
  for (const live of [false, true]) for (const streamed of [false,true]) {
    const h = setup();
    let socket;
    let now = 10000;
    let micCount = 0;
    let sttCount = 0;
    const modeMessages = [];
    const processor = { connect() {} };
    const listeners = {};
    class Socket {
      static OPEN = 1;
      static CONNECTING = 0;
      constructor() { socket = this; this.readyState = 1; }
      send(data) { if (typeof data === 'string') modeMessages.push(JSON.parse(data)); }
    }
    const context = vm.createContext({
      console: quiet, WebSocket: Socket,
      Date: class extends Date { static now() { return now; } },
      setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
      Blob, FormData, AbortSignal, btoa,
      fetch: async () => { sttCount++; return { ok: true, json: async () => ({ text: 'Open YouTube' }) }; },
      navigator: { mediaDevices: {
        async getUserMedia() { micCount++; return { getAudioTracks: () => [], getTracks: () => [] }; },
        addEventListener() {},
      } },
      document: { readyState: 'complete', addEventListener() {} },
      window: {
        __novaWakeIPC: { send: h.bridge.send, on: (channel, cb) => { listeners[channel] = cb; } },
        AudioContext: class {
          sampleRate = 16000;
          state = 'running';
          createMediaStreamSource() { return { connect() {} }; }
          createScriptProcessor() { return processor; }
        },
      },
    });
    vm.runInContext(script('public/wake_background.html'), context);
    await new Promise(resolve => setImmediate(resolve));
    socket.onopen();
    const message = data => socket.onmessage({ data: JSON.stringify(data) });
    if (streamed) message({event:'WAKE_ENGINE_READY',commandFinalization:true});
    message({ event: 'WAKE_DETECTED', wakePhrase: 'Hey Nova', rawText: 'hey nova', command: '', engine: 'VOSK_LOCAL_OFFLINE' });
    if (live) listeners['wake:set-live-mode']({ isLive: true });
    const commandMode = modeMessages.find(data => data.type === 'SET_MODE' && data.mode === 'COMMAND');
    assert.ok(commandMode);
    assert.equal(commandMode.preserveTranscript, true);
    const frame = (time, volume) => {
      now = time;
      processor.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(4096).fill(volume) } });
    };
    frame(10000, 0.12);
    message({ event: 'PARTIAL_TRANSCRIPT', rawText: 'nova mere liye website design karo', text: 'Formatted text must not win' });
    assert.equal(h.text(), 'nova mere liye website design karo');
    frame(12000, 0);
    assert.equal(h.text(), 'nova mere liye website design karo');
    assert.equal(sttCount, 0);
    frame(12500, 0.12);
    message({ event: 'PARTIAL_TRANSCRIPT', rawText: 'nova mere liye website design karo aur Jethalal', text: 'Formatted' });
    frame(16499, 0);
    assert.equal(sttCount, 0);
    assert.deepEqual(h.calls, []);
    frame(16500, 0);
    if (streamed) {
      const requests = modeMessages.filter(m => m.type==='FINALIZE');
      assert.equal(requests.length,1);
      const {requestId} = requests[0];
      message({event:'FINAL_TRANSCRIPT',requestId:requestId-1,rawText:'Stale command'});
      message({event:'FINAL_TRANSCRIPT',requestId,rawText:'Nova website design karo'});
      message({event:'FINAL_TRANSCRIPT',requestId,rawText:'Duplicate'});
    }
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(sttCount, streamed ? 0 : 1);
    assert.deepEqual(h.calls, [streamed ? 'website design karo' : 'Open YouTube']);
    assert.equal(micCount, 1);
  }
});
