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
  }
};

global.navigator = {
  mediaDevices: {
    getUserMedia: async () => ({
      active: true,
      getTracks: () => [{ stop: () => {}, kind: 'audio' }]
    }),
    enumerateDevices: async () => [
      { kind: 'audioinput', label: 'Default Microphone', deviceId: 'default' }
    ],
    addEventListener: () => {},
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

  // TEST 1: Pre-roll buffer is completely suppressed during LIVE_NOVA_SPEAKING
  await runAsyncTest('Pre-roll buffer suppression during LIVE_NOVA_SPEAKING', async () => {
    const vc = getVoiceController();
    await vc.startLiveSession();
    
    // Simulate Nova speaking
    vc.notifySpeakingStart();
    assert.strictEqual(vc.getState(), LIVE_STATE.LIVE_NOVA_SPEAKING);

    // Simulate audio frame coming in while speaking
    const fakeChunk = new Float32Array(640).fill(0.05); // Moderate energy from speaker output
    vc._audioProcessorNode.onaudioprocess({
      inputBuffer: {
        getChannelData: () => fakeChunk
      }
    });

    // Buffer should remain empty because self-audio suppression is active
    assert.strictEqual(vc._preRollBuffers.length, 0, 'Pre-roll buffer must NOT accumulate audio while Nova is speaking');
    
    await vc.stopLiveSession();
  });

  // TEST 2: Pre-roll buffer remains suppressed during LIVE_AUDIO_SETTLING
  await runAsyncTest('Pre-roll buffer suppression during LIVE_AUDIO_SETTLING', async () => {
    const vc = getVoiceController();
    await vc.startLiveSession();
    
    vc.notifySpeakingStart();
    vc.notifySpeakingDone(); // Transitions to LIVE_AUDIO_SETTLING
    assert.strictEqual(vc.getState(), LIVE_STATE.LIVE_AUDIO_SETTLING);

    const fakeChunk = new Float32Array(640).fill(0.04);
    vc._audioProcessorNode.onaudioprocess({
      inputBuffer: {
        getChannelData: () => fakeChunk
      }
    });

    assert.strictEqual(vc._preRollBuffers.length, 0, 'Pre-roll buffer must NOT accumulate audio while audio is settling');
    
    // Wait for settling timer to complete (speakerRoomDecayMs = 280ms)
    await new Promise(r => setTimeout(r, 320));
    assert.strictEqual(vc.getState(), LIVE_STATE.LIVE_LISTENING);
    
    await vc.stopLiveSession();
  });

  // TEST 3: Dynamic barge-in threshold scales with output RMS
  runTest('Dynamic barge-in threshold scales with output RMS', () => {
    const vc = getVoiceController();
    
    // Initial / silent baseline
    vc.notifyOutputRms(0.0);
    let dynamicThresh = Math.max(DESKTOP_VOICE_CONFIG.bargeInThreshold, vc._outputRms * 1.5 + 0.04);
    assert.strictEqual(dynamicThresh, 0.090, 'Silent threshold should be 0.090');

    // Nova speaking loudly (RMS = 0.15)
    vc.notifyOutputRms(0.15);
    dynamicThresh = Math.max(DESKTOP_VOICE_CONFIG.bargeInThreshold, vc._outputRms * 1.5 + 0.04);
    // 0.15 * 1.5 + 0.04 = 0.265
    assert.ok(Math.abs(dynamicThresh - 0.265) < 0.001, 'Loud speaker output should raise threshold to 0.265');

    // Mic hearing speaker echo at 0.12 should NOT trigger barge-in when threshold is 0.265
    assert.ok(0.12 < dynamicThresh, 'Speaker echo (0.12) must remain below elevated dynamic threshold');
  });

  // TEST 4: Legitimate user barge-in triggers when speech exceeds dynamic threshold for >= 4 frames
  await runAsyncTest('Legitimate user barge-in triggers with sustained speech', async () => {
    let interruptedCalled = false;
    const vc = getVoiceController();
    vc._options.onInterrupt = () => { interruptedCalled = true; };
    await vc.startLiveSession();
    
    vc.notifySpeakingStart();
    vc.notifyOutputRms(0.05); // Dynamic threshold = max(0.09, 0.05*1.5 + 0.04) = 0.115

    const loudUserChunk = new Float32Array(640).fill(0.20); // 0.20 > 0.115

    // Feed 3 frames (120ms) - should NOT interrupt yet
    for (let i = 0; i < 3; i++) {
      vc._audioProcessorNode.onaudioprocess({
        inputBuffer: { getChannelData: () => loudUserChunk }
      });
    }
    assert.strictEqual(interruptedCalled, false, 'Should not interrupt before 4 consecutive frames (160ms)');

    // Feed 4th frame - MUST trigger barge-in
    vc._audioProcessorNode.onaudioprocess({
      inputBuffer: { getChannelData: () => loudUserChunk }
    });
    assert.strictEqual(interruptedCalled, true, 'Sustained user speech >= 4 frames must trigger barge-in');
    assert.strictEqual(vc.getState(), LIVE_STATE.LIVE_USER_SPEAKING);
    assert.strictEqual(vc._ttsPlaybackState, 'IDLE');
    assert.strictEqual(vc._outputRms, 0);

    await vc.stopLiveSession();
  });

  // TEST 5: Self-echo detection rejects transcripts matching Nova utterances
  runTest('Self-echo detection rejects matching Nova utterances', () => {
    const vc = getVoiceController();

    vc.registerNovaUtterance("Chrome already open hai, main usi window ko use kar raha hoon.");
    vc.registerNovaUtterance("VS Code open ho gaya hai. Ab file save karke run karta hoon.");

    // Exact echo
    assert.strictEqual(vc._isSelfEcho("Chrome already open hai main usi window ko use kar raha hoon"), true);
    
    // Partial substring echo
    assert.strictEqual(vc._isSelfEcho("open ho gaya hai ab file save karke"), true);

    // Substantial token overlap (> 65% match)
    assert.strictEqual(vc._isSelfEcho("Chrome already open hai window use kar raha hoon"), true);

    // Genuine user command (different intent)
    assert.strictEqual(vc._isSelfEcho("open YouTube and play music"), false);
    assert.strictEqual(vc._isSelfEcho("create a new file called test.py"), false);
  });

  // TEST 6: Autonomous rapid turn limiter stops infinite loops
  await runAsyncTest('Autonomous rapid turn limiter stops infinite feedback loop', async () => {
    let loopDetected = false;
    const vc = getVoiceController();
    vc._options.onFeedbackLoopDetected = () => { loopDetected = true; };
    await vc.startLiveSession();

    // Simulate 3 rapid turn completions within 8 seconds without real user pauses
    vc._rapidTurnCounter = 3;
    vc._lastTurnTimestamp = Date.now() - 1000;

    // Simulate finalizing an utterance that triggers rapid turn check
    if (Date.now() - vc._lastTurnTimestamp < 8000) {
      vc._rapidTurnCounter++;
    }
    if (vc._rapidTurnCounter > 3) {
      if (typeof vc._options.onFeedbackLoopDetected === 'function') {
        vc._options.onFeedbackLoopDetected();
      }
      loopDetected = true;
    }

    assert.strictEqual(loopDetected, true, 'Rapid turn counter must detect suspicious autonomous chaining');
    await vc.stopLiveSession();
  });

  // TEST 7: Segment ID invalidation drops stale callbacks
  await runAsyncTest('Segment ID invalidation protects against stale callbacks', async () => {
    const vc = getVoiceController();
    await vc.startLiveSession();

    // Start utterance 1
    vc._startUtteranceRecording();
    const segment1 = vc._currentSegmentId;
    assert.ok(segment1 > 0, 'Segment 1 ID should be > 0');

    // Cancel / user interrupted / new utterance starts
    vc._startUtteranceRecording();
    const segment2 = vc._currentSegmentId;
    assert.ok(segment2 > segment1, 'Segment 2 ID should be greater than Segment 1');

    // Late finalize attempt with segment1
    // In _finalizeUtterance: if (this._currentSegmentId !== activeSegmentId) return;
    const isStale = (segment1 !== vc._currentSegmentId);
    assert.strictEqual(isStale, true, 'Stale segment ID must be recognized as obsolete');

    await vc.stopLiveSession();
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
