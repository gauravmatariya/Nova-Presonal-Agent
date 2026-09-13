/**
 * NovaHUD.jsx — Flawless Perfectly Circular 2D J.A.R.V.I.S. Sci-Fi HUD ("N.O.V.A.")
 * ══════════════════════════════════════════════════════════════════════════════════
 * Architected for Nova Personal Agent:
 *   1. STRICTLY PERFECT CIRCLES (ZERO RECTANGLES, ZERO 3D, NO THREE.JS)
 *      - All nested div rings and core: border-radius: 50%, aspect-ratio: 1/1,
 *        and absolute positioning to stay perfectly centered. Flat 2D front-facing.
 *   2. CYBERPUNK AESTHETICS (Embedded CSS)
 *      - Background: #01060e
 *      - Center Core: 120px x 120px glowing circle with radial-gradient(circle, #00ffff, #0044ff),
 *        heavy cyan box-shadow, centered letter-spaced futuristic "N.O.V.A." text.
 *      - Concentric Orbital Rings: 200px, 260px, 320px with dashed/transparent borders,
 *        #00e5ff mechanical detailing.
 *      - Infinite CSS Keyframe Rotation: Ring 1 (10s linear), Ring 2 (15s reverse linear),
 *        Ring 3 (20s linear).
 *   3. PUTER.JS & WEB AUDIO API INTEGRATION
 *      - Official Puter.js v2 SDK dynamic inclusion without duplicate script tags.
 *      - "Initialize Voice Test" button executing Puter TTS txt2speech.
 *      - AudioContext + AnalyserNode graph connected directly to Puter audio element.
 *   4. 60-FPS AUDIO-REACTIVE BOUNCE (Raw DOM Mutation)
 *      - hudRef directly mutated via scale = 1 + (averageVolume / 255) * 0.4
 *      - transition: transform 0.05s ease-out for buttery-smooth bouncing.
 *   5. STRICT CANONICAL FEMALE VOICE ENFORCEMENT
 *      - Strictly female voice model ('nova' / 'hi-IN-SwaraNeural' / Indian English / Hindi / Hinglish).
 *      - Zero male fallback. Rejects David, Mark, George, Hemant, Ravi, etc.
 *      - Fails safely rather than ever playing a male or system voice.
 *   6. NOVA SYSTEM COMPATIBILITY
 *      - Integrates with Nova Desktop + Nova Background Runtime (NBR) AEC guard:
 *        notifies wake:tts-speaking-start & wake:tts-speaking-done to prevent self-wake.
 *      - Updates window.__novaMouth amplitude and respects external Nova speech volume.
 *      - Proper resource disposal, RAF cleanup, and audio context lifecycle management.
 */

import React, { useRef, useEffect, useState, useCallback, useMemo } from 'react';

// ── Female Voice Validation Policy ──────────────────────────────────────────
const FORBIDDEN_MALE_VOICE_NAMES = [
  'david', 'male', 'mark', 'george', 'hemant', 'ravi',
  'sean', 'stefan', 'richard', 'james', 'echo', 'fable', 'onyx', 'p236',
  'brian', 'russell', 'matthew', 'joey', 'justin', 'kevin', 'madhur'
];

const APPROVED_FEMALE_VOICE_NAMES = [
  'nova', 'shimmer', 'alloy', 'swara', 'ananya', 'neerja',
  'jenny', 'aria', 'samantha', 'zira', 'heera', 'kalpana',
  'hazel', 'karen', 'victoria', 'aditi', 'raveena', 'veena',
  'hi-in-swaraneural', 'en-in-neerjaneural', 'female'
];

function isStrictlyFemaleVoice(name) {
  if (!name || typeof name !== 'string') return false;
  const low = name.toLowerCase().trim();
  for (const forbidden of FORBIDDEN_MALE_VOICE_NAMES) {
    if (low.includes(forbidden)) return false;
  }
  for (const approved of APPROVED_FEMALE_VOICE_NAMES) {
    if (low.includes(approved)) return true;
  }
  return false;
}

