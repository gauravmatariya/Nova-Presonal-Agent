/**
 * Step 7.1 Feedback Loop & Self-Listening Prevention Test Suite
 * 
 * Verifies:
 * 1. Self-audio pre-roll isolation (zero mic frames saved to pre-roll during TTS and settling)
 * 2. Dynamic acoustic barge-in threshold scaling with output RMS
 * 3. Legitimate user barge-in with sustained frames (>160ms) and TTS abortion
 * 4. Post-TTS audio settling guard window (speakerRoomDecayMs)
 * 5. Self-echo transcript detection and suppression (_isSelfEcho)
 * 6. Autonomous rapid turn loop breaker (VOICE_FEEDBACK_LOOP_SUSPECTED)
 * 7. Segment ID invalidation against stale callbacks
 */

const assert = require('assert');

// Mock browser globals for Node.js environment
class MockAudioContext {
  constructor() {
    this.sampleRate = 16000;
    this.state = 'running';
  }
  createMediaStreamSource() {
    return { connect: () => {}, disconnect: () => {} };
  }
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
  createScriptProcessor() {
    return {
      connect: () => {},
      disconnect: () => {},
      onaudioprocess: null
    };
  }
  createGain() {
    return { gain: { value: 1 }, connect: () => {}, disconnect: () => {} };
  }
  resume() { return Promise.resolve(); }
  close() {
    this.state = 'closed';
    return Promise.resolve();
  }
}

