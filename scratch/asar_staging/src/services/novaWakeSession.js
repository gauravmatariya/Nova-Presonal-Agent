/**
 * novaWakeSession.js — Authoritative Wake Session State Machine
 * ══════════════════════════════════════════════════════════════
 *
 * Single source of truth for the Nova wake layer lifecycle.
 * No other component should independently manage wake state.
 *
 * States:
 *   STANDBY → ARMING → WAKE_DETECTED → WAKING → LISTENING
 *   → CAPTURING → PROCESSING → HANDOFF → EXECUTING → SPEAKING
 *   → COMPLETING → COLLAPSING → RETURNING_TO_STANDBY → ERROR
 *
 * Prevents duplicate sessions, serializes transitions, and
 * dispatches state events to the overlay renderer and tray.
 */

// ── State Enum ─────────────────────────────────────────────────────
export const WAKE_SESSION_STATE = {
  STANDBY:              'STANDBY',
  ARMING:               'ARMING',
  WAKE_DETECTED:        'WAKE_DETECTED',
  WAKING:               'WAKING',
  LISTENING:            'LISTENING',
  CAPTURING:            'CAPTURING',
  PROCESSING:           'PROCESSING',
  HANDOFF:              'HANDOFF',
  EXECUTING:            'EXECUTING',
  SPEAKING:             'SPEAKING',
  COMPLETING:           'COMPLETING',
  LIVE:                 'LIVE',
  COLLAPSING:           'COLLAPSING',
  RETURNING_TO_STANDBY: 'RETURNING_TO_STANDBY',
  ERROR:                'ERROR',
};