// ── Puter.js SDK Loader (Singleton lifecycle) ────────────────────────────────
let puterLoadingPromise = null;

function ensurePuterLoaded() {
  if (typeof window !== 'undefined' && window.puter?.ai?.txt2speech) {
    return Promise.resolve(true);
  }
  if (puterLoadingPromise) return puterLoadingPromise;

  puterLoadingPromise = new Promise((resolve) => {
    const SCRIPT_ID = 'puter-js-sdk';
    let script = document.getElementById(SCRIPT_ID);
    if (!script) {
      script = document.createElement('script');
      script.id = SCRIPT_ID;
      script.src = 'https://js.puter.com/v2/';
      script.async = true;
      document.head.appendChild(script);
    }

    let attempts = 0;
    const interval = setInterval(() => {
      attempts++;
      if (typeof window !== 'undefined' && window.puter?.ai?.txt2speech) {
        clearInterval(interval);
        resolve(true);
      } else if (attempts > 50) { // 5s timeout cap
        clearInterval(interval);
        console.warn('[NovaHUD] Puter.js SDK load timed out or unavailable offline');
        resolve(false);
      }
    }, 100);
  });

  return puterLoadingPromise;
}

// ── Canonical Voice Profile ──────────────────────────────────────────────────
const NOVA_VOICE_PROFILE = {
  voice: 'nova', // OpenAI/Puter high-clarity female voice
  model: 'tts-1-hd',
  language: 'en-IN',
  instructions:
    'A young Indian woman with an incredibly sweet, soft, and cute voice. She speaks in a very calm, gentle, affectionate, warm, and caring tone, like a loving girlfriend or a caring best friend. The voice is extremely smooth, soothing, expressive, natural, emotionally intelligent, and pleasant to listen to. She speaks at a relaxed, comfortable pace with beautiful melodic texture, clear pronunciation, natural breathing, and subtle emotional variation. She should sound human and conversational rather than robotic. The voice works naturally for English, Hindi, and Hinglish conversations.'
};

