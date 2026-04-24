/**
 * JARVIS Wake Word Engine
 * ────────────────────────────────────────────────────────────────
 * Continuously listens in lightweight standby mode for "Jarvis".
 * When detected, activates full command listening, captures the
 * spoken command, then returns to standby automatically.
 *
 * Design goals:
 *   - Low CPU: uses short single-shot recognition sessions (not
 *     one forever-running stream) — browser engine sleeps between
 *   - Graceful: handles mic permission denied, browser support
 *   - No conflicts with manual mic button
 *   - Clean phase state machine: off → standby → waking → listening
 *
 * Usage:
 *   const engine = createWakeWordEngine({ onWake, onCommand, onPhaseChange });
 *   engine.start();   // begin standby
 *   engine.stop();    // disable completely
 *   engine.isSupported // boolean
 */

// Wake words — any of these trigger activation
const WAKE_WORDS = ['jarvis', 'hey jarvis', 'ok jarvis', 'hi jarvis', 'hello jarvis'];

// Phases
export const WAKE_PHASE = {
  OFF:       'off',       // disabled
  STANDBY:   'standby',  // low-power, listening for wake word only
  WAKING:    'waking',   // wake word just detected, brief visual moment
  LISTENING: 'listening', // capturing command
};

const STANDBY_RESTART_MS = 200;  // gap between standby sessions (low CPU)
const WAKING_DURATION_MS = 600;  // "Jarvis activated" visual pause

function getSpeechRec() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return null;
  const r = new SR();
  r.continuous      = false;   // single utterance — stops cleanly each time
  r.interimResults  = false;   // standby: final only (saves CPU)
  r.lang            = 'en-US';
  r.maxAlternatives = 3;
  return r;
}

/**
 * Create a wake word engine instance.
 *
 * @param {Object} opts
 * @param {Function} opts.onWake         - Called when wake word detected
 * @param {Function} opts.onCommand      - Called with (transcriptString) when command captured
 * @param {Function} opts.onPhaseChange  - Called with (WAKE_PHASE) on every phase transition
 * @param {Function} [opts.onInterim]    - Called with (partialTranscript) during listening
 * @param {Function} [opts.onError]      - Called with (errorCode) on mic permission etc.
 *
 * @returns {{ start, stop, isSupported, getPhase, triggerManualListen }}
 */
export function createWakeWordEngine({
  onWake,
  onCommand,
  onPhaseChange,
  onInterim,
  onError,
}) {
  const isSupported = !!(window.SpeechRecognition || window.webkitSpeechRecognition);
  let phase   = WAKE_PHASE.OFF;
  let rec     = null;
  let timer   = null;
  let blocked = false; // mic permission denied

  function setPhase(p) {
    phase = p;
    onPhaseChange?.(p);
  }

  // ── Standby Loop ──────────────────────────────────────────────
  function startStandby() {
    if (phase !== WAKE_PHASE.STANDBY || blocked) return;

    // Clean up any previous recognition
    if (rec) {
      try { rec.onresult = null; rec.onend = null; rec.onerror = null; rec.stop(); }
      catch { /* ignore */ }
      rec = null;
    }

    const r = getSpeechRec();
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
      // aborted, no-speech, network — schedule restart
      if (phase === WAKE_PHASE.STANDBY) scheduleStandby();
    };

    r.onend = () => {
      // Recognition session ended naturally — restart standby loop
      if (phase === WAKE_PHASE.STANDBY) scheduleStandby();
    };

    rec = r;
    try { r.start(); } catch { scheduleStandby(); }
  }

  function scheduleStandby() {
    clearTimeout(timer);
    timer = setTimeout(startStandby, STANDBY_RESTART_MS);
  }

  // ── Activation ────────────────────────────────────────────────
  function activate() {
    if (phase !== WAKE_PHASE.STANDBY) return;

    // Stop standby recognition
    clearTimeout(timer);
    if (rec) {
      try { rec.onresult = null; rec.onend = null; rec.onerror = null; rec.stop(); }
      catch { /* ignore */ }
      rec = null;
    }

    setPhase(WAKE_PHASE.WAKING);
    onWake?.();

    // Brief visual pause, then start command capture
    timer = setTimeout(() => {
      if (phase === WAKE_PHASE.WAKING) {
        startCommandListening();
      }
    }, WAKING_DURATION_MS);
  }

  // ── Command Listening ─────────────────────────────────────────
  function startCommandListening() {
    setPhase(WAKE_PHASE.LISTENING);

    const r = getSpeechRec();
    if (!r) {
      returnToStandby();
      return;
    }

    r.interimResults = true;  // show live transcript during command
    let finalTranscript = '';
    let interimTranscript = '';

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
        setPhase(WAKE_PHASE.OFF);
        onError?.(e.error);
        return;
      }
      returnToStandby();
    };

    r.onend = () => {
      const cmd = finalTranscript.trim();
      if (cmd) {
        onCommand?.(cmd);
      } else {
        // Nothing captured — return to standby silently
        returnToStandby();
      }
    };

    rec = r;
    try { r.start(); } catch { returnToStandby(); }
  }

  // ── Return to standby ─────────────────────────────────────────
  // Called after command is captured (or failed). App.jsx calls
  // this after send() completes so we don't restart too early.
  function returnToStandby() {
    if (phase === WAKE_PHASE.OFF) return;
    setPhase(WAKE_PHASE.STANDBY);
    scheduleStandby();
  }

  // ── Manual Trigger (for mic button → still returns to standby) ─
  function triggerManualListen() {
    if (blocked) return;
    // Stop standby if running
    clearTimeout(timer);
    if (rec) {
      try { rec.onresult = null; rec.onend = null; rec.onerror = null; rec.stop(); }
      catch { /* stop() may throw if already stopped — safe to ignore */ }
      rec = null;
    }
    if (phase === WAKE_PHASE.STANDBY || phase === WAKE_PHASE.OFF) {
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
      clearTimeout(timer);
      if (rec) {
        try { rec.onresult = null; rec.onend = null; rec.onerror = null; rec.stop(); }
        catch { /* stop() may throw if already stopped — safe to ignore */ }
        rec = null;
      }
      setPhase(WAKE_PHASE.OFF);
    },

    getPhase: () => phase,
    returnToStandby,
    triggerManualListen,
  };
}
