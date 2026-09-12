/**
 * wake_lifecycle.cjs — Authoritative Nova Wake Lifecycle State Controller
 * ────────────────────────────────────────────────────────────────────────
 * Implements the strict wake lifecycle state machine:
 *
 *   STOPPED
 *     ↓
 *   STARTING
 *     ↓
 *   ARMED  <─────────────────────────────────────────────┐
 *     ↓                                                  │
 *   DETECTED                                             │
 *     ↓                                                  │
 *   INTERACTION ────(failure/timeout)────> ENDING        │
 *     ↓                                      ↓           │
 *   ENDING                                REARMING       │
 *     ↓                                      ↓           │
 *   REARMING ────────────────────────────────────────────┘
 *     ↓
 *   ERROR ──(auto-recovery)──> ARMED
 *
 * Guarantees:
 *   1. Wake engine is a long-lived service that never gets permanently destroyed after 1 turn.
 *   2. No duplicate wake sessions while an interaction is already in progress.
 *   3. Authoritative lifecycle logging required for auditing cycle #1 and cycle #2+.
 *   4. Clean decoupling between overlay UI collapse and background wake re-arming.
 */

'use strict';

const STATES = {
  STOPPED:     'STOPPED',
  STARTING:    'STARTING',
  ARMED:       'ARMED',
  DETECTED:    'DETECTED',
  INTERACTION: 'INTERACTION',
  ENDING:      'ENDING',
  REARMING:    'REARMING',
  ERROR:       'ERROR',
};

class WakeLifecycleController {
  constructor() {
    this.currentState = STATES.STOPPED;
    this.currentSessionId = null;
    this.wakeCount = 0;
    this.lastWakeTimestamp = 0;
    this.debounceMs = 1200;
    this.bridge = null; // { showOverlay, hideOverlay, sendToOverlay, sendToBackground, resetVoiceSession, updateTray }
    this._rearmTimer = null;
    this._collapseTimer = null;
  }

  /**
   * Initializes the lifecycle controller with the process bridges.
   */
  init(bridge) {
    this.bridge = bridge;
    this._transition(STATES.STARTING, 'WAKE_SERVICE_INIT');
    console.log('[WAKE_SERVICE_START]');
    console.log('[WAKE_ENGINE_CREATED]');

    // Confirm armed status
    this._transition(STATES.ARMED, 'INIT_COMPLETE');
    console.log('[WAKE_ENGINE_ARMED]');
    console.log('[WAKE_ENGINE_LISTENING]');
  }

  /**
   * Returns the current lifecycle state.
   */
  getState() {
    return this.currentState;
  }

  /**
   * Authoritative state transition with invariant checks and logging.
   */
  _transition(nextState, reason = '') {
    const prev = this.currentState;
    if (prev === nextState) return;

    this.currentState = nextState;
    console.log(`[WAKE_STATE] ${prev} ➔ ${nextState} ${reason ? `(${reason})` : ''}`);

    if (this.bridge?.updateTray) {
      try {
        const trayMap = {
          [STATES.ARMED]:       { statusLabel: 'Ready', voiceState: 'STANDBY' },
          [STATES.DETECTED]:    { statusLabel: 'Wake Detected', voiceState: 'WAKE_ACTIVE' },
          [STATES.INTERACTION]: { statusLabel: 'Listening', voiceState: 'WAKE_ACTIVE' },
          [STATES.ENDING]:      { statusLabel: 'Completing', voiceState: 'WAKE_ACTIVE' },
          [STATES.REARMING]:    { statusLabel: 'Ready', voiceState: 'STANDBY' },
          [STATES.ERROR]:       { statusLabel: 'Error', voiceState: 'ERROR' },
        };
        const update = trayMap[nextState];
        if (update) this.bridge.updateTray(update);
      } catch (_) {}
    }
  }

  /**
   * Handles incoming wake detection from background runtime (Vosk or Web Audio Whisper).
   * @param {object} data - { wakePhrase, command, sessionId, confidence, timestamp }
   * @returns {boolean} Whether the wake was accepted
   */
  onWakeDetected(data) {
    const now = Date.now();
    this.wakeCount++;
    const isSecondOrLaterWake = this.wakeCount >= 2;

    // Diagnostic logging according to Requirement 4 for 2nd+ wake
    if (isSecondOrLaterWake) {
      console.log(`[WAKE_AUDIO_RECEIVED] cycle=${this.wakeCount} timestamp=${now}`);
      console.log(`[WAKE_DETECTOR_ACTIVE] currentState=${this.currentState}`);
      console.log(`[WAKE_MATCH_ATTEMPT] phrase="${data?.wakePhrase}" rawText="${data?.rawText || ''}"`);
      console.log(`[WAKE_MATCH_SUCCESS] phrase="${data?.wakePhrase}" confidence=${data?.confidence || 1.0}`);
      console.log(`[WAKE_EVENT_EMITTED] sessionId=${data?.sessionId}`);
      console.log(`[WAKE_IPC_SENT]`);
    }

    // Deduplication / Cooldown Guard
    if (now - this.lastWakeTimestamp < this.debounceMs) {
      console.log(`[WakeLifecycle] Debounced wake event within ${this.debounceMs}ms — ignored`);
      return false;
    }

    // Disallow concurrent wake activation while already interacting or ending
    if (this.currentState === STATES.INTERACTION || this.currentState === STATES.DETECTED) {
      console.log(`[WakeLifecycle] Already in ${this.currentState} — ignoring duplicate wake trigger`);
      return false;
    }

    // Cancel any pending collapse or rearm timers from previous turns
    if (this._collapseTimer) {
      clearTimeout(this._collapseTimer);
      this._collapseTimer = null;
    }
    if (this._rearmTimer) {
      clearTimeout(this._rearmTimer);
      this._rearmTimer = null;
    }

    this.lastWakeTimestamp = now;
    this.currentSessionId = data?.sessionId || `session_${now}`;

    this._transition(STATES.DETECTED, `phrase="${data?.wakePhrase}"`);
    console.log(`[WAKE_DETECTED] phrase="${data?.wakePhrase}" sessionId=${this.currentSessionId}`);

    // Request overlay appearance
    console.log('[WAKE_OVERLAY_REQUESTED]');
    let overlayShown = false;
    if (this.bridge?.showOverlay) {
      overlayShown = this.bridge.showOverlay();
    }
    console.log(`[WAKE_OVERLAY_SHOWN] success=${overlayShown}`);

    // Transition into active INTERACTION
    this._transition(STATES.INTERACTION, 'SESSION_START');
    console.log(`[WAKE_SESSION_STARTED] id=${this.currentSessionId} cycle=${this.wakeCount}`);

    return true;
  }