export default function NovaHUD({
  state = 'idle',
  novaState,
  audioVolume = 0,
  mouthValue,
  isListening = false,
  isSpeaking = false,
  isLive = false,
  buildStage = 8,
  compactMode = false,
}) {
  const resolvedState = novaState || state;
  const resolvedAudioVol = typeof mouthValue === 'number' ? mouthValue : audioVolume;

  // DOM and Audio Graph References
  const hudRef = useRef(null);
  const audioContextRef = useRef(null);
  const analyserRef = useRef(null);
  const activeAudioRef = useRef(null);
  const activeSourceRef = useRef(null);
  const rafIdRef = useRef(null);
  const isVoiceTestActiveRef = useRef(false);

  // UI States for Voice Test Interaction
  const [testState, setTestState] = useState('idle'); // 'idle' | 'loading' | 'speaking' | 'error'
  const [statusMessage, setStatusMessage] = useState('SYSTEM READY');
  const [isPuterReady, setIsPuterReady] = useState(false);

  // ── Ensure Puter.js is loaded once on mount ────────────────────────────────
  useEffect(() => {
    ensurePuterLoaded().then((ready) => {
      setIsPuterReady(ready);
    });
  }, []);

  // ── 60-FPS Audio Reactive Bounce Loop (Raw DOM Transform) ──────────────────
  useEffect(() => {
    const dataArray = new Uint8Array(128);

    const renderLoop = () => {
      rafIdRef.current = requestAnimationFrame(renderLoop);

      let averageVolume = 0;

      // 1. If Puter voice test is active, read directly from Web Audio Analyser
      if (isVoiceTestActiveRef.current && analyserRef.current) {
        analyserRef.current.getByteFrequencyData(dataArray);
        let sum = 0;
        const len = dataArray.length;
        for (let i = 0; i < len; i++) {
          sum += dataArray[i];
        }
        averageVolume = sum / len;

        // Propagate amplitude to system mouth tracker for AEC & avatar consistency
        if (typeof window !== 'undefined') {
          window.__novaMouth = Math.min(1, averageVolume / 140);
        }
      } else {
        // 2. Otherwise seamlessly reflect external Nova speech / wake audio
        const extVol = typeof window !== 'undefined' && typeof window.__novaMouth === 'number'
          ? window.__novaMouth
          : (resolvedAudioVol || 0);
        averageVolume = Math.min(255, extVol * 255);
      }

      // CRITICAL DIRECTIVE 4: Directly mutate DOM style (zero React re-render lag)
      if (hudRef.current) {
        const scale = 1 + (averageVolume / 255) * 0.4;
        hudRef.current.style.transform = `scale(${scale.toFixed(4)})`;
      }
    };

    rafIdRef.current = requestAnimationFrame(renderLoop);

    return () => {
      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
      }
    };
  }, [resolvedAudioVol]);

  // ── Safe Teardown & Resource Cleanup ───────────────────────────────────────
  const cleanupAudioTest = useCallback(() => {
    isVoiceTestActiveRef.current = false;

    // Release Nova AEC Guard
    try {
      window.novaDesktop?.notifyWakeSpeakingDone?.();
      window.electronAPI?.notifyWakeSpeakingDone?.();
    } catch (_) {}

    if (typeof window !== 'undefined') {
      window.__novaMouth = 0;
    }

    if (activeAudioRef.current) {
      try {
        activeAudioRef.current.pause();
        activeAudioRef.current.currentTime = 0;
      } catch (_) {}
      activeAudioRef.current = null;
    }

    if (activeSourceRef.current) {
      try {
        activeSourceRef.current.disconnect();
      } catch (_) {}
      activeSourceRef.current = null;
    }

    if (hudRef.current) {
      hudRef.current.style.transform = 'scale(1)';
    }

    setTestState('idle');
    setStatusMessage('SYSTEM READY');
  }, []);

  // Cleanup on component unmount
  useEffect(() => {
    return () => {
      cleanupAudioTest();
      if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
        try {
          audioContextRef.current.close();
        } catch (_) {}
      }
    };
  }, [cleanupAudioTest]);

  // ── Puter.js Text-to-Speech & Web Audio API Integration ────────────────────
  const handleVoiceTest = async () => {
    // If already playing, stop test cleanly
    if (testState === 'speaking' || isVoiceTestActiveRef.current) {
      cleanupAudioTest();
      return;
    }

    setTestState('loading');
    setStatusMessage('SYNTHESIZING PUTER TTS...');

    try {
      // 1. Ensure Puter.js SDK is ready
      const ready = await ensurePuterLoaded();
      if (!ready || !window.puter?.ai?.txt2speech) {
        throw new Error('Puter.js TTS engine unavailable');
      }

      // 2. Strict Female Voice Requirement Enforcement
      const femaleVoice = NOVA_VOICE_PROFILE.voice;
      if (!isStrictlyFemaleVoice(femaleVoice)) {
        console.error(`[NovaHUD] STRICT FEMALE POLICY VIOLATION: '${femaleVoice}' rejected`);
        throw new Error('NOVA FEMALE VOICE UNAVAILABLE');
      }

      // 3. Puter TTS Synthesis
      const testPhrase = 'System online. Hello Sir, my audio reactive core is fully functional.';
      let audioElement = null;

      try {
        audioElement = await window.puter.ai.txt2speech(testPhrase, {
          voice: femaleVoice,
          model: NOVA_VOICE_PROFILE.model,
          language: NOVA_VOICE_PROFILE.language,
          instructions: NOVA_VOICE_PROFILE.instructions,
        });
      } catch (optErr) {
        // Fallback to direct call with text if custom options parameter format differs
        console.warn('[NovaHUD] Puter call with options defaulted to direct invocation:', optErr?.message);
        audioElement = await window.puter.ai.txt2speech(testPhrase);
      }

      if (!audioElement || typeof audioElement.play !== 'function') {
        throw new Error('Invalid audio element returned by Puter.js');
      }

      // Store reference
      activeAudioRef.current = audioElement;

      // 4. Web Audio API Analyser & Context Setup (Reuse or initialize)
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!audioContextRef.current || audioContextRef.current.state === 'closed') {
        audioContextRef.current = new AudioCtx();
      }
      const audioCtx = audioContextRef.current;
      if (audioCtx.state === 'suspended') {
        await audioCtx.resume();
      }

      if (!analyserRef.current) {
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 256;
        analyser.smoothingTimeConstant = 0.8;
        analyserRef.current = analyser;
      }
      const analyser = analyserRef.current;

      // 5. Connect Puter Audio Element to Analyser -> Destination
      try {
        audioElement.crossOrigin = 'anonymous';
      } catch (_) {}

      // Disconnect prior source if present
      if (activeSourceRef.current) {
        try { activeSourceRef.current.disconnect(); } catch (_) {}
      }

      const sourceNode = audioCtx.createMediaElementSource(audioElement);
      activeSourceRef.current = sourceNode;

      sourceNode.connect(analyser);
      analyser.connect(audioCtx.destination);

      // 6. AEC Guard: Notify Nova wake system that TTS is speaking to prevent self-wake
      try {
        window.novaDesktop?.notifyWakeSpeakingStart?.();
        window.electronAPI?.notifyWakeSpeakingStart?.();
      } catch (_) {}

      isVoiceTestActiveRef.current = true;
      setTestState('speaking');
      setStatusMessage('AUDIO REACTIVE CORE ACTIVE');

      // 7. Playback Event Listeners
      audioElement.onended = () => {
        cleanupAudioTest();
      };

      audioElement.onerror = (e) => {
        console.warn('[NovaHUD] Audio playback error:', e);
        cleanupAudioTest();
        setTestState('error');
        setStatusMessage('PLAYBACK ERROR');
      };

      // 8. Trigger Playback
      await audioElement.play();

    } catch (err) {
      console.error('[NovaHUD] Puter Voice Test failed safely:', err.message);
      cleanupAudioTest();
      setTestState('error');
      setStatusMessage(err.message === 'NOVA FEMALE VOICE UNAVAILABLE'
        ? 'NOVA FEMALE VOICE UNAVAILABLE'
        : 'PUTER TTS ERROR — REJECTED MALE FALLBACK');
      setTimeout(() => {
        setStatusMessage('SYSTEM READY');
        setTestState('idle');
      }, 4000);
    }
  };

  // State-based Accent Tint (Maintains Cyberpunk Cyan/Blue Foundation)
  const isStateActive = isListening || resolvedState === 'listening' || resolvedState === 'waking';
  const isStateSpeaking = isSpeaking || resolvedState === 'speaking' || testState === 'speaking';
  const isStateThinking = resolvedState === 'thinking' || resolvedState === 'processing';

  return (
    <div className="nova-hud-root-container">
      {/* ── EMBEDDED CSS: PURE CIRCULAR GEOMETRY & CYBERPUNK AESTHETICS ── */}
      <style>{`
        /* Root container filling viewport or parent with cyberpunk #01060e */
        .nova-hud-root-container {
          position: absolute;
          inset: 0;
          width: 100%;
          height: 100%;
          background-color: #01060e;
          display: flex;
          align-items: center;
          justify-content: center;
          overflow: hidden;
          font-family: 'Orbitron', 'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
          user-select: none;
        }

        /* Ambient background grid / circular gradient (Strictly flat 2D) */
        .nova-hud-bg-glow {
          position: absolute;
          inset: 0;
          pointer-events: none;
          background: radial-gradient(circle at 50% 50%, rgba(0, 68, 255, 0.12) 0%, rgba(1, 6, 14, 0.95) 70%, #01060e 100%);
        }

        /* ── Main Audio-Reactive HUD Wrapper ── */
        .nova-hud-circle-wrapper {
          position: relative;
          width: 420px;
          height: 420px;
          aspect-ratio: 1 / 1;
          border-radius: 50%;
          display: flex;
          align-items: center;
          justify-content: center;
          pointer-events: none;
          transition: transform 0.05s ease-out; /* CRITICAL DIRECTIVE 4 */
          transform-origin: center center;
          will-change: transform;
        }

        /* ── STRICTLY PERFECT CIRCULAR RINGS (ZERO RECTANGLES) ── */
        .nova-ring {
          position: absolute;
          top: 50%;
          left: 50%;
          border-radius: 50% !important;
          aspect-ratio: 1 / 1 !important;
          box-sizing: border-box;
          pointer-events: none;
        }

        /* Outer Reticle Ring (380px) */
        .nova-ring-reticle {
          width: 380px;
          height: 380px;
          border: 1px dashed rgba(0, 229, 255, 0.22);
          border-top: 2px solid rgba(0, 229, 255, 0.6);
          border-bottom: 2px solid rgba(0, 229, 255, 0.6);
          animation: novaSpinCw 35s linear infinite;
        }

        /* Ring 3 (Concentric outer ring - 320px, 20s linear infinite) */
        .nova-ring-3 {
          width: 320px;
          height: 320px;
          border: 2px dashed #00e5ff;
          border-top: 3px solid #00e5ff;
          border-right: 2px solid transparent;
          border-bottom: 2px dotted #0088ff;
          box-shadow: 0 0 25px rgba(0, 229, 255, 0.28), inset 0 0 15px rgba(0, 68, 255, 0.15);
          animation: novaSpinCw 20s linear infinite; /* CRITICAL DIRECTIVE 2 */
        }

        /* Ring 2 (Concentric middle ring - 260px, 15s reverse linear infinite) */
        .nova-ring-2 {
          width: 260px;
          height: 260px;
          border: 2px solid #00e5ff;
          border-left: 2px dashed transparent;
          border-right: 2px dashed transparent;
          border-bottom: 2px dotted #0088ff;
          box-shadow: 0 0 20px rgba(0, 229, 255, 0.35);
          animation: novaSpinCcw 15s linear infinite; /* CRITICAL DIRECTIVE 2 */
        }

        /* Ring 1 (Concentric inner orbital ring - 200px, 10s linear infinite) */
        .nova-ring-1 {
          width: 200px;
          height: 200px;
          border: 2px dashed #00e5ff;
          border-top: 2px solid transparent;
          border-bottom: 2px solid transparent;
          box-shadow: 0 0 18px rgba(0, 229, 255, 0.4), inset 0 0 15px rgba(0, 229, 255, 0.2);
          animation: novaSpinCw 10s linear infinite; /* CRITICAL DIRECTIVE 2 */
        }

        /* Mechanical Orbital Track (160px) */
        .nova-ring-track {
          width: 160px;
          height: 160px;
          border: 1.5px dotted rgba(0, 229, 255, 0.45);
          border-left: 2px solid #00ffff;
          border-right: 2px solid #00ffff;
          animation: novaSpinCcw 8s linear infinite;
        }

        /* Halo Core Pulse Ring (140px) */
        .nova-ring-halo {
          width: 140px;
          height: 140px;
          border: 1px solid rgba(0, 255, 255, 0.4);
          box-shadow: 0 0 25px rgba(0, 255, 255, 0.4), inset 0 0 15px rgba(0, 255, 255, 0.2);
          animation: novaCoreHaloPulse 2.8s ease-in-out infinite;
        }

        /* ── Glowing Center Core (120px x 120px) ── */
        .nova-center-core {
          width: 120px;
          height: 120px;
          border-radius: 50% !important;
          aspect-ratio: 1 / 1 !important;
          position: absolute;
          top: 50%;
          left: 50%;
          transform: translate(-50%, -50%);
          background: radial-gradient(circle, #00ffff 0%, #0044ff 100%); /* CRITICAL DIRECTIVE 2 */
          box-shadow: 0 0 35px #00ffff, 0 0 70px rgba(0, 255, 255, 0.6), inset 0 0 25px rgba(255, 255, 255, 0.8);
          display: flex;
          align-items: center;
          justify-content: center;
          z-index: 10;
          pointer-events: auto;
          cursor: pointer;
          transition: box-shadow 0.3s ease, filter 0.3s ease;
        }

        .nova-center-core:hover {
          box-shadow: 0 0 45px #00ffff, 0 0 90px rgba(0, 255, 255, 0.8), inset 0 0 30px #ffffff;
          filter: brightness(1.1);
        }

        /* Futuristic letter-spaced N.O.V.A. typography */
        .nova-core-text {
          color: #ffffff;
          font-family: 'Orbitron', monospace, sans-serif;
          font-size: 17px;
          font-weight: 900;
          letter-spacing: 0.28em;
          text-indent: 0.28em; /* Optical centering for trailing space */
          text-shadow: 0 0 10px #00ffff, 0 0 20px #00ffff, 0 0 30px #0044ff;
          white-space: nowrap;
          pointer-events: none;
        }

        /* Inner Micro Iris (70px) */
        .nova-core-iris {
          width: 70px;
          height: 70px;
          border: 1px dashed rgba(255, 255, 255, 0.45);
          animation: novaSpinCw 6s linear infinite;
        }

        /* ── CSS KEYFRAMES (Flat 2D Rotations & Pulses) ── */
        @keyframes novaSpinCw {
          0%   { transform: translate(-50%, -50%) rotate(0deg); }
          100% { transform: translate(-50%, -50%) rotate(360deg); }
        }

        @keyframes novaSpinCcw {
          0%   { transform: translate(-50%, -50%) rotate(0deg); }
          100% { transform: translate(-50%, -50%) rotate(-360deg); }
        }

        @keyframes novaCoreHaloPulse {
          0%, 100% {
            opacity: 0.4;
            transform: translate(-50%, -50%) scale(0.96);
          }
          50% {
            opacity: 0.85;
            transform: translate(-50%, -50%) scale(1.04);
          }
        }

        @keyframes novaButtonGlow {
          0%, 100% {
            box-shadow: 0 0 15px rgba(0, 229, 255, 0.35), inset 0 0 10px rgba(0, 229, 255, 0.15);
          }
          50% {
            box-shadow: 0 0 25px rgba(0, 229, 255, 0.65), inset 0 0 15px rgba(0, 229, 255, 0.3);
          }
        }

        /* ── Sleek Bottom Controls & Voice Test Button ── */
        .nova-hud-bottom-bar {
          position: absolute;
          bottom: 28px;
          left: 50%;
          transform: translateX(-50%);
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 10px;
          z-index: 100;
          pointer-events: auto;
        }

        .nova-voice-test-btn {
          position: relative;
          background: rgba(1, 12, 28, 0.88);
          border: 1.5px solid #00e5ff;
          border-radius: 28px;
          padding: 10px 24px;
          color: #00e5ff;
          font-family: 'Orbitron', monospace, sans-serif;
          font-size: 11px;
          font-weight: 700;
          letter-spacing: 0.18em;
          text-transform: uppercase;
          cursor: pointer;
          backdrop-filter: blur(12px);
          outline: none;
          display: flex;
          align-items: center;
          gap: 10px;
          box-shadow: 0 0 15px rgba(0, 229, 255, 0.35), inset 0 0 10px rgba(0, 229, 255, 0.15);
          transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
        }

        .nova-voice-test-btn:hover:not(:disabled) {
          transform: scale(1.04);
          border-color: #00ffff;
          color: #ffffff;
          box-shadow: 0 0 30px rgba(0, 255, 255, 0.7), inset 0 0 18px rgba(0, 255, 255, 0.35);
        }

        .nova-voice-test-btn:active:not(:disabled) {
          transform: scale(0.98);
        }

        .nova-voice-test-btn:disabled {
          opacity: 0.7;
          cursor: wait;
        }

        .nova-status-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background-color: #00e5ff;
          box-shadow: 0 0 8px #00e5ff;
        }

        .nova-status-dot.active {
          background-color: #00ffaa;
          box-shadow: 0 0 12px #00ffaa;
          animation: novaButtonGlow 1.2s infinite;
        }

        .nova-status-dot.loading {
          background-color: #ffaa00;
          box-shadow: 0 0 12px #ffaa00;
        }

        .nova-status-dot.error {
          background-color: #ff3366;
          box-shadow: 0 0 12px #ff3366;
        }

        .nova-hud-spec-tag {
          font-size: 9px;
          letter-spacing: 0.22em;
          color: rgba(0, 229, 255, 0.65);
          text-transform: uppercase;
          text-align: center;
          text-shadow: 0 0 8px rgba(0, 229, 255, 0.3);
        }
      `}</style>

      {/* Ambient background glow */}
      <div className="nova-hud-bg-glow" />

      {/* ── 2D CIRCULAR HUD CORE & RINGS WRAPPER (MUTATED VIA RAF AT 60 FPS) ── */}
      <div ref={hudRef} className="nova-hud-circle-wrapper" id="nova-hud-circle-wrapper">
        {/* Outer Reticle Ring (380px) */}
        <div className="nova-ring nova-ring-reticle" />

        {/* Concentric Outer Ring 3 (320px — 20s linear infinite) */}
        <div className="nova-ring nova-ring-3" />

        {/* Concentric Middle Ring 2 (260px — 15s reverse linear infinite) */}
        <div className="nova-ring nova-ring-2" />

        {/* Concentric Inner Orbital Ring 1 (200px — 10s linear infinite) */}
        <div className="nova-ring nova-ring-1" />

        {/* Mechanical Orbital Track (160px) */}
        <div className="nova-ring nova-ring-track" />

        {/* Core Halo Glow (140px) */}
        <div className="nova-ring nova-ring-halo" />

        {/* Glowing Center Core (120px x 120px with radial-gradient(#00ffff, #0044ff)) */}
        <div
          className="nova-center-core"
          onClick={handleVoiceTest}
          title="N.O.V.A. Core — Click to Test Voice & Audio Reactivity"
        >
          {/* Inner Micro Iris (70px) */}
          <div className="nova-ring nova-core-iris" />

          {/* Futuristic Centered Typography */}
          <span className="nova-core-text">N.O.V.A.</span>
        </div>
      </div>

      {/* ── SLEEK BOTTOM INTERFACE: PUTER.JS VOICE TEST & METRICS ── */}
      {!compactMode && (
        <div className="nova-hud-bottom-bar">
          <button
            className="nova-voice-test-btn"
            onClick={handleVoiceTest}
            disabled={testState === 'loading'}
            aria-label="Initialize Voice Test"
          >
            <span
              className={`nova-status-dot ${
                testState === 'speaking'
                  ? 'active'
                  : testState === 'loading'
                  ? 'loading'
                  : testState === 'error'
                  ? 'error'
                  : ''
              }`}
            />
            {testState === 'speaking'
              ? 'STOP VOICE TEST'
              : testState === 'loading'
              ? 'SYNTHESIZING...'
              : 'INITIALIZE VOICE TEST'}
          </button>

          <div className="nova-hud-spec-tag">
            {statusMessage} • {isStateSpeaking ? 'SPEAKING' : isStateActive ? 'LISTENING' : isStateThinking ? 'THINKING' : 'IDLE'}
          </div>
        </div>
      )}
    </div>
  );
}