// ── Valid Transitions ───────────────────────────────────────────────
const VALID_TRANSITIONS = {
  STANDBY:              ['ARMING', 'WAKE_DETECTED', 'WAKING', 'LISTENING', 'LIVE', 'ERROR'],
  ARMING:               ['WAKE_DETECTED', 'WAKING', 'STANDBY', 'ERROR'],
  WAKE_DETECTED:        ['WAKING', 'LISTENING', 'LIVE', 'STANDBY', 'ERROR'],
  WAKING:               ['LISTENING', 'LIVE', 'PROCESSING', 'STANDBY', 'ERROR'],
  LISTENING:            ['CAPTURING', 'PROCESSING', 'LIVE', 'COLLAPSING', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  CAPTURING:            ['PROCESSING', 'LISTENING', 'LIVE', 'COLLAPSING', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  PROCESSING:           ['HANDOFF', 'EXECUTING', 'SPEAKING', 'COMPLETING', 'LIVE', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  HANDOFF:              ['EXECUTING', 'STANDBY', 'ERROR'],
  EXECUTING:            ['SPEAKING', 'COMPLETING', 'PROCESSING', 'LIVE', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  SPEAKING:             ['COMPLETING', 'LISTENING', 'CAPTURING', 'LIVE', 'COLLAPSING', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  COMPLETING:           ['COLLAPSING', 'LISTENING', 'LIVE', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  LIVE:                 ['LISTENING', 'CAPTURING', 'PROCESSING', 'SPEAKING', 'COMPLETING', 'COLLAPSING', 'STANDBY', 'WAKE_DETECTED', 'ERROR'],
  COLLAPSING:           ['RETURNING_TO_STANDBY', 'STANDBY', 'WAKE_DETECTED'],
  RETURNING_TO_STANDBY: ['STANDBY', 'WAKE_DETECTED'],
  ERROR:                ['STANDBY', 'RETURNING_TO_STANDBY', 'WAKE_DETECTED'],
};

// ── Session Context ─────────────────────────────────────────────────
const _ctx = {
  sessionId:     null,
  wakePhrase:    null,
  confidence:    0,
  timestamp:     null,
  rawText:       null,
  utterance:     null,
  activeTask:    null,
  currentApp:    null,
};

// ── Machine ─────────────────────────────────────────────────────────
let _state     = WAKE_SESSION_STATE.STANDBY;
let _listeners = [];
let _transitionLock = false;

function _canTransition(from, to) {
  return (VALID_TRANSITIONS[from] || []).includes(to);
}

function _emit(state, data) {
  _listeners.forEach((fn) => {
    try { fn(state, data); } catch (e) {
      console.warn('[NovaWakeSession] Listener error:', e.message);
    }
  });

  // Bridge to tray + overlay via preload IPC if available
  if (typeof window !== 'undefined' && window.novaDesktop?.notifyWakeState) {
    window.novaDesktop.notifyWakeState(state, data || {});
  }
}

/**
 * Transition to a new state.
 * @param {string} newState — one of WAKE_SESSION_STATE values
 * @param {object} [data]   — optional payload for listeners
 * @returns {boolean} — true if transition succeeded
 */
export function transitionTo(newState, data = {}) {
  if (_transitionLock) {
    console.warn(`[NovaWakeSession] Transition blocked (locked): ${_state} → ${newState}`);
    return false;
  }

  if (_state === newState) return true; // idempotent

  if (!_canTransition(_state, newState)) {
    console.warn(`[NovaWakeSession] Invalid transition: ${_state} → ${newState}`);
    return false;
  }

  const prev = _state;
  _state = newState;
  console.log(`[NovaWakeSession] ${prev} → ${newState}`, data);

  // Update context for relevant states
  if (data) {
    if (data.sessionId)  _ctx.sessionId  = data.sessionId;
    if (data.wakePhrase) _ctx.wakePhrase = data.wakePhrase;
    if (data.confidence) _ctx.confidence = data.confidence;
    if (data.timestamp)  _ctx.timestamp  = data.timestamp;
    if (data.rawText)    _ctx.rawText    = data.rawText;
    if (data.utterance)  _ctx.utterance  = data.utterance;
    if (data.currentApp) _ctx.currentApp = data.currentApp;
  }

  _emit(newState, { ...data, _from: prev, _to: newState, ctx: { ..._ctx } });
  return true;
}

/**
 * Force transition (bypasses validation — use only for error recovery).
 */
export function forceTransitionTo(newState, data = {}) {
  const prev = _state;
  _state = newState;
  console.warn(`[NovaWakeSession] FORCED transition: ${prev} → ${newState}`);
  _emit(newState, { ...data, _forced: true, _from: prev });
  return true;
}

/**
 * Subscribe to state changes.
 * @param {Function} fn — called with (newState, data)
 * @returns {Function} — unsubscribe function
 */
export function onStateChange(fn) {
  _listeners.push(fn);
  return () => {
    _listeners = _listeners.filter((l) => l !== fn);
  };
}

/** Returns the current wake session state string. */
export function getState() { return _state; }

/** Returns the current session context (id, wakePhrase, confidence, etc.) */
export function getContext() { return { ..._ctx }; }

/** Returns true if the machine is in any active (non-standby) state. */
export function isActive() {
  return _state !== WAKE_SESSION_STATE.STANDBY &&
         _state !== WAKE_SESSION_STATE.RETURNING_TO_STANDBY;
}

/** Returns true if currently listening for a command. */
export function isListening() {
  return _state === WAKE_SESSION_STATE.LISTENING ||
         _state === WAKE_SESSION_STATE.CAPTURING;
}

/** Returns true if currently processing/executing. */
export function isProcessing() {
  return _state === WAKE_SESSION_STATE.PROCESSING ||
         _state === WAKE_SESSION_STATE.HANDOFF ||
         _state === WAKE_SESSION_STATE.EXECUTING;
}

/** Returns true if Nova is speaking. */
export function isSpeaking() {
  return _state === WAKE_SESSION_STATE.SPEAKING;
}

/**
 * Begin a new wake session.
 * Always accepts the new wake trigger, cleanly resetting any previous session.
 */
export function beginWakeSession({ sessionId, wakePhrase, confidence, timestamp, rawText }) {
  if (isActive()) {
    console.log('[NovaWakeSession] Resetting previous active session for new wake trigger');
    _state = WAKE_SESSION_STATE.STANDBY;
  }

  _ctx.sessionId  = sessionId || `WAKE_${Date.now()}`;
  _ctx.wakePhrase = wakePhrase || 'nova';
  _ctx.confidence = confidence || 1;
  _ctx.timestamp  = timestamp  || Date.now();
  _ctx.rawText    = rawText    || wakePhrase;

  return transitionTo(WAKE_SESSION_STATE.WAKE_DETECTED, { sessionId: _ctx.sessionId, wakePhrase: _ctx.wakePhrase, confidence: _ctx.confidence, timestamp: _ctx.timestamp });
}

/**
 * Collapse the wake session back to standby.
 * Guaranteed to reach STANDBY synchronously.
 */
export function collapseToStandby() {
  console.log('[NovaWakeSession] Collapsing to STANDBY from:', _state);
  _state = WAKE_SESSION_STATE.STANDBY;
  Object.assign(_ctx, {
    sessionId: null, wakePhrase: null, confidence: 0,
    timestamp: null, rawText: null, utterance: null,
  });
  _emit(WAKE_SESSION_STATE.STANDBY, { _forced: true });
}

/**
 * Build the wake handoff payload for Nova Master.
 * This is the structured object sent to the backend /api/nova/chat.
 */
export function buildHandoffPayload(utterance) {
  _ctx.utterance = utterance;

  return {
    utterance,
    wakePhrase:  _ctx.wakePhrase   || 'nova',
    confidence:  _ctx.confidence   || 0,
    sessionId:   _ctx.sessionId    || `WAKE_${Date.now()}`,
    timestamp:   _ctx.timestamp    || Date.now(),
    currentApp:  _ctx.currentApp   || 'unknown',
    rawText:     _ctx.rawText      || utterance,
  };
}

/** Reset context (call on new session start) */
export function resetContext() {
  Object.assign(_ctx, {
    sessionId: null, wakePhrase: null, confidence: 0,
    timestamp: null, rawText: null, utterance: null,
    activeTask: null, currentApp: null,
  });
}
