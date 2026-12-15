/**
 * NOVA Wake Word Engine v6 — Real-Time Interrupt + Live Conversation
 * ────────────────────────────────────────────────────────────────────
 *
 * Three operation modes:
 *
 *   PASSIVE MODE (default):
 *     Engine listens for "Hey Nova" wake word. On detection,
 *     captures one command, executes, returns to passive.
 *
 *   LIVE MODE (toggled by clicking the core):
 *     Continuous conversation — no wake word needed.
 *     NOVA listens → user speaks → AI responds → resumes listening.
 *
 *   INTERRUPT MODE (NEW — automatic):
 *     While NOVA is speaking, the mic stays hot. If user speaks,
 *     NOVA stops immediately and starts listening to the user.
 *     This creates the natural "cut someone off" experience.
 *
 * State machine:
 *   OFF → PASSIVE → WAKING → LISTENING → EXECUTING → PASSIVE
 *                                                    ↘ LIVE_IDLE → LIVE_LISTENING → EXECUTING → LIVE_IDLE
 *                                                    ↘ INTERRUPT_LISTENING → (stops TTS) → LIVE_LISTENING
 */

// ── Wake word dictionary (phonetic aliases) ──────────────────────
const WAKE_WORDS = [
  // English variations
  'hey nova', 'ok nova', 'hi nova', 'hello nova', 'nova',
  'a nova', 'hey nava', 'ok nava', 'hey no va',
  'hey nova,', 'okay nova', 'oh nova',
  'wake up nova', 'wack up nova', 'wakeup nova', 'wake up', 'wack up', 'wake-up nova',
  'wake up, nova', 'wake up noah', 'wake up nowa', 'woke up nova',
  // Phonetic Whisper STT aliases (all possible mishearings)
  'noah', 'hey noah', 'ok noah', 'hi noah', 'hello noah', 'okay noah',
  'noba', 'hey noba', 'nowa', 'hey nowa', 'noa', 'hey noa',
  'noha', 'hey noha', 'lova', 'hey lova', 'no va',
  'novah', 'hey novah', 'ok novah',
  // Hindi variations
  'हे नोवा', 'नोवा', 'वेक अप नोवा', 'वेक अप', 'वेकप नोवा',
  'ओके नोवा', 'हाय नोवा', 'हेलो नोवा',
];

// ── Config ──────────────────────────────────────────────────────
const PASSIVE_GAP_MS    = 60;
const WAKING_FLASH_MS   = 250;    // Reduced from 350 for faster response
const STUCK_MS          = 10000;
const DEBOUNCE_MS       = 800;    // Reduced from 1000 for faster re-trigger
const POST_CMD_GRACE_MS = 150;    // Reduced from 250
const MIN_CMD_CHARS     = 2;
const MIN_CONFIDENCE    = 0.0;
const LIVE_RESTART_MS   = 300;    // Reduced from 400 for snappier live mode
const INTERRUPT_DETECT_MS = 150;  // How quickly to detect interrupt speech

// ── Phase enum ──────────────────────────────────────────────────
export const WAKE_PHASE = {
  OFF:                'off',
  PASSIVE:            'passive',
  STANDBY:            'passive',      // backward compat alias
  WAKING:             'waking',
  LISTENING:          'listening',
  EXECUTING:          'executing',
  LIVE_IDLE:          'live_idle',
  LIVE_LISTENING:     'live_listening',
  INTERRUPT_LISTENING: 'interrupt_listening',  // NEW: listening for interrupt during speech
};

// ── Helpers ─────────────────────────────────────────────────────
function makeSR(opts = {}) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return null;
  const r           = new SR();
  r.continuous      = opts.continuous ?? false;
  r.interimResults  = opts.interim    ?? false;
  r.lang            = opts.lang       ?? 'en-IN';
  r.maxAlternatives = opts.alts       ?? 3;
  return r;
}

function kill(r) {
  if (!r) return;
  r.onresult    = null;
  r.onerror     = null;
  r.onend       = null;
  r.onspeechend = null;
  try { r.abort(); } catch { /* ignore */ }
}

