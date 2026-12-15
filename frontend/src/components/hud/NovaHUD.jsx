/** Nova's audio-reactive HUD and voice test using the configured backend voice. */
import React, { useRef, useEffect, useState, useCallback } from 'react';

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
  const audioUrlRef = useRef(null);
  const voiceRequestRef = useRef(null);
  const activeSourceRef = useRef(null);
  const rafIdRef = useRef(null);
  const isVoiceTestActiveRef = useRef(false);

  // UI States for Voice Test Interaction
  const [testState, setTestState] = useState('idle'); // 'idle' | 'loading' | 'speaking' | 'error'
  const [statusMessage, setStatusMessage] = useState('SYSTEM READY');
  // ── 60-FPS Audio Reactive Bounce Loop (Raw DOM Transform) ──────────────────
  useEffect(() => {
    const dataArray = new Uint8Array(128);
    let disposed = false;

    const renderLoop = () => {
      if (disposed || (typeof document !== 'undefined' && document.hidden)) {
        rafIdRef.current = 0;
        return;
      }
      rafIdRef.current = requestAnimationFrame(renderLoop);

      let averageVolume = 0;

      // 1. If the voice test is active, read directly from Web Audio Analyser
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

    const handleVisibility = () => {
      if (typeof document !== 'undefined' && !document.hidden && !disposed && !rafIdRef.current) {
        rafIdRef.current = requestAnimationFrame(renderLoop);
      }
    };

    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', handleVisibility);
      if (!document.hidden) {
        rafIdRef.current = requestAnimationFrame(renderLoop);
      }
    } else {
      rafIdRef.current = requestAnimationFrame(renderLoop);
    }

    return () => {
      disposed = true;
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', handleVisibility);
      }
      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = 0;
      }
    };
  }, [resolvedAudioVol]);

  // ── Safe Teardown & Resource Cleanup ───────────────────────────────────────
  const cleanupAudioTest = useCallback(() => {
    const wasPlaying = isVoiceTestActiveRef.current;
    isVoiceTestActiveRef.current = false;
    voiceRequestRef.current?.abort();
    voiceRequestRef.current = null;

    // Release Nova AEC Guard
    if (wasPlaying) {
      try {
        window.novaDesktop?.notifyWakeSpeakingDone?.();
        window.electronAPI?.notifyWakeSpeakingDone?.();
      } catch (_) {}
    }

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

    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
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

  // Voice tests share the same configured voice as normal replies.
  const handleVoiceTest = async () => {
    // If already playing, stop test cleanly
    if (testState === 'speaking' || isVoiceTestActiveRef.current) {
      cleanupAudioTest();
      return;
    }

    setTestState('loading');
    setStatusMessage('PREPARING VOICE...');
    const request = new AbortController();
    voiceRequestRef.current = request;

    try {
      const timeout = setTimeout(() => request.abort(), 20000);
      let clip;
      try {
        const response = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/tts`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: 'Namaste! Main Nova hoon. Aapki awaaz sun rahi hoon.' }),
          signal: request.signal,
        });
        if (!response.ok) throw new Error('Voice service unavailable');
        clip = await response.blob();
      } finally {
        clearTimeout(timeout);
      }
      if (request.signal.aborted || voiceRequestRef.current !== request) return;
      audioUrlRef.current = URL.createObjectURL(clip);
      const audioElement = new Audio(audioUrlRef.current);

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

      // 5. Connect the audio element to Analyser -> Destination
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
      audioElement.onplaying = () => {
        setTestState('speaking');
        setStatusMessage('VOICE ACTIVE');
      };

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
      if (voiceRequestRef.current !== request) return;
      console.error('[NovaHUD] Voice test failed:', err.message);
      cleanupAudioTest();
      setTestState('error');
      setStatusMessage('VOICE UNAVAILABLE — TRY AGAIN');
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
          transition: box-shadow 0.3s ease, filter 0.3s ease;
        }

        .nova-center-core[title]:hover {
          cursor: pointer;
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
          onClick={compactMode ? undefined : handleVoiceTest}
          title={compactMode ? undefined : 'N.O.V.A. Core — Click to Test Voice & Audio Reactivity'}
        >
          {/* Inner Micro Iris (70px) */}
          <div className="nova-ring nova-core-iris" />

          {/* Futuristic Centered Typography */}
          <span className="nova-core-text">N.O.V.A.</span>
        </div>
      </div>

      {/* ── SLEEK BOTTOM INTERFACE: VOICE TEST & METRICS ── */}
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
