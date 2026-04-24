/**
 * JARVIS Wake Word Engine v3 — Precision Rebuild
 * ────────────────────────────────────────────────────────────────
 *
 * Five-state machine:
 *   OFF → STANDBY → WAKING → LISTENING → EXECUTING → STANDBY
 *
 * Key design principles:
 *   1. STANDBY is always-on: short-burst sessions with instant restart
 *   2. Commands are dispatched NON-BLOCKING: engine returns to STANDBY
 *      before the caller ever processes the command
 *   3. Every state transition kills the previous recognizer first
 *   4. Confidence filtering: ignores results below threshold
 *   5. 3-second stuck-state watchdog (tunable)
 *   6. Visibility-aware: restarts when tab regains focus
 *   7. Debounce prevents double-wake
 *   8. Manual listen always works via triggerManualListen()
 */

// ── Constants ────────────────────────────────────────────────────
const WAKE_WORDS = ['jarvis', 'hey jarvis', 'ok jarvis', 'hi jarvis', 'hello jarvis'];

const STANDBY_GAP_MS     = 80;    // ms between standby restarts (smaller = faster response)
const WAKING_FLASH_MS    = 400;   // visual "WAKING" pulse duration before command capture
const STUCK_MS           = 3000;  // auto-reset if stuck in LISTENING/WAKING > 3s
const DEBOUNCE_MS        = 1200;  // min time between consecutive wake events
const POST_CMD_GRACE_MS  = 300;   // delay before restarting standby after command dispatch
const MIN_CONFIDENCE     = 0.0;   // minimum speech confidence (0 = accept all, raise to filter noise)
const MIN_CMD_CHARS      = 2;     // ignore commands shorter than this (filters "um", "uh")

// ── Phase enum ────────────────────────────────────────────────────
export const WAKE_PHASE = {
  OFF:       'off',
  STANDBY:   'standby',
  WAKING:    'waking',
  LISTENING: 'listening',
  EXECUTING: 'executing',
};

// ── Helpers ───────────────────────────────────────────────────────
function makeSR(opts = {}) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return null;
  const r          = new SR();
  r.continuous     = opts.continuous ?? false;
  r.interimResults = opts.interim    ?? false;
  r.lang           = 'en-US';
  r.maxAlternatives = opts.alts ?? 2;
  return r;
}

function kill(r) {
  if (!r) return;
  r.onresult = null;
  r.onerror  = null;
  r.onend    = null;
  r.onspeechend = null;
  try { r.abort(); } catch { /* ignore */ }
}

function hasWakeWord(text) {
  const t = text.toLowerCase().trim();
  return WAKE_WORDS.some(w => t.includes(w));
}