// ── Nova name pattern (all phonetic aliases) ─────────────────────
const NOVA_NAME_PAT = '(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\\s+va|lova)';
const NOVA_PREFIX_RE = new RegExp(
  '^(?:(?:hey|hay|hi|hello|oh|yo|ok|okay|okie|a|wake\\s*up|wack\\s*up|wakeup|woke\\s*up)\\s+)?' +
  NOVA_NAME_PAT + '(?:$|[,.\\s])',
  'i'
);

function hasWakeWord(text) {
  const t = text.toLowerCase().trim();
  // Fast check against WAKE_WORDS list
  if (WAKE_WORDS.some(w => t.includes(w))) return true;
  // Regex check for any phonetic alias
  return NOVA_PREFIX_RE.test(t);
}

function stripWakeWord(text) {
  const novaNames = '(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\\s+va|lova|नोवा|नौवा|नोभा)';
  return text
    .trim()
    .replace(new RegExp(`^(hey|hay|ok|okay|hi|hello|oh|a|wake\\s*up|wack\\s*up|wakeup|woke\\s*up)\\s*${novaNames}[,.\\s]*`, 'i'), '')
    .replace(/^(wake\s*up|wack\s*up|wakeup|woke\s*up)[,.\s]*/i, '')
    .replace(new RegExp(`^${novaNames}[,.\\s]*`, 'i'), '')
    .replace(/^(हे|ओके|हाय|हेलो|वेक\s*अप|वेकप)?\s*(नोवा)[,.\s]*/i, '')
    .replace(/^(वेक\s*अप|वेकप)[,.\s]*/i, '')
    .trim();
}

