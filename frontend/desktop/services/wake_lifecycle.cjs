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
    this._sessionWatchdogTimer = null;
    this.isLiveMode = false;
    this.isSpeaking = false;
    this.interactionActive = false;
    this.commandInFlight = false;
    this.pendingCommands = new Set();
    this.handedToMain = false;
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

  clearWorkspace() {
    this._clearSessionWatchdog();
    clearTimeout(this._collapseTimer);
    clearTimeout(this._rearmTimer);
    this._collapseTimer = this._rearmTimer = null;
    this.currentSessionId = null;
    this.lastWakeTimestamp = 0;
    this.isLiveMode = this.isSpeaking = this.commandInFlight = this.interactionActive = false;
    this.pendingCommands.clear();
    this.handedToMain = false;
    this.currentState = STATES.ARMED;
  }

  isSessionActive(sessionId = this.currentSessionId) {
    return !!sessionId && sessionId === this.currentSessionId &&
      (this.currentState === STATES.INTERACTION || this.currentState === STATES.DETECTED);
  }

  /**
   * Sets the authoritative Live Mode flag.
   * @param {boolean} isLive
   */
  setLiveMode(isLive) {
    if (isLive && !this.isSessionActive()) return false;
    this.isLiveMode = !!isLive;
    console.log(`[WakeLifecycle] Live mode set to: ${this.isLiveMode}`);
    if (this.isLiveMode) {
      this._clearSessionWatchdog();
      if (this._collapseTimer) {
        clearTimeout(this._collapseTimer);
        this._collapseTimer = null;
      }
      this.currentState = STATES.INTERACTION;
      this.interactionActive = true;
    }
  }

  /**
   * Returns whether an interaction or task response is actively running.
   */
  isInteractionActive() {
    return !!(
      this.interactionActive ||
      this.isSpeaking ||
      this.isLiveMode ||
      this.currentState === STATES.INTERACTION ||
      this.currentState === STATES.DETECTED
    );
  }

  /**
   * Explicitly clears the idle watchdog timer (e.g. when command is captured or speech begins).
   */
  clearSessionWatchdog() {
    if (this.isSessionActive()) this.commandInFlight = true;
    this._clearSessionWatchdog();
  }

  beginCommand() {
    const token = Symbol('wake command');
    this.pendingCommands.add(token);
    this.clearSessionWatchdog();
    return token;
  }

  finishCommand(token) {
    if (!this.pendingCommands.delete(token) || this.pendingCommands.size) return false;
    this.commandInFlight = false;
    this.isSpeaking = false;
    if (this.handedToMain) {
      this.endInteractionSession({reason:'MAIN_CHAT_COMPLETE', isLive:false});
      return false;
    }
    return true;
  }

  /**
   * Authoritative hook called when Nova TTS playback starts.
   * Keeps overlay visible and prevents premature timeouts.
   */
  onSpeakingStart() {
    if (!this.isSessionActive()) return;
    this.isSpeaking = true;
    this.interactionActive = true;
    this._clearSessionWatchdog();
    if (this._collapseTimer) {
      clearTimeout(this._collapseTimer);
      this._collapseTimer = null;
    }
    if (this.bridge?.showOverlay) {
      this.bridge.showOverlay();
    }
    if (this.bridge?.sendToOverlay) {
      this.bridge.sendToOverlay('overlay:setState', { state: this.isLiveMode ? 'LIVE_SPEAKING' : 'SPEAKING' });
    }
  }

  /**
   * Authoritative hook called when Nova TTS playback finishes.
   * In Live Mode: keeps surface visible and returns to LIVE_LISTENING.
   * In Normal Mode: triggers authoritative end of interaction session.
   * @param {{ isLive?: boolean }} [options]
   */
  onSpeakingDone(options = {}) {
    if (!this.isSessionActive()) return;
    if (this.pendingCommands.size) return;
    this.commandInFlight = false;
    this.isSpeaking = false;
    const isLive = options.isLive !== undefined ? !!options.isLive : this.isLiveMode;
    console.log(`[WakeLifecycle] TTS Speaking finished. isLive=${isLive}`);

    if (isLive || this.isLiveMode) {
      console.log('[WakeLifecycle] Live Mode active after speaking — maintaining INTERACTION session & returning to LIVE_LISTENING');
      this.currentState = STATES.INTERACTION;
      this.interactionActive = true;
      if (this.bridge?.sendToOverlay) {
        this.bridge.sendToOverlay('overlay:setState', { state: 'LIVE_LISTENING', command: '' });
      }
      if (this.bridge?.showOverlay) {
        this.bridge.showOverlay();
      }
    } else {
      console.log('[WakeLifecycle] Normal Mode after speaking — authoritatively ending interaction session');
      this.endInteractionSession({ isLive: false, reason: 'SPEAKING_COMPLETE' });
    }
  }

  /**
   * Starts a safety session watchdog. If no speech or command completes within 15s,
   * authoritatively ends the session so Nova is never stuck in INTERACTION.
   */
  _startSessionWatchdog(timeoutMs = 15000) {
    this._clearSessionWatchdog();
    if (this.isLiveMode) return;
    this._sessionWatchdogTimer = setTimeout(() => {
      if (this.currentState === STATES.INTERACTION && !this.isLiveMode && !this.isSpeaking && !this.commandInFlight) {
        console.warn('[WakeLifecycle] Session watchdog expired (15s idle in INTERACTION) — returning to ARMED');
        this.endInteractionSession({ isLive: false, reason: 'SESSION_WATCHDOG_TIMEOUT' });
      }
    }, timeoutMs);
  }

  /**
   * Resets the session watchdog timer when user activity or speech is observed.
   */
  resetSessionWatchdog(timeoutMs = 15000) {
    if (this.currentState === STATES.INTERACTION) {
      this._startSessionWatchdog(timeoutMs);
    }
  }

  _clearSessionWatchdog() {
    if (this._sessionWatchdogTimer) {
      clearTimeout(this._sessionWatchdogTimer);
      this._sessionWatchdogTimer = null;
    }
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
    // Accept all phonetic Whisper/Vosk STT aliases for Nova
    const _WAKE_NAMES = '(?:nova|noah|novah|novia|novae|novas|noba|nowa|noa|noha|nava|no\\s+va|know\\s+va|lova|nuva|noo\\s*va|no\\s*wa|\u0928\u094b\u0935\u093e|\u0928\u094b\u0906|\u0928\u094c\u0935\u093e|\u0928\u094b\u092d\u093e|\u0928\u0935\u093e)';
    const _WAKE_PREFIX_WORDS = '(?:hey|hay|hi|hello|yo|okay|ok|okie|oh|ah|arre|are|mere|mera|meri|kuch|kuchh|sun|suno|bol|bolo|(?:wake|wack)\\s*up|wakeup|woke\\s*up|\u0939\u0947|\u0939\u093e\u092f|\u0939\u0947\u0932\u094b|\u0913\u0915\u0947|\u0935\u0947\u0915\\s*\u0905\u092a|\u0935\u0947\u0915\u092a|\u092e\u0947\u0930\u0947|\u092e\u0947\u0930\u093e|\u092e\u0947\u0930\u0940|\u0915\u0941\u091b|\u0938\u0941\u0928\u094b|\u0938\u0941\u0928|\u092c\u094b\u0932\u094b|\u092c\u094b\u0932|\u0905\u0930\u0947|\u0913\u0939|\u0913)';
    const _WAKE_RE = new RegExp(
      '^(?:(?:' + _WAKE_PREFIX_WORDS + '\\s+)*' + _WAKE_NAMES + ')$', 'i'
    );
    const _WAKE_PREFIX_RE = new RegExp(
      '^(?:(?:' + _WAKE_PREFIX_WORDS + '\\s+)*' + _WAKE_NAMES + ')(?=$|[\\s,.!?:;])', 'i'
    );
    if (this.isSpeaking || !data?.wakePhrase || !_WAKE_RE.test(data.wakePhrase.trim())) return false;
    if (data.rawText && !_WAKE_PREFIX_RE.test(data.rawText.trim())) return false;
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
    if (this.isSessionActive() && now - this.lastWakeTimestamp < this.debounceMs) {
      console.log(`[WakeLifecycle] Debounced wake event within ${this.debounceMs}ms — ignored`);
      return false;
    }

    // If already in INTERACTION, refresh the session and overlay rather than locking out the user
    if (this.currentState === STATES.INTERACTION) {
      if (data.sessionId && data.sessionId !== this.currentSessionId) {
        if (this.commandInFlight || this.pendingCommands.size || this.isLiveMode) return false;
        this.currentSessionId = data.sessionId;
      }
      console.log(`[WakeLifecycle] Wake phrase re-detected during INTERACTION — refreshing interaction surface`);
      this.lastWakeTimestamp = now;
      this.resetSessionWatchdog();
      if (this.bridge?.showOverlay) {
        this.bridge.showOverlay();
      }
      if (this.bridge?.sendToOverlay) {
        this.bridge.sendToOverlay('overlay:setState', { state: 'LISTENING', command: '' });
      }
      return true;
    }

    if (this.currentState === STATES.DETECTED) {
      console.log(`[WakeLifecycle] In transient state ${this.currentState} — ignoring duplicate wake trigger`);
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
    this.handedToMain = false;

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
    this.commandInFlight = false;
    this.interactionActive = true;
    this._transition(STATES.INTERACTION, 'SESSION_START');
    this._startSessionWatchdog();
    console.log(`[WAKE_SESSION_STARTED] id=${this.currentSessionId} cycle=${this.wakeCount}`);

    return true;
  }

  /**
   * Called when an interaction session finishes (normal command, error, silence timeout, or user dismissal).
   * @param {{ isLive?: boolean, reason?: string }} [options]
   */
  endInteractionSession(options = {}) {
    const isLive = options.isLive !== undefined ? !!options.isLive : this.isLiveMode;
    const reason = options.reason || 'COMMAND_FINISHED';
    const isExplicitDismiss = reason === 'DISMISS_BTN' || reason === 'USER_CLOSE' || reason === 'HIDE_OVERLAY';
    if (!isExplicitDismiss && this.pendingCommands.size) return;
    if (isExplicitDismiss) this.pendingCommands.clear();
    if (isExplicitDismiss || (!this.isSpeaking && !this.isLiveMode)) this.commandInFlight = false;

    if (!isExplicitDismiss) {
      // Guard 1: Never end interaction while Nova is actively speaking!
      if (this.isSpeaking) {
        console.log(`[WakeLifecycle] endInteractionSession deferred — Nova is currently SPEAKING (reason: ${reason})`);
        return;
      }

      // Guard 2: Never end interaction while Live Mode is active!
      if (isLive || this.isLiveMode) {
        console.log(`[WakeLifecycle] Live Mode active — maintaining INTERACTION session (reason: ${reason})`);
        this.currentState = STATES.INTERACTION;
        this.interactionActive = true;
        if (this.bridge?.sendToOverlay) {
          this.bridge.sendToOverlay('overlay:setState', { state: 'LISTENING', command: '' });
        }
        return;
      }
    }

    this._clearSessionWatchdog();

    if (this.currentState !== STATES.INTERACTION && this.currentState !== STATES.DETECTED) {
      if (isExplicitDismiss) {
        this.currentSessionId = null;
        this.isLiveMode = false;
        this.isSpeaking = false;
        this.interactionActive = false;
        this.bridge?.resetVoiceSession?.();
        this.bridge?.sendToBackground?.('wake:reset-to-standby', {});
        this.bridge?.hideOverlay?.();
      }
      console.log(`[WakeLifecycle] endInteractionSession called while in ${this.currentState} — ignoring redundant call`);
      return;
    }

    this.interactionActive = false;
    this.isSpeaking = false;

    // Revoke authority immediately, before animation or any asynchronous callback.
    const endedSessionId = this.currentSessionId;
    this.currentSessionId = null;
    this.isLiveMode = false;

    this._transition(STATES.ENDING, reason);
    console.log(`[WAKE_SESSION_ENDED] id=${endedSessionId} reason=${reason}`);
    this.bridge?.resetVoiceSession?.();
    this.bridge?.sendToBackground?.('wake:reset-to-standby', {});

    // 1. Tell overlay to start smooth collapse visual animation
    if (this.bridge?.sendToOverlay) {
      this.bridge.sendToOverlay('overlay:setState', { state: 'COLLAPSING' });
    }

    // 2. Schedule clean collapse & re-arming
    // Short, non-blocking delay allowing the collapse animation to play
    this._collapseTimer = setTimeout(() => {
      this._collapseTimer = null;

      // Double-check guards before physical hide
      if (!isExplicitDismiss && (this.isLiveMode || this.isSpeaking)) {
        console.log('[WakeLifecycle] Collapse aborted — Live Mode or speaking active during collapse delay');
        this.currentState = STATES.INTERACTION;
        this.interactionActive = true;
        return;
      }

      // Hide the overlay window physically
      if (this.bridge?.hideOverlay) {
        this.bridge.hideOverlay();
      }

      // 3. Enter REARMING phase
      this._transition(STATES.REARMING, 'POST_SESSION_CLEANUP');
      console.log('[WAKE_ENGINE_RESET]');
      console.log('[WAKE_ENGINE_REARMING]');

      // Clean up command-level transient session context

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
    if (reason === 'MIC_INITIALIZATION_FAILED' && this.pendingCommands.size) return;
    this.pendingCommands.clear();
    this.commandInFlight = false;
    console.warn(`[WakeLifecycle] Force recovery triggered: ${reason}`);
    this._clearSessionWatchdog();
    if (this._collapseTimer) clearTimeout(this._collapseTimer);
    if (this._rearmTimer) clearTimeout(this._rearmTimer);
    this._collapseTimer = null;
    this._rearmTimer = null;
    this.currentSessionId = null;
    this.isLiveMode = false;
    this.isSpeaking = false;
    this.interactionActive = false;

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
    this._rearmTimer = setTimeout(() => {
      this._rearmTimer = null;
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
  WakeLifecycleController,
  STATES,
};