// ── Engine factory ────────────────────────────────────────────────
export function createWakeWordEngine({ onWake, onCommand, onPhaseChange, onInterim, onError }) {
  const supported = !!(window.SpeechRecognition || window.webkitSpeechRecognition);

  // Mutable engine state — all in one object for clarity
  const S = {
    phase:       WAKE_PHASE.OFF,
    rec:         null,
    schedTimer:  null,
    watchdog:    null,
    lastWake:    0,
    blocked:     false,
    started:     false,  // has engine.start() been called?
  };

  // ── Internal helpers ──────────────────────────────────────────
  function phase(p) {
    S.phase = p;
    onPhaseChange?.(p);
  }

  function clearTimers() {
    clearTimeout(S.schedTimer);
    clearTimeout(S.watchdog);
    S.schedTimer = null;
    S.watchdog   = null;
  }

  function abortRec() {
    kill(S.rec);
    S.rec = null;
  }

  function reset() {
    clearTimers();
    abortRec();
  }

  // Arm or re-arm the stuck-state watchdog
  function armWatchdog(ms = STUCK_MS) {
    clearTimeout(S.watchdog);
    S.watchdog = setTimeout(() => {
      if (S.phase === WAKE_PHASE.LISTENING || S.phase === WAKE_PHASE.WAKING) {
        console.warn('[JARVIS] Watchdog fired — stuck in', S.phase, '→ forcing standby');
        forceStandby();
      }
    }, ms);
  }

  // ── STANDBY LOOP ─────────────────────────────────────────────
  // Short-burst approach: start() → hear something → end() → start()
  // Chrome allows this indefinitely; no zombie sessions accumulate.
  function standby() {
    if (S.phase !== WAKE_PHASE.STANDBY || S.blocked) return;
    abortRec();

    const r = makeSR({ continuous: false, interim: false, alts: 3 });
    if (!r) return;

    r.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (!e.results[i].isFinal) continue;
        for (let j = 0; j < e.results[i].length; j++) {
          const conf = e.results[i][j].confidence ?? 1;
          const text = e.results[i][j].transcript;
          if (conf >= MIN_CONFIDENCE && hasWakeWord(text)) {
            activate();
            return;
          }
        }
      }
    };

    r.onerror = (e) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        S.blocked = true;
        phase(WAKE_PHASE.OFF);
        onError?.(e.error);
        return;
      }
      // no-speech / aborted / network — just restart loop
      if (S.phase === WAKE_PHASE.STANDBY) schedStandby();
    };

    r.onend = () => {
      if (S.phase === WAKE_PHASE.STANDBY) schedStandby();
    };

    S.rec = r;
    try { r.start(); } catch { schedStandby(200); }
  }

  function schedStandby(delay = STANDBY_GAP_MS) {
    clearTimeout(S.schedTimer);
    S.schedTimer = setTimeout(standby, delay);
  }

  // ── ACTIVATION ───────────────────────────────────────────────
  function activate() {
    if (S.phase !== WAKE_PHASE.STANDBY) return;

    // Debounce: ignore if activated too recently
    const now = Date.now();
    if (now - S.lastWake < DEBOUNCE_MS) {
      schedStandby();
      return;
    }
    S.lastWake = now;

    reset();
    phase(WAKE_PHASE.WAKING);
    onWake?.();
    armWatchdog(WAKING_FLASH_MS + 500); // give extra time for waking flash

    S.schedTimer = setTimeout(() => {
      if (S.phase === WAKE_PHASE.WAKING) listen();
    }, WAKING_FLASH_MS);
  }

  // ── COMMAND LISTENING ────────────────────────────────────────
  function listen() {
    phase(WAKE_PHASE.LISTENING);
    armWatchdog(STUCK_MS);
    abortRec();

    const r = makeSR({ continuous: false, interim: true, alts: 1 });
    if (!r) { toStandby(); return; }

    let final   = '';
    let interim = '';
    let done    = false; // guard against double-dispatch

    r.onresult = (e) => {
      interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const seg = e.results[i][0].transcript;
        if (e.results[i].isFinal) {
          final += seg + ' ';
        } else {
          interim += seg;
        }
      }
      onInterim?.(final + interim);
    };

    r.onerror = (e) => {
      clearTimeout(S.watchdog);
      if (e.error === 'not-allowed') {
        S.blocked = true;
        reset();
        phase(WAKE_PHASE.OFF);
        onError?.(e.error);
        return;
      }
      if (!done) toStandby();
    };

    r.onend = () => {
      clearTimeout(S.watchdog);
      if (done) return;
      done = true;

      const cmd = final.trim();

      // Filter noise: too short, or only the wake word with nothing after
      const cleanCmd = cmd
        .replace(/^(hey |ok |hi |hello )?jarvis[,\s]*/i, '')
        .trim();

      if (cleanCmd.length >= MIN_CMD_CHARS) {
        // ── NON-BLOCKING DISPATCH ────────────────────────────────
        // Return to STANDBY *before* calling onCommand so the engine
        // can pick up the next wake word immediately while the caller
        // processes this command asynchronously.
        phase(WAKE_PHASE.STANDBY);
        onCommand?.(cleanCmd);
        schedStandby(POST_CMD_GRACE_MS);
      } else if (cmd.length >= MIN_CMD_CHARS) {
        // Full transcript had content but cleanCmd didn't — dispatch raw
        phase(WAKE_PHASE.STANDBY);
        onCommand?.(cmd);
        schedStandby(POST_CMD_GRACE_MS);
      } else {
        // Nothing useful heard
        toStandby();
      }
    };

    S.rec = r;
    try { r.start(); } catch { toStandby(); }
  }

  // ── RETURN TO STANDBY ────────────────────────────────────────
  function toStandby(delay = STANDBY_GAP_MS) {
    reset();
    if (S.phase === WAKE_PHASE.OFF) return;
    phase(WAKE_PHASE.STANDBY);
    schedStandby(delay);
  }

  // ── HARD RESET — public, always works ────────────────────────
  function forceStandby() {
    reset();
    if (S.blocked) return;
    // Bypass setPhase guard — directly mutate then notify
    S.phase = WAKE_PHASE.STANDBY;
    onPhaseChange?.(WAKE_PHASE.STANDBY);
    schedStandby(200);
  }

  // ── MANUAL LISTEN (mic button) ───────────────────────────────
  function triggerManualListen() {
    if (S.blocked || !S.started) return;
    reset();
    // Force STANDBY first so startCommandListening guard passes
    S.phase = WAKE_PHASE.STANDBY;
    onPhaseChange?.(WAKE_PHASE.STANDBY);
    listen();
  }

  // ── VISIBILITY RECOVERY ──────────────────────────────────────
  // Chrome pauses Web Speech when tab is hidden. Resume on focus.
  function onVisible() {
    if (document.visibilityState === 'visible' && S.started && !S.blocked) {
      if (S.phase === WAKE_PHASE.STANDBY || S.phase === WAKE_PHASE.OFF) {
        forceStandby();
      }
    }
  }

  // ── PUBLIC API ────────────────────────────────────────────────
  return {
    isSupported: supported,

    start() {
      if (!supported || S.blocked) return false;
      S.started = true;
      phase(WAKE_PHASE.STANDBY);
      schedStandby(STANDBY_GAP_MS);
      document.addEventListener('visibilitychange', onVisible);
      return true;
    },

    stop() {
      S.started = false;
      reset();
      phase(WAKE_PHASE.OFF);
      document.removeEventListener('visibilitychange', onVisible);
    },

    getPhase:           () => S.phase,
    isBlocked:          () => S.blocked,
    returnToStandby:    toStandby,
    forceStandby,
    triggerManualListen,
  };
}