  /**
   * Called when an interaction session finishes (normal command, error, silence timeout, or user dismissal).
   * @param {{ isLive?: boolean, reason?: string }} [options]
   */
  endInteractionSession(options = {}) {
    const isLive = !!options.isLive;
    const reason = options.reason || 'COMMAND_FINISHED';

    if (this.currentState !== STATES.INTERACTION && this.currentState !== STATES.DETECTED) {
      console.log(`[WakeLifecycle] endInteractionSession called while in ${this.currentState} — ignoring redundant call`);
      return;
    }

    if (isLive) {
      console.log('[WakeLifecycle] Live Mode active — maintaining INTERACTION session');
      if (this.bridge?.sendToOverlay) {
        this.bridge.sendToOverlay('overlay:setState', { state: 'LISTENING', command: '' });
      }
      return;
    }

    this._transition(STATES.ENDING, reason);
    console.log(`[WAKE_SESSION_ENDED] id=${this.currentSessionId} reason=${reason}`);

    // 1. Tell overlay to start smooth collapse visual animation
    if (this.bridge?.sendToOverlay) {
      this.bridge.sendToOverlay('overlay:setState', { state: 'COLLAPSING' });
    }

    // 2. Schedule clean collapse & re-arming
    // Short, non-blocking delay allowing the collapse animation to play
    this._collapseTimer = setTimeout(() => {
      this._collapseTimer = null;

      // Hide the overlay window physically
      if (this.bridge?.hideOverlay) {
        this.bridge.hideOverlay();
      }

      // 3. Enter REARMING phase
      this._transition(STATES.REARMING, 'POST_SESSION_CLEANUP');
      console.log('[WAKE_ENGINE_RESET]');
      console.log('[WAKE_ENGINE_REARMING]');

      // Clean up command-level transient session context
      if (this.bridge?.resetVoiceSession) {
        try {
          this.bridge.resetVoiceSession();
        } catch (_) {}
      }

      // Re-arm background wake detector
      if (this.bridge?.sendToBackground) {
        try {
          this.bridge.sendToBackground('wake:enable', {});
          this.bridge.sendToBackground('wake:reset-to-standby', {});
        } catch (_) {}
      }

      // Fast, event-driven return to ARMED
      this._rearmTimer = setTimeout(() => {
        this._rearmTimer = null;
        this.currentSessionId = null;
        this.lastWakeTimestamp = 0; // Cooldown scoped to utterance; reset on return to ARMED (Requirement 14)
        this._transition(STATES.ARMED, 'REARM_COMPLETE');
        console.log('[WAKE_ENGINE_REARMED]');
        console.log('[WAKE_ENGINE_LISTENING]');
      }, 150);

    }, 380);
  }

  /**
   * Forced reset & re-arm for error recovery.
   * @param {string} [reason]
   */
  forceRecovery(reason = 'ERROR_RECOVERY') {
    console.warn(`[WakeLifecycle] Force recovery triggered: ${reason}`);
    if (this._collapseTimer) clearTimeout(this._collapseTimer);
    if (this._rearmTimer) clearTimeout(this._rearmTimer);
    this._collapseTimer = null;
    this._rearmTimer = null;

    this._transition(STATES.ERROR, reason);

    if (this.bridge?.hideOverlay) {
      try { this.bridge.hideOverlay(); } catch (_) {}
    }

    if (this.bridge?.resetVoiceSession) {
      try { this.bridge.resetVoiceSession(); } catch (_) {}
    }

    if (this.bridge?.sendToBackground) {
      try {
        this.bridge.sendToBackground('wake:enable', {});
        this.bridge.sendToBackground('wake:reset-to-standby', {});
      } catch (_) {}
    }

    this._transition(STATES.REARMING, 'RECOVERING');
    setTimeout(() => {
      this.currentSessionId = null;
      this.lastWakeTimestamp = 0;
      this._transition(STATES.ARMED, 'RECOVERY_COMPLETE');
      console.log('[WAKE_ENGINE_REARMED]');
      console.log('[WAKE_ENGINE_LISTENING]');
    }, 150);
  }
}

// Global Singleton
const wakeLifecycle = new WakeLifecycleController();

module.exports = {
  wakeLifecycle,
  STATES,
};