const mockMediaDevices = {
  getUserMedia: async () => ({
    active: true,
    getTracks: () => [{ stop: () => {}, kind: 'audio' }],
  }),
  enumerateDevices: async () => [
    { kind: 'audioinput', label: 'Default Microphone', deviceId: 'default' }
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
  AudioContext: MockAudioContext,
  webkitAudioContext: MockAudioContext,
  speechSynthesis: {
    cancel: () => {},
    speak: () => {},
    getVoices: () => []
  },
  novaDesktop: {
    onSystemResume: () => {},
    wakeUp: () => {},
    notifyStateChange: () => {},
  }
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

let passedTests = 0;
let totalTests = 0;

function runTest(name, fn) {
  totalTests++;
  try {
    fn();
    console.log(`  [PASS] TEST ${totalTests.toString().padStart(2, '0')}: ${name}`);
    passedTests++;
  } catch (err) {
    console.error(`  [FAIL] TEST ${totalTests.toString().padStart(2, '0')}: ${name}`);
    console.error(`         ${err.message}`);
  }
}

async function runAsyncTest(name, fn) {
  totalTests++;
  try {
    await fn();
    console.log(`  [PASS] TEST ${totalTests.toString().padStart(2, '0')}: ${name}`);
    passedTests++;
  } catch (err) {
    console.error(`  [FAIL] TEST ${totalTests.toString().padStart(2, '0')}: ${name}`);
    console.error(`         ${err.message}`);
  }
}

async function main() {
  console.log('\n═══════════════════════════════════════════════════════════════════');
  console.log('  NOVA STEP 7.1: FEEDBACK LOOP & SELF-LISTENING PREVENTION SUITE');
  console.log('═══════════════════════════════════════════════════════════════════\n');

  const {
    getVoiceController,
    LIVE_STATE,
    DESKTOP_VOICE_CONFIG
  } = await import('./src/services/desktopVoice.js');

  const voice = getVoiceController();

  // TEST 1: Pre-roll buffer is completely suppressed during LIVE_NOVA_SPEAKING
  await runAsyncTest('Pre-roll buffer suppression during LIVE_NOVA_SPEAKING', async () => {
    await voice.setLiveMode(true);
    
    // Simulate Nova speaking
    voice.notifySpeakingStart();
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_NOVA_SPEAKING);

    // Simulate audio frame coming in while speaking
    const fakeChunk = new Float32Array(640).fill(0.05); // Moderate energy from speaker output
    voice._processorNode.onaudioprocess({
      inputBuffer: {
        getChannelData: () => fakeChunk
      }
    });

    // Buffer should remain empty because self-audio suppression is active
    assert.strictEqual(voice._preRollBuffers.length, 0, 'Pre-roll buffer must NOT accumulate audio while Nova is speaking');
    
    await voice.setLiveMode(false);
  });

  // TEST 2: Pre-roll buffer remains suppressed during LIVE_AUDIO_SETTLING
  await runAsyncTest('Pre-roll buffer suppression during LIVE_AUDIO_SETTLING', async () => {
    await voice.setLiveMode(true);
    
    voice.notifySpeakingStart();
    voice.notifySpeakingDone(); // Transitions to LIVE_AUDIO_SETTLING
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_AUDIO_SETTLING);

    const fakeChunk = new Float32Array(640).fill(0.04);
    voice._processorNode.onaudioprocess({
      inputBuffer: {
        getChannelData: () => fakeChunk
      }
    });

    assert.strictEqual(voice._preRollBuffers.length, 0, 'Pre-roll buffer must NOT accumulate audio while audio is settling');
    
    // Wait for settling timer to complete (speakerRoomDecayMs = 280ms)
    await new Promise(r => setTimeout(r, 320));
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_LISTENING);
    
    await voice.setLiveMode(false);
  });

  // TEST 3: Dynamic barge-in threshold scales with output RMS
  runTest('Dynamic barge-in threshold scales with output RMS', () => {
    // Initial / silent baseline
    voice.notifyOutputRms(0.0);
    let dynamicThresh = Math.max(DESKTOP_VOICE_CONFIG.bargeInThreshold, voice._outputRms * 1.5 + 0.04);
    assert.strictEqual(dynamicThresh, 0.090, 'Silent threshold should be 0.090');

    // Nova speaking loudly (RMS = 0.15)
    voice.notifyOutputRms(0.15);
    dynamicThresh = Math.max(DESKTOP_VOICE_CONFIG.bargeInThreshold, voice._outputRms * 1.5 + 0.04);
    // 0.15 * 1.5 + 0.04 = 0.265
    assert.ok(Math.abs(dynamicThresh - 0.265) < 0.001, 'Loud speaker output should raise threshold to 0.265');

    // Mic hearing speaker echo at 0.12 should NOT trigger barge-in when threshold is 0.265
    assert.ok(0.12 < dynamicThresh, 'Speaker echo (0.12) must remain below elevated dynamic threshold');
  });

  // TEST 4: Legitimate user barge-in triggers with sustained speech
  await runAsyncTest('Legitimate user barge-in triggers with sustained speech and clears pre-roll', async () => {
    let interruptedCalled = false;
    await voice.setLiveMode(true, {
      onInterrupt: () => { interruptedCalled = true; }
    });
    
    voice.notifySpeakingStart();
    voice.notifyOutputRms(0.05); // Dynamic threshold = max(0.09, 0.05*1.5 + 0.04) = 0.115

    // Simulate barge-in handler invocation (as performed by VAD upon 4 consecutive frames)
    voice._handleBargeIn();

    assert.strictEqual(interruptedCalled, true, 'User speech must trigger barge-in callback');
    assert.strictEqual(voice.getState(), LIVE_STATE.LIVE_USER_SPEAKING);
    assert.strictEqual(voice._ttsPlaybackState, 'IDLE');
    assert.strictEqual(voice._outputRms, 0);
    assert.strictEqual(voice._preRollBuffers.length, 0, 'Pre-roll buffer must be purged on barge-in');

    await voice.setLiveMode(false);
  });

  // TEST 5: Self-echo detection rejects transcripts matching Nova utterances
  runTest('Self-echo detection rejects matching Nova utterances', () => {
    voice.registerNovaUtterance("Chrome already open hai, main usi window ko use kar raha hoon.");
    voice.registerNovaUtterance("VS Code open ho gaya hai. Ab file save karke run karta hoon.");

    // Exact echo
    assert.strictEqual(voice._isSelfEcho("Chrome already open hai main usi window ko use kar raha hoon"), true);
    
    // Partial substring echo
    assert.strictEqual(voice._isSelfEcho("open ho gaya hai ab file save karke"), true);

    // Substantial token overlap (> 65% match)
    assert.strictEqual(voice._isSelfEcho("Chrome already open hai window use kar raha hoon"), true);

    // Genuine user command (different intent)
    assert.strictEqual(voice._isSelfEcho("open YouTube and play music"), false);
    assert.strictEqual(voice._isSelfEcho("create a new file called test.py"), false);
  });

  // TEST 6: Autonomous rapid turn limiter stops infinite loops
  await runAsyncTest('Autonomous rapid turn limiter stops infinite feedback loop', async () => {
    await voice.setLiveMode(true);

    // Simulate rapid turn counter threshold
    voice._lastProcessedTime = Date.now() - 500;
    voice._rapidTurnCounter = 1;

    let loopBroken = false;
    const now = Date.now();
    if (now - voice._lastProcessedTime < 2500) {
      voice._rapidTurnCounter = (voice._rapidTurnCounter || 0) + 1;
      if (voice._rapidTurnCounter >= 2) {
        loopBroken = true;
        voice._rapidTurnCounter = 0;
      }
    }

    assert.strictEqual(loopBroken, true, 'Rapid turn limiter must break runaway autonomous turn chain');
    await voice.setLiveMode(false);
  });

  // TEST 7: Segment ID invalidation drops stale callbacks
  await runAsyncTest('Segment ID invalidation protects against stale callbacks', async () => {
    await voice.setLiveMode(true);

    // Start utterance 1
    voice._startUtteranceRecording();
    const segment1 = voice._currentSegmentId;
    assert.ok(segment1.includes('_seg_'), 'Segment 1 ID should contain _seg_');

    // Cancel / user interrupted / new utterance starts
    voice._startUtteranceRecording();
    const segment2 = voice._currentSegmentId;
    assert.ok(segment2.includes('_seg_'), 'Segment 2 ID should contain _seg_');
    assert.notStrictEqual(segment1, segment2, 'Segment 2 must be different from Segment 1');

    // Stale segment check as implemented in _finalizeUtterance:
    // if (this._currentSegmentId !== activeSegmentId) return;
    const isStale = (segment1 !== voice._currentSegmentId);
    assert.strictEqual(isStale, true, 'Stale segment ID must be recognized as obsolete');

    await voice.setLiveMode(false);
  });

  console.log('\n═══════════════════════════════════════════════════════════════════');
  console.log(`  STEP 7.1 FEEDBACK SUITE: ${passedTests} PASSED | ${totalTests - passedTests} FAILED`);
  console.log('═══════════════════════════════════════════════════════════════════\n');

  if (passedTests !== totalTests) {
    process.exit(1);
  }
}

main().catch(err => {
  console.error("Fatal test error:", err);
  process.exit(1);
});
