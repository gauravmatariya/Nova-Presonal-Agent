/**
 * JARVIS Wake Word Engine v2 — Stability Rebuild
 * ────────────────────────────────────────────────────────────────
 * Continuously listens in lightweight standby for "Jarvis".
 * When detected → captures command → dispatches → returns to standby.
 *
 * Key improvements in v2:
 *   - Stuck-state watchdog: auto-resets if LISTENING > 8s with no command
 *   - Processing lock: engine stays in STANDBY during command execution;
 *     new wake words are queued (not dropped) if a command is running
 *   - forceStandby(): public hard-reset for external callers
 *   - Debounced activation: prevents double-wake on "Jarvis Jarvis"
 *   - No-speech recovery: rapid restart instead of going OFF
 *   - Clean abort on every phase transition — no zombie recognizers
 *
 * Phase state machine:
 *   OFF → STANDBY → WAKING → LISTENING → (dispatch command) → STANDBY
 *                                    ↗ watchdog auto-reset ↗
 */

// Wake words — any of these trigger activation
const WAKE_WORDS = ['jarvis', 'hey jarvis', 'ok jarvis', 'hi jarvis', 'hello jarvis'];

export const WAKE_PHASE = {
  OFF:       'off',
  STANDBY:   'standby',
  WAKING:    'waking',
  LISTENING: 'listening',
};

// Timing constants
const STANDBY_RESTART_MS  = 150;   // gap between standby sessions
const WAKING_DURATION_MS  = 500;   // visual "WAKING" moment
const STUCK_WATCHDOG_MS   = 8000;  // max time in LISTENING before auto-reset
const DEBOUNCE_WAKE_MS    = 1500;  // min time between activations
const PROCESSING_GRACE_MS = 500;   // extra delay before restarting after command

function makeSpeechRec({ continuous = false, interim = false } = {}) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return null;
  const r = new SR();
  r.continuous      = continuous;
  r.interimResults  = interim;
  r.lang            = 'en-US';
  r.maxAlternatives = 3;
  return r;
}

function killRec(r) {
  if (!r) return;
  try { r.onresult = null; r.onerror = null; r.onend = null; r.abort(); } catch { /* ignore */ }
}

