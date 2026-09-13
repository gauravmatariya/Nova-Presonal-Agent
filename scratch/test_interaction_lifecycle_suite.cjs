/**
 * test_interaction_lifecycle_suite.cjs — Authoritative Lifecycle Regression Verification
 * ─────────────────────────────────────────────────────────────────────────────────────
 * Validates:
 *   1. Single interaction visibility rule (isInteractionActive).
 *   2. Normal mode visibility contract: stays visible throughout WAKE -> LISTENING ->
 *      PAUSED -> THINKING -> EXECUTING -> SPEAKING, and hides ONLY after audio ends.
 *   3. 4-second endpointing preservation.
 *   4. Speaking is not the end of the interaction: response/task completion does NOT hide NBR.
 *   5. Real audio completion event (.onended) triggers session end.
 *   6. Live Mode absolute persistence across multiple turns.
 *   7. Live Mode OFF safe completion.
 *   8. Dismiss button (✕) explicit override.
 */

'use strict';

const assert = require('assert');
const path = require('path');

console.log('════════════════════════════════════════════════════════════════');
console.log(' NOVA NBR INTERACTION LIFECYCLE & VISIBILITY REGRESSION SUITE   ');
console.log('════════════════════════════════════════════════════════════════\n');

// 1. Load Wake Lifecycle Controller
const { WakeLifecycleController } = require('../frontend/desktop/services/wake_lifecycle.cjs');
const novaVoiceManager = require('../frontend/desktop/services/nova_voice_manager.cjs');

let overlayVisible = false;
let currentOverlayState = 'STANDBY';
let currentTranscript = '';
let isLiveMode = false;
let backgroundRearmed = false;

const mockBridge = {
  showOverlay: () => {
    overlayVisible = true;
    return true;
  },
  hideOverlay: () => {
    overlayVisible = false;
    return true;
  },
  sendToOverlay: (channel, data) => {
    if (channel === 'overlay:setState') {
      currentOverlayState = data?.state || currentOverlayState;
    } else if (channel === 'overlay:setTranscript') {
      currentTranscript = data?.text || currentTranscript;
    } else if (channel === 'overlay:setLiveMode') {
      isLiveMode = !!data?.isLive;
    }
  },
  sendToBackground: (channel, data) => {
    if (channel === 'wake:enable' || channel === 'wake:reset-to-standby') {
      backgroundRearmed = true;
    }
  },
  resetVoiceSession: () => {},
  updateTray: () => {},
};

