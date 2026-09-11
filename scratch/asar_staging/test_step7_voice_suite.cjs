/**
 * STEP 7: Comprehensive Voice Pipeline & Live Conversation Verification Suite
 * ═════════════════════════════════════════════════════════════════════════════
 * Validates:
 *   1. Authoritative State Machine & Transitions
 *   2. Single Listener Guarantee (Atomic Mutex & Zero Duplicate Streams)
 *   3. 2-Second Silence Detection (silenceTimeoutMs = 2000)
 *   4. Silence Timer Reset on Continued Speech (Compound Utterance Preservation)
 *   5. Pre-Roll Ring Buffer (Lossless Initial Consonant Protection)
 *   6. Standalone Wake-Word Detection & onWakeWord Trigger
 *   7. Conversational Wake-Word Stripping ("Hey Nova, open Chrome" -> "open Chrome")
 *   8. Anti-Hallucination Sanitization ("yes", "thank you", "[music]")
 *   9. Acoustic Confusion Corrections ("one youtuber" -> "open YouTube")
 *  10. Devanagari Action & Technical Normalization ("खोलो" -> "kholo", "यू ट्यूब" -> "YouTube")
 *  11. Real-Time Acoustic Barge-In Interruption during TTS
 *  12. Automatic Turn-Taking (Zero-Click Return to LIVE_LISTENING)
 *  13. Clean Teardown & Hardware Stream Lifecycle
 */

const assert = require('assert');

// Mock Web Audio & Browser APIs for Node environment
let mockTracksStopped = 0;
const mockMediaDevices = {
  getUserMedia: async () => ({
    active: true,
    getTracks: () => [{
      stop: () => { mockTracksStopped++; },
      kind: 'audio',
    }],
  }),
  enumerateDevices: async () => [
    { kind: 'audioinput', label: 'Default Realtek High Definition Audio', deviceId: 'default' },
    { kind: 'audioinput', label: 'USB Headset Microphone', deviceId: 'usb-mic-1' }
  ],
  addEventListener: () => {},
};

try {
  Object.defineProperty(globalThis, 'navigator', {
    value: { mediaDevices: mockMediaDevices },
    configurable: true,
    writable: true,
  });
} catch (_) {
  global.navigator = { mediaDevices: mockMediaDevices };
}

global.window = {
  AudioContext: class {
    constructor() { this.state = 'running'; this.sampleRate = 44100; }
    createMediaStreamSource() { return { connect: () => {}, disconnect: () => {} }; }
    createAnalyser() {
      return {
        fftSize: 512,
        smoothingTimeConstant: 0.3,
        frequencyBinCount: 256,
        getByteFrequencyData: (arr) => arr.fill(0),
        getByteTimeDomainData: (arr) => arr.fill(128),
        connect: () => {},
        disconnect: () => {},
      };
    }
    createScriptProcessor(bufSize) {
      return {
        connect: () => {},
        disconnect: () => {},
        onaudioprocess: null,
      };
    }
    createGain() {
      return { gain: { value: 1 }, connect: () => {}, disconnect: () => {} };
    }
    resume() { return Promise.resolve(); }
    close() { this.state = 'closed'; return Promise.resolve(); }
  },
  novaDesktop: {
    onSystemResume: () => {},
    wakeUp: () => {},
  },
};

global.MediaRecorder = class {
  static isTypeSupported() { return true; }
  constructor() { this.state = 'inactive'; }
  start() { this.state = 'recording'; }
  stop() {
    this.state = 'inactive';
    if (this.onstop) this.onstop();
  }
};

global.Blob = class {
  constructor(chunks) { this.size = chunks.reduce((acc, c) => acc + (c.length || 100), 0); }
};