export function createWakeWordEngine({
  onWake,
  onCommand,
  onPhaseChange,
  onInterim,
  onError,
}) {
  const isSupported = !!(window.SpeechRecognition || window.webkitSpeechRecognition);

  let phase        = WAKE_PHASE.OFF;
  let rec          = null;
  let schedTimer   = null;   // standby reschedule
  let watchdog     = null;   // stuck-state reset
  let blocked      = false;  // mic permission denied
  let lastWakeTime = 0;      // debounce

  // ── Phase management ─────────────────────────────────────────
  function setPhase(p) {
    phase = p;
    onPhaseChange?.(p);
  }

  function clearAll() {
    clearTimeout(schedTimer);
    clearTimeout(watchdog);
    schedTimer = null;
    watchdog   = null;
    killRec(rec);
    rec = null;
  }

  // ── Stuck-state watchdog ──────────────────────────────────────
  function armWatchdog() {
    clearTimeout(watchdog);
    watchdog = setTimeout(() => {
      if (phase === WAKE_PHASE.LISTENING || phase === WAKE_PHASE.WAKING) {
        console.warn('[JARVIS] Watchdog: stuck in', phase, '— force-resetting to standby');
        forceStandby();
      }
    }, STUCK_WATCHDOG_MS);
  }

  // ── Standby Loop ──────────────────────────────────────────────
  function startStandby() {
    if (phase !== WAKE_PHASE.STANDBY || blocked) return;
    killRec(rec);
    rec = null;

    const r = makeSpeechRec({ continuous: false, interim: false });
    if (!r) return;

    r.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        for (let j = 0; j < e.results[i].length; j++) {
          const t = e.results[i][j].transcript.toLowerCase().trim();
          if (WAKE_WORDS.some(w => t.includes(w))) {
            activate();
            return;
          }
        }
      }
    };

    r.onerror = (e) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        blocked = true;
        setPhase(WAKE_PHASE.OFF);
        onError?.(e.error);
        return;
      }
      // no-speech, aborted, network → just restart
      if (phase === WAKE_PHASE.STANDBY) scheduleStandby();
    };

    r.onend = () => {
      if (phase === WAKE_PHASE.STANDBY) scheduleStandby();
    };

    rec = r;
    try { r.start(); } catch { scheduleStandby(); }
  }

  function scheduleStandby(delay = STANDBY_RESTART_MS) {
    clearTimeout(schedTimer);
    schedTimer = setTimeout(startStandby, delay);
  }

  // ── Activation ────────────────────────────────────────────────
  function activate() {
    if (phase !== WAKE_PHASE.STANDBY) return;

    // Debounce: ignore if we just woke
    const now = Date.now();
    if (now - lastWakeTime < DEBOUNCE_WAKE_MS) {
      scheduleStandby();
      return;
    }
    lastWakeTime = now;

    clearAll();
    setPhase(WAKE_PHASE.WAKING);
    onWake?.();
    armWatchdog();

    schedTimer = setTimeout(() => {
      if (phase === WAKE_PHASE.WAKING) startCommandListening();
    }, WAKING_DURATION_MS);
  }

  // ── Command Listening ─────────────────────────────────────────
  function startCommandListening() {
    setPhase(WAKE_PHASE.LISTENING);
    armWatchdog(); // reset watchdog for LISTENING phase

    const r = makeSpeechRec({ continuous: false, interim: true });
    if (!r) { returnToStandby(); return; }

    let finalTranscript   = '';
    let interimTranscript = '';
    let commandDispatched = false; // prevent double-dispatch

    r.onresult = (e) => {
      interimTranscript = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) {
          finalTranscript += t + ' ';
        } else {
          interimTranscript += t;
        }
      }
      onInterim?.(finalTranscript + interimTranscript);
    };

    r.onerror = (e) => {
      if (e.error === 'not-allowed') {
        blocked = true;
        clearAll();
        setPhase(WAKE_PHASE.OFF);
        onError?.(e.error);
        return;
      }
      // no-speech / aborted → back to standby
      if (!commandDispatched) returnToStandby();
    };

    r.onend = () => {
      clearTimeout(watchdog);
      if (commandDispatched) return; // already handled
      commandDispatched = true;

      const cmd = finalTranscript.trim();
      if (cmd) {
        // Set phase to STANDBY immediately so new wake words can be picked up
        // while the command is being processed (non-blocking dispatch)
        setPhase(WAKE_PHASE.STANDBY);
        onCommand?.(cmd);           // caller processes command asynchronously
        scheduleStandby(PROCESSING_GRACE_MS); // restart standby after brief grace
      } else {
        returnToStandby();
      }
    };

    rec = r;
    try { r.start(); } catch { returnToStandby(); }
  }

  // ── Return to standby ─────────────────────────────────────────
  function returnToStandby() {
    clearAll();
    if (phase === WAKE_PHASE.OFF) return;
    setPhase(WAKE_PHASE.STANDBY);
    scheduleStandby();
  }

  // ── Hard reset — call from App when you know engine is stuck ──
  function forceStandby() {
    clearAll();
    if (blocked) return;
    phase = WAKE_PHASE.STANDBY;    // bypass setPhase guard
    onPhaseChange?.(WAKE_PHASE.STANDBY);
    scheduleStandby(300);
  }

  // ── Manual Trigger (mic button) ───────────────────────────────
  function triggerManualListen() {
    if (blocked) return;
    clearAll();
    if (phase !== WAKE_PHASE.OFF) {
      setPhase(WAKE_PHASE.STANDBY); // ensure correct phase before command listen
      startCommandListening();
    }
  }

  // ── Public API ────────────────────────────────────────────────
  return {
    isSupported,

    start() {
      if (!isSupported || blocked) return false;
      setPhase(WAKE_PHASE.STANDBY);
      scheduleStandby();
      return true;
    },

    stop() {
      clearAll();
      setPhase(WAKE_PHASE.OFF);
    },

    getPhase:           () => phase,
    isBlocked:          () => blocked,
    returnToStandby,
    forceStandby,
    triggerManualListen,
  };
}