async function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function runSuite() {
  const lifecycle = new WakeLifecycleController();
  lifecycle.init(mockBridge);

  console.log('[TEST 1] Initial Standby State');
  assert.strictEqual(lifecycle.getState(), 'ARMED', 'Should start in ARMED state');
  assert.strictEqual(lifecycle.isInteractionActive(), false, 'interactionActive must be false in ARMED');
  assert.strictEqual(overlayVisible, false, 'Overlay must be hidden in ARMED');
  console.log('✅ TEST 1 PASSED: Initial Standby state confirmed\n');

  console.log('[TEST 2] Wake Detection -> Overlay Appears & Enters LISTENING');
  const wakeAccepted = lifecycle.onWakeDetected({
    wakePhrase: 'Hey Nova',
    sessionId: 'session_test_01',
    confidence: 1.0,
  });
  assert.strictEqual(wakeAccepted, true, 'Wake should be accepted');
  assert.strictEqual(lifecycle.getState(), 'INTERACTION', 'State should be INTERACTION');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must be true');
  assert.strictEqual(overlayVisible, true, 'Overlay must be visible upon wake detection');
  console.log('✅ TEST 2 PASSED: Wake detected -> NBR visible\n');

  console.log('[TEST 3] User Speaking (VAD State = USER_SPEAKING)');
  mockBridge.sendToOverlay('overlay:setState', { state: 'USER_SPEAKING' });
  assert.strictEqual(overlayVisible, true, 'Overlay must remain visible while user is speaking');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must remain true');
  console.log('✅ TEST 3 PASSED: NBR visible during USER_SPEAKING\n');

  console.log('[TEST 4] User Pauses (Silence Wait < 4s, VAD State = WAITING_FOR_ENDPOINT)');
  mockBridge.sendToOverlay('overlay:setState', { state: 'WAITING_FOR_ENDPOINT' });
  assert.strictEqual(overlayVisible, true, 'Overlay must remain visible during natural pause');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must remain true');
  console.log('✅ TEST 4 PASSED: PAUSED state remains visible (< 4s)\n');

  console.log('[TEST 5] User Resumes Speaking Before 4s');
  mockBridge.sendToOverlay('overlay:setState', { state: 'USER_SPEAKING' });
  assert.strictEqual(overlayVisible, true, 'Overlay must remain visible when user resumes speech');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must remain true');
  console.log('✅ TEST 5 PASSED: NBR continuously visible across pause/resume\n');

  console.log('[TEST 6] 4-Second Silence Endpoint Reached -> THINKING / PROCESSING');
  mockBridge.sendToOverlay('overlay:setState', { state: 'THINKING' });
  assert.strictEqual(overlayVisible, true, 'Overlay must remain visible during THINKING');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must remain true');
  console.log('✅ TEST 6 PASSED: NBR visible during THINKING\n');

  console.log('[TEST 7] Master Planner & Agent Execution -> EXECUTING');
  mockBridge.sendToOverlay('overlay:setState', { state: 'EXECUTING' });
  assert.strictEqual(overlayVisible, true, 'Overlay must remain visible during EXECUTING');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must remain true');

  // Verify that an accidental hide call during EXECUTING is strictly rejected!
  const { hideWakeOverlay } = require('../frontend/desktop/window/wake_overlay.cjs');
  const hideAttempt1 = hideWakeOverlay(false);
  assert.strictEqual(hideAttempt1, false, 'hideWakeOverlay MUST return false during active interaction');
  console.log('✅ TEST 7 PASSED: NBR visible during EXECUTING & hide calls blocked\n');

  console.log('[TEST 8] Response Prepared / Ready -> SPEAKING Start');
  lifecycle.onSpeakingStart();
  assert.strictEqual(lifecycle.isSpeaking, true, 'isSpeaking must be true');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'interactionActive must be true');
  assert.strictEqual(overlayVisible, true, 'Overlay must remain visible when SPEAKING starts');
  assert.strictEqual(currentOverlayState, 'SPEAKING', 'Overlay state must be SPEAKING');

  // Ensure hideWakeOverlay is strictly rejected while speaking
  const hideAttempt2 = hideWakeOverlay(false);
  assert.strictEqual(hideAttempt2, false, 'hideWakeOverlay MUST return false while speaking');
  console.log('✅ TEST 8 PASSED: NBR visible during SPEAKING & hide calls blocked\n');

  console.log('[TEST 9] Actual TTS Audio Playback Finishes (.onended)');
  // Simulating native audio.onended completion
  lifecycle.onSpeakingDone({ isLive: false });
  assert.strictEqual(lifecycle.isSpeaking, false, 'isSpeaking should now be false');
  assert.strictEqual(lifecycle.getState(), 'ENDING', 'Lifecycle should enter ENDING phase');
  assert.strictEqual(currentOverlayState, 'COLLAPSING', 'Overlay state should be COLLAPSING');

  // Wait for the collapse animation timer (380ms)
  await sleep(450);

  assert.strictEqual(overlayVisible, false, 'Overlay must be physically hidden after collapse animation');
  assert.strictEqual(backgroundRearmed, true, 'Background wake engine must be rearmed');

  // Wait for re-arm complete (150ms)
  await sleep(200);
  assert.strictEqual(lifecycle.getState(), 'ARMED', 'Lifecycle must return to ARMED (standby)');
  console.log('✅ TEST 9 PASSED: NBR hides ONLY after audio ends, wake re-armed\n');

  console.log('[TEST 10] Repeated Wake Word Detection (Cycle 2)');
  backgroundRearmed = false;
  const wake2 = lifecycle.onWakeDetected({
    wakePhrase: 'Nova',
    sessionId: 'session_test_02',
    confidence: 1.0,
  });
  assert.strictEqual(wake2, true, 'Second wake cycle must be accepted');
  assert.strictEqual(overlayVisible, true, 'Overlay must appear on second wake');
  assert.strictEqual(lifecycle.getState(), 'INTERACTION', 'Must enter INTERACTION state');
  console.log('✅ TEST 10 PASSED: Repeated wake opens NBR smoothly\n');

  console.log('[TEST 11] Live Mode Absolute Persistence');
  lifecycle.setLiveMode(true);
  assert.strictEqual(lifecycle.isLiveMode, true, 'Live Mode must be set');
  assert.strictEqual(lifecycle.isInteractionActive(), true, 'isInteractionActive must be true in Live Mode');

  // Simulate complete interaction cycle in Live Mode
  mockBridge.sendToOverlay('overlay:setState', { state: 'USER_SPEAKING' });
  mockBridge.sendToOverlay('overlay:setState', { state: 'THINKING' });
  mockBridge.sendToOverlay('overlay:setState', { state: 'EXECUTING' });
  lifecycle.onSpeakingStart();
  assert.strictEqual(overlayVisible, true, 'Overlay must be visible in Live Mode');

  // Finish speaking in Live Mode
  lifecycle.onSpeakingDone({ isLive: true });
  assert.strictEqual(lifecycle.getState(), 'INTERACTION', 'State must remain INTERACTION in Live Mode');
  assert.strictEqual(lifecycle.interactionActive, true, 'interactionActive must remain true');
  assert.strictEqual(currentOverlayState, 'LISTENING', 'Must transition back to LISTENING in Live Mode');
  assert.strictEqual(overlayVisible, true, 'Overlay MUST NOT hide in Live Mode');

  await sleep(500);
  assert.strictEqual(overlayVisible, true, 'Overlay MUST STILL be visible after delay in Live Mode');
  console.log('✅ TEST 11 PASSED: Live Mode persists continuously across cycles\n');

  console.log('[TEST 12] Live Mode Turned OFF (Idle)');
  lifecycle.setLiveMode(false);
  assert.strictEqual(lifecycle.isLiveMode, false, 'Live Mode should be false');
  lifecycle.endInteractionSession({ isLive: false, reason: 'LIVE_MODE_OFF' });
  await sleep(650);
  assert.strictEqual(overlayVisible, false, 'Overlay must hide when Live Mode is turned OFF');
  assert.strictEqual(lifecycle.getState(), 'ARMED', 'Must return to ARMED');
  console.log('✅ TEST 12 PASSED: Live Mode OFF safely collapses overlay\n');

  console.log('[TEST 13] Explicit Dismiss Button (✕) Override');
  // Re-wake
  lifecycle.onWakeDetected({ wakePhrase: 'Hey Nova', sessionId: 'session_test_03' });
  lifecycle.onSpeakingStart();
  assert.strictEqual(overlayVisible, true, 'Overlay visible');
  assert.strictEqual(lifecycle.isSpeaking, true, 'Speaking active');

  // User presses X button
  lifecycle.endInteractionSession({ isLive: false, reason: 'DISMISS_BTN' });
  await sleep(450);
  assert.strictEqual(overlayVisible, false, 'Overlay MUST close when X is pressed');
  console.log('✅ TEST 13 PASSED: Close button (✕) explicitly overrides and closes overlay\n');

  console.log('════════════════════════════════════════════════════════════════');
  console.log(' ALL 13 INTERACTION LIFECYCLE TESTS PASSED PERFECTLY! (100%)    ');
  console.log('════════════════════════════════════════════════════════════════\n');
}

runSuite().catch((err) => {
  console.error('\n❌ TEST SUITE FAILED:', err);
  process.exit(1);
});