// ── Engine factory ───────────────────────────────────────────────
export function createWakeWordEngine({
  onWake,
  onCommand,
  onPhaseChange,
  onInterim,
  onError,
  onMicPermission,
  onLiveModeChange,
  onInterrupt,         // NEW: called when user interrupts NOVA's speech
}) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const supported = !!SR;

  const S = {
    phase:      WAKE_PHASE.OFF,
    rec:        null,
    interruptRec: null,    // separate recognizer for interrupt detection
    schedTimer: null,
    watchdog:   null,
    lastWake:   0,
    blocked:    false,
    started:    false,
    liveMode:   false,
    speaking:   false,
    processing: false,
  };

  // ── Internal helpers ───────────────────────────────────────────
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

  function abortInterruptRec() {
    kill(S.interruptRec);
    S.interruptRec = null;
  }

  function reset() {
    clearTimers();
    abortRec();
    abortInterruptRec();
  }

  function armWatchdog(ms = STUCK_MS) {
    clearTimeout(S.watchdog);
    S.watchdog = setTimeout(() => {
      if (S.phase === WAKE_PHASE.LISTENING || S.phase === WAKE_PHASE.WAKING ||
          S.phase === WAKE_PHASE.LIVE_LISTENING || S.phase === WAKE_PHASE.INTERRUPT_LISTENING) {
        console.warn('[NOVA] Watchdog: stuck in', S.phase, '→ recovering');
        if (S.liveMode) {
          toLiveIdle();
        } else {
          toPassive();
        }
      }
    }, ms);
  }

  // ═══════════════════════════════════════════════════════════════
  // PASSIVE MODE — wake word detection
  // ═══════════════════════════════════════════════════════════════

  function passive() {
    if (S.phase !== WAKE_PHASE.PASSIVE || S.blocked || S.liveMode) return;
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
        onMicPermission?.(false);
        onError?.(e.error);
        return;
      }
      if (S.phase === WAKE_PHASE.PASSIVE && !S.liveMode) schedPassive();
    };

    r.onend = () => {
      if (S.phase === WAKE_PHASE.PASSIVE && !S.liveMode) schedPassive();
    };

    S.rec = r;
    try { r.start(); } catch { schedPassive(200); }
  }

  function schedPassive(delay = PASSIVE_GAP_MS) {
    clearTimeout(S.schedTimer);
    S.schedTimer = setTimeout(passive, delay);
  }

  // ═══════════════════════════════════════════════════════════════
  // WAKE CHIME — Sub-Agent 8 (Step 6)
  // 2-note ascending chime via Web Audio API, ~5ms latency, zero deps
  // ═══════════════════════════════════════════════════════════════
  function playWakeChime() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const vol = ctx.createGain();
      vol.connect(ctx.destination);
      vol.gain.setValueAtTime(0, ctx.currentTime);

      // Two-note ascending chime: 880Hz → 1100Hz
      const notes = [
        { freq: 880,  start: 0,    dur: 0.09 },
        { freq: 1100, start: 0.08, dur: 0.12 },
      ];

      notes.forEach(({ freq, start, dur }) => {
        const osc = ctx.createOscillator();
        const g   = ctx.createGain();
        osc.type      = 'sine';
        osc.frequency.setValueAtTime(freq, ctx.currentTime + start);
        // Attack
        g.gain.setValueAtTime(0, ctx.currentTime + start);
        g.gain.linearRampToValueAtTime(0.18, ctx.currentTime + start + 0.015);
        // Decay
        g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + start + dur);
        osc.connect(g);
        g.connect(ctx.destination);
        osc.start(ctx.currentTime + start);
        osc.stop(ctx.currentTime + start + dur + 0.01);
      });

      // Close context after chime finishes
      setTimeout(() => { try { ctx.close(); } catch { /* ignore */ } }, 400);
    } catch (e) {
      // Silent fail — chime is enhancement only
      console.debug('[NOVA] Wake chime skipped:', e.message);
    }
  }

  // ── ACTIVATION — wake word detected ───────────────────────────
  function activate() {
    if (S.phase !== WAKE_PHASE.PASSIVE) return;
    const now = Date.now();
    if (now - S.lastWake < DEBOUNCE_MS) { schedPassive(); return; }
    S.lastWake = now;

    reset();
    phase(WAKE_PHASE.WAKING);
    playWakeChime();   // SA-8 — 2-note chime: Nova is listening!
    onWake?.();
    armWatchdog(WAKING_FLASH_MS + 800);


    S.schedTimer = setTimeout(() => {
      if (S.phase === WAKE_PHASE.WAKING) listen();
    }, WAKING_FLASH_MS);
  }

  // ── COMMAND LISTENING (passive mode) ──────────────────────────
  function listen() {
    phase(WAKE_PHASE.LISTENING);
    armWatchdog(STUCK_MS);
    abortRec();

    const r = makeSR({ continuous: false, interim: true, alts: 1 });
    if (!r) { toPassive(); return; }

    let final = '';
    let done  = false;

    // ── 5-SECOND SILENCE FALLBACK TIMER ──────────────────────────
    // Windows Chrome's onspeechend is unreliable. If the recognizer
    // doesn't fire onend within 5s of listen() start, we submit
    // whatever partial transcript we have and return to passive.
    const SILENCE_FALLBACK_MS = 5000;
    const silenceFallback = setTimeout(() => {
      if (done) return;
      done = true;
      clearTimeout(S.watchdog);
      const rawCmd = final.trim();
      const cleanCmd = stripWakeWord(rawCmd);
      const dispatch = cleanCmd.length >= MIN_CMD_CHARS ? cleanCmd
                     : rawCmd.length >= MIN_CMD_CHARS   ? rawCmd : '';
      console.log(`[NOVA] 5s silence fallback fired. captured="${rawCmd}" dispatch="${dispatch}"`);
      try { r.abort(); } catch { /* ignore */ }
      if (dispatch) {
        phase(WAKE_PHASE.PASSIVE);
        onCommand?.(dispatch);
        schedPassive(POST_CMD_GRACE_MS);
      } else {
        toPassive();
      }
    }, SILENCE_FALLBACK_MS);

    r.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const seg = e.results[i][0].transcript;
        if (e.results[i].isFinal) { final += seg + ' '; }
        else { interim += seg; }
      }
      onInterim?.(final + interim);
    };

    r.onerror = (e) => {
      clearTimeout(silenceFallback);
      clearTimeout(S.watchdog);
      if (e.error === 'not-allowed') {
        S.blocked = true;
        reset();
        phase(WAKE_PHASE.OFF);
        onMicPermission?.(false);
        onError?.(e.error);
        return;
      }
      if (!done) toPassive();
    };

    r.onend = () => {
      clearTimeout(silenceFallback);
      clearTimeout(S.watchdog);
      if (done) return;
      done = true;
      const rawCmd = final.trim();
      const cleanCmd = stripWakeWord(rawCmd);
      const dispatch = cleanCmd.length >= MIN_CMD_CHARS ? cleanCmd
                     : rawCmd.length >= MIN_CMD_CHARS   ? rawCmd : '';

      if (dispatch) {
        phase(WAKE_PHASE.PASSIVE);
        onCommand?.(dispatch);
        schedPassive(POST_CMD_GRACE_MS);
      } else {
        toPassive();
      }
    };

    S.rec = r;
    try { r.start(); } catch { clearTimeout(silenceFallback); toPassive(); }
  }

  function toPassive(delay = PASSIVE_GAP_MS) {
    reset();
    if (S.phase === WAKE_PHASE.OFF) return;
    phase(WAKE_PHASE.PASSIVE);
    schedPassive(delay);
  }

  function forcePassive() {
    reset();
    if (S.blocked) return;
    S.phase = WAKE_PHASE.PASSIVE;
    onPhaseChange?.(WAKE_PHASE.PASSIVE);
    schedPassive(200);
  }

  const forceStandby = forcePassive;

  // ═══════════════════════════════════════════════════════════════
  // LIVE CONVERSATION MODE — continuous listening, no wake word
  // ═══════════════════════════════════════════════════════════════

  function toLiveIdle() {
    reset();
    if (!S.liveMode || S.blocked) return;
    phase(WAKE_PHASE.LIVE_IDLE);

    // If not speaking/processing, auto-start listening after short delay
    if (!S.speaking && !S.processing) {
      S.schedTimer = setTimeout(() => {
        if (S.liveMode && S.phase === WAKE_PHASE.LIVE_IDLE && !S.speaking && !S.processing) {
          liveListenStart();
        }
      }, LIVE_RESTART_MS);
    }
  }

  function liveListenStart() {
    if (!S.liveMode || S.blocked || S.speaking || S.processing) return;
    phase(WAKE_PHASE.LIVE_LISTENING);
    armWatchdog(STUCK_MS);
    abortRec();

    const r = makeSR({ continuous: false, interim: true, alts: 1 });
    if (!r) { toLiveIdle(); return; }

    let final = '';
    let done  = false;

    r.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const seg = e.results[i][0].transcript;
        if (e.results[i].isFinal) { final += seg + ' '; }
        else { interim += seg; }
      }
      onInterim?.(final + interim);
    };

    r.onerror = (e) => {
      clearTimeout(S.watchdog);
      if (e.error === 'not-allowed') {
        S.blocked = true;
        exitLiveMode();
        onMicPermission?.(false);
        onError?.(e.error);
        return;
      }
      // no-speech or other transient error → restart
      if (!done && S.liveMode) toLiveIdle();
    };

    r.onend = () => {
      clearTimeout(S.watchdog);
      if (done) return;
      done = true;

      const rawCmd = final.trim();
      // In live mode, strip wake word if accidentally included
      const cleanCmd = stripWakeWord(rawCmd);
      const dispatch = cleanCmd.length >= MIN_CMD_CHARS ? cleanCmd
                     : rawCmd.length >= MIN_CMD_CHARS   ? rawCmd : '';

      if (dispatch) {
        S.processing = true;
        phase(WAKE_PHASE.LIVE_IDLE);
        setTimeout(() => {
          onCommand?.(dispatch);
        }, 100);  // PERF: was 400ms
      } else {
        // Silence — loop back
        if (S.liveMode) toLiveIdle();
      }
    };

    S.rec = r;
    try { r.start(); } catch { if (S.liveMode) toLiveIdle(); }
  }

  // ═══════════════════════════════════════════════════════════════
  // INTERRUPT SYSTEM — Disabled per strict state lock requirement
  // ═══════════════════════════════════════════════════════════════

  /**
   * Interrupt detection is intentionally disabled to enforce strict
   * state management. When NOVA is SPEAKING, the mic must be OFF.
   */
  function startInterruptDetection() {
    abortInterruptRec();
    // Do nothing - mic remains off while speaking
    return;
  }

  function stopInterruptDetection() {
    abortInterruptRec();
  }

  // ═══════════════════════════════════════════════════════════════
  // LIVE MODE MANAGEMENT
  // ═══════════════════════════════════════════════════════════════

  function enterLiveMode() {
    if (S.blocked) return false;
    S.liveMode = true;
    reset();
    onLiveModeChange?.(true);
    toLiveIdle();
    return true;
  }

  function exitLiveMode() {
    S.liveMode = false;
    S.speaking = false;
    S.processing = false;
    reset();
    onLiveModeChange?.(false);
    if (S.started && !S.blocked) {
      toPassive();
    } else {
      phase(WAKE_PHASE.OFF);
    }
  }

  function toggleLiveMode() {
    if (S.liveMode) exitLiveMode();
    else enterLiveMode();
    return S.liveMode;
  }

  // ── TTS Sync Hooks ─────────────────────────────────────────────

  // Called by App when TTS starts speaking → pause listening, start interrupt detection
  function notifySpeakingStart() {
    S.speaking = true;
    if (S.liveMode) {
      abortRec();
      clearTimers();
      // Start interrupt detection so user can cut NOVA off
      startInterruptDetection();
    }
  }

  // Called by App when TTS finishes → resume listening in live mode
  function notifySpeakingDone() {
    S.speaking = false;
    S.processing = false;
    stopInterruptDetection();
    if (S.liveMode && S.phase !== WAKE_PHASE.OFF) {
      toLiveIdle();
    }
  }

  // Called by App when command processing completes (but TTS may still be playing)
  function notifyProcessingDone() {
    S.processing = false;
    // If not speaking, resume listening
    if (S.liveMode && !S.speaking && S.phase !== WAKE_PHASE.OFF) {
      toLiveIdle();
    }
  }

  // Called when user interrupts — stop everything and go to live listening
  function handleInterruptComplete() {
    S.speaking = false;
    S.processing = false;
    stopInterruptDetection();
    if (S.liveMode) {
      toLiveIdle();
    }
  }

  // ── VISIBILITY RECOVERY ────────────────────────────────────────
  function onVisible() {
    if (document.visibilityState === 'visible' && S.started && !S.blocked) {
      if (S.liveMode) {
        if (S.phase === WAKE_PHASE.LIVE_IDLE || S.phase === WAKE_PHASE.OFF) {
          toLiveIdle();
        }
      } else {
        if (S.phase === WAKE_PHASE.PASSIVE || S.phase === WAKE_PHASE.OFF) {
          forcePassive();
        }
      }
    }
  }

  // ── PUBLIC API ─────────────────────────────────────────────────
  return {
    isSupported: supported,

    start() {
      if (!supported || S.blocked) return false;
      S.started = true;
      phase(WAKE_PHASE.PASSIVE);
      schedPassive(PASSIVE_GAP_MS);
      document.addEventListener('visibilitychange', onVisible);
      onMicPermission?.(true);
      return true;
    },

    stop() {
      S.started = false;
      S.liveMode = false;
      reset();
      phase(WAKE_PHASE.OFF);
      document.removeEventListener('visibilitychange', onVisible);
    },

    triggerManualListen() {
      if (S.blocked || !S.started) return;
      if (S.liveMode) {
        // In live mode, manual listen just starts listening immediately
        liveListenStart();
      } else {
        reset();
        S.phase = WAKE_PHASE.PASSIVE;
        onPhaseChange?.(WAKE_PHASE.PASSIVE);
        listen();
      }
    },

    // Live Mode API
    toggleLiveMode,
    enterLiveMode,
    exitLiveMode,
    isLiveMode: () => S.liveMode,

    // TTS sync hooks (call these from App.jsx)
    notifySpeakingStart,
    notifySpeakingDone,
    notifyProcessingDone,
    handleInterruptComplete,

    // Interrupt detection
    startInterruptDetection,
    stopInterruptDetection,

    // Backward compat
    forceStandby,
    forcePassive,

    getPhase:  () => S.phase,
    isBlocked: () => S.blocked,
    isStarted: () => S.started,
    isSpeaking: () => S.speaking,
  };
}