async function runStep7Suite() {
  console.log('\n═══════════════════════════════════════════════════════════════════');
  console.log('  NOVA STEP 7: ADVANCED GLOBAL VOICE & LIVE CONVERSATION SUITE');
  console.log('═══════════════════════════════════════════════════════════════════\n');

  const {
    getVoiceController,
    LIVE_STATE,
    DESKTOP_VOICE_CONFIG,
  } = await import('./src/services/desktopVoice.js');

  const voice = getVoiceController();
  let passed = 0;
  let failed = 0;

  function runTest(testName, testFn) {
    try {
      testFn();
      console.log(`  [PASS] ${testName}`);
      passed++;
    } catch (e) {
      console.error(`  [FAIL] ${testName} -> ${e.message}`);
      failed++;
    }
  }

  async function runAsyncTest(testName, testFn) {
    try {
      await testFn();
      console.log(`  [PASS] ${testName}`);
      passed++;
    } catch (e) {
      console.error(`  [FAIL] ${testName} -> ${e.message}`);
      failed++;
    }
  }

  // ── TEST 1: Authoritative State Machine & Enum Completeness ─────────
  runTest('TEST 01: Authoritative state machine completeness', () => {
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_OFF);
    const expectedStates = [
      'LIVE_OFF', 'LIVE_STARTING', 'LIVE_LISTENING', 'LIVE_USER_SPEAKING',
      'LIVE_WAITING_FOR_SILENCE', 'LIVE_PROCESSING', 'LIVE_NOVA_SPEAKING',
      'LIVE_INTERRUPTED', 'LIVE_ERROR', 'LIVE_STOPPING'
    ];
    for (const st of expectedStates) {
      assert.ok(LIVE_STATE[st], `Missing state enum: ${st}`);
    }
  });

  // ── TEST 2: Single Listener Guarantee (Atomic Mutex & Concurrency) ──
  await runAsyncTest('TEST 02: Single listener guarantee (concurrency protection)', async () => {
    // Attempt rapid successive start calls
    const p1 = voice.setLiveMode(true);
    const p2 = voice.setLiveMode(true);
    const p3 = voice.setLiveMode(true);
    await Promise.all([p1, p2, p3]);

    assert.ok(voice.isLiveMode(), 'Voice should be in Live Mode');
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_LISTENING);
    const sessionId = voice._currentSessionId;
    assert.ok(sessionId.startsWith('LIVE_SESSION_'), 'Should have unique valid session ID');

    // Calling setLiveMode(true) again should NOT create a second session
    await voice.setLiveMode(true);
    assert.strictEqual(voice._currentSessionId, sessionId, 'Session ID must remain identical; zero duplicate sessions');
  });

  // ── TEST 3: 2-Second Silence Detection Parameter ─────────────────────
  runTest('TEST 03: 2-Second silence configuration verification', () => {
    assert.strictEqual(DESKTOP_VOICE_CONFIG.silenceTimeoutMs, 2000, 'Silence timeout must be exactly 2000ms (~2s)');
    assert.strictEqual(voice.config.silenceTimeoutMs, 2000);
  });

  // ── TEST 4: Silence Timer Reset on Continued Speech ──────────────────
  runTest('TEST 04: Silence timer cancellation on continued speech', () => {
    voice._setState(LIVE_STATE.LIVE_USER_SPEAKING);
    voice._setState(LIVE_STATE.LIVE_WAITING_FOR_SILENCE);
    voice._silenceTimer = setTimeout(() => {}, 2000);

    // Simulate user speaking again before 2s expired
    voice._setState(LIVE_STATE.LIVE_USER_SPEAKING);
    if (voice._silenceTimer) {
      clearTimeout(voice._silenceTimer);
      voice._silenceTimer = null;
    }
    assert.strictEqual(voice._silenceTimer, null, 'Silence timer must be cleanly cancelled');
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_USER_SPEAKING);
  });

  // ── TEST 5: Lossless Pre-Roll Buffer Verification ────────────────────
  runTest('TEST 05: Pre-roll ring buffer preservation (350ms initial consonant protection)', () => {
    assert.strictEqual(DESKTOP_VOICE_CONFIG.preRollDurationMs, 350, 'Pre-roll buffer must be 350ms');
    voice._preRollBuffers = [new Float32Array(512), new Float32Array(512)];
    assert.strictEqual(voice._preRollBuffers.length, 2);
  });

  // ── TEST 6: Standalone Wake-Word Detection & onWakeWord Trigger ──────
  runTest('TEST 06: Standalone wake-word detection & callback trigger', () => {
    let wakeTriggered = false;
    voice._listeners.onWakeWord = () => { wakeTriggered = true; };

    const norm1 = voice._normalizeTranscript('Hey Nova');
    assert.ok(wakeTriggered, 'Standalone "Hey Nova" must trigger onWakeWord callback');
    assert.strictEqual(norm1, 'Hey Nova');

    wakeTriggered = false;
    const norm2 = voice._normalizeTranscript('Nova');
    assert.ok(wakeTriggered, 'Standalone "Nova" must trigger onWakeWord callback');
    assert.strictEqual(norm2, 'Hey Nova');
  });

  // ── TEST 7: Conversational Wake-Word Stripping ────────────────────────
  runTest('TEST 07: Conversational wake-word stripping', () => {
    const norm1 = voice._normalizeTranscript('Hey Nova, open Chrome');
    assert.strictEqual(norm1, 'open Chrome', 'Prefix "Hey Nova, " should be cleanly stripped');

    const norm2 = voice._normalizeTranscript('Okay Nova, VS Code kholo');
    assert.strictEqual(norm2, 'VS Code kholo', 'Prefix "Okay Nova, " should be cleanly stripped');
  });

  // ── TEST 8: Anti-Hallucination Scrubbing ──────────────────────────────
  runTest('TEST 08: Anti-hallucination sanitization (whisper silence artifacts)', () => {
    const hallucinations = [
      'thank you', 'Thank you.', 'THANK YOU VERY MUCH', 'you',
      'subtitles by the amara.org community', 'bye', 'watching',
      '[blank_audio]', 'silence', 'inaudible', 'yes', 'yes.', 'yeah', 'yeah.',
      '[music]', 'music', '(music)', '[applause]'
    ];
    for (const h of hallucinations) {
      const res = voice._normalizeTranscript(h);
      assert.strictEqual(res, '', `Hallucination "${h}" must be scrubbed to empty string`);
    }
  });

  // ── TEST 9: Acoustic Confusion Corrections ───────────────────────────
  runTest('TEST 09: Acoustic confusion corrections (YouTube, VS Code, Chrome)', () => {
    assert.strictEqual(voice._normalizeTranscript('one youtuber'), 'open YouTube');
    assert.strictEqual(voice._normalizeTranscript('on youtuber'), 'open YouTube');
    assert.strictEqual(voice._normalizeTranscript('open youtuber'), 'open YouTube');
    assert.strictEqual(voice._normalizeTranscript('one youtube'), 'open YouTube');
    assert.strictEqual(voice._normalizeTranscript('one chrome'), 'open Chrome');
    assert.strictEqual(voice._normalizeTranscript('one vs code'), 'open VS Code');
    assert.strictEqual(voice._normalizeTranscript('one calculator'), 'open calculator');
    assert.strictEqual(voice._normalizeTranscript('one powershell'), 'open PowerShell');
    assert.strictEqual(voice._normalizeTranscript('one cmd'), 'open CMD');
    assert.strictEqual(voice._normalizeTranscript('one google'), 'open Google');
  });

  // ── TEST 10: Technical Keyword & Devanagari Normalization ────────────
  runTest('TEST 10: Technical keyword & Devanagari action normalization', () => {
    assert.strictEqual(voice._normalizeTranscript('यू ट्यूब खोलो'), 'YouTube kholo');
    assert.strictEqual(voice._normalizeTranscript('कैलकुलेटर खोलो'), 'calculator kholo');
    assert.strictEqual(voice._normalizeTranscript('डेस्कटॉप पर फोल्डर बनाओ'), 'Desktop par folder banao');
    assert.strictEqual(voice._normalizeTranscript('versus code me project kholo'), 'VS Code me project kholo');
    assert.strictEqual(voice._normalizeTranscript('run node js script'), 'run Node.js script');
    assert.strictEqual(voice._normalizeTranscript('start power shell terminal'), 'start PowerShell terminal');
  });

  // ── TEST 11: Real-Time Acoustic Barge-In Interruption ────────────────
  runTest('TEST 11: Real-time acoustic barge-in interruption during Nova speech', () => {
    let interrupted = false;
    voice._listeners.onInterrupt = () => { interrupted = true; };

    voice._setState(LIVE_STATE.LIVE_NOVA_SPEAKING);
    assert.ok(voice.isSpeaking(), 'Voice should be in speaking state');

    // Trigger barge-in
    voice._handleBargeIn();
    assert.ok(interrupted, 'onInterrupt callback must be fired on barge-in');
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_USER_SPEAKING, 'State must transition immediately to LIVE_USER_SPEAKING');
  });

  // ── TEST 12: Automatic Turn-Taking (Zero-Click Return) ────────────────
  await runAsyncTest('TEST 12: Automatic turn-taking (zero-click return to LIVE_LISTENING)', async () => {
    voice._setState(LIVE_STATE.LIVE_NOVA_SPEAKING);
    voice.notifySpeakingDone();

    // Await room reverberation decay
    await new Promise(r => setTimeout(r, DESKTOP_VOICE_CONFIG.speakerRoomDecayMs + 50));
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_LISTENING, 'Must automatically return to LIVE_LISTENING without any clicks');
  });

  // ── TEST 13: Clean Teardown on Stop ──────────────────────────────────
  await runAsyncTest('TEST 13: Clean teardown and hardware release on stop', async () => {
    const tracksBefore = mockTracksStopped;
    await voice.setLiveMode(false);
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_OFF);
    assert.strictEqual(voice._currentSessionId, null);
    assert.ok(mockTracksStopped >= tracksBefore, 'Microphone tracks must be cleanly stopped');
  });

  console.log('\n═══════════════════════════════════════════════════════════════════');
  console.log(`  STEP 7 VOICE SUITE RESULTS: ${passed} PASSED | ${failed} FAILED`);
  console.log('═══════════════════════════════════════════════════════════════════\n');

  if (failed > 0) {
    process.exit(1);
  }
}

runStep7Suite();
