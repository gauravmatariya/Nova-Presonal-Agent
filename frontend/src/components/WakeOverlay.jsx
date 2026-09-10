/**
 * WakeOverlay.jsx — Nova Premium Voice Wake Overlay (Siri & Google Assistant Style)
 * ══════════════════════════════════════════════════════════════════════════════════════
 *
 * Provides a stunning, fluid, organic assistant wake experience for Windows:
 *   - Luminous multi-spectral fluid energy orb (Cyan, Emerald, Violet, Gold)
 *   - Audio-reactive frequency ripples and breathing core
 *   - Sleek frosted-glass floating dynamic island pill
 *   - Real-time speech transcript streaming
 *   - Seamless bidirectional state machine integration (STANDBY ↔ WAKING ↔ LISTENING ↔ PROCESSING ↔ SPEAKING)
 *   - Reliable auto-collapse and zero session locking
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { askBrainStream } from '../services/brain.js';
import voiceController, { verifyMicrophoneAccess } from '../services/desktopVoice.js';
import desktopTtsQueue from '../services/desktopTtsQueue.js';
import {
  WAKE_SESSION_STATE,
  transitionTo,
  beginWakeSession,
  collapseToStandby,
  buildHandoffPayload,
  getState as getWakeState,
} from '../services/novaWakeSession.js';

// ── State Palette ──────────────────────────────────────────────────
const STATE_THEMES = {
  STANDBY:    { primary: '#00e5ff', secondary: '#8b5cf6', label: 'STANDBY', glow: 'rgba(0, 229, 255, 0.2)' },
  WAKING:     { primary: '#00e5ff', secondary: '#fbbf24', label: 'WAKING UP', glow: 'rgba(0, 229, 255, 0.4)' },
  LISTENING:  { primary: '#10ffaa', secondary: '#00e5ff', label: 'LISTENING...', glow: 'rgba(16, 255, 170, 0.45)' },
  CAPTURING:  { primary: '#10ffaa', secondary: '#00e5ff', label: 'HEARING YOU...', glow: 'rgba(16, 255, 170, 0.45)' },
  PROCESSING: { primary: '#8b5cf6', secondary: '#ec4899', label: 'THINKING...', glow: 'rgba(139, 92, 246, 0.45)' },
  HANDOFF:    { primary: '#8b5cf6', secondary: '#00e5ff', label: 'ROUTING...', glow: 'rgba(139, 92, 246, 0.4)' },
  EXECUTING:  { primary: '#8b5cf6', secondary: '#00e5ff', label: 'EXECUTING...', glow: 'rgba(139, 92, 246, 0.4)' },
  SPEAKING:   { primary: '#00e5ff', secondary: '#10ffaa', label: 'NOVA SPEAKING', glow: 'rgba(0, 229, 255, 0.45)' },
  COMPLETING: { primary: '#10ffaa', secondary: '#00e5ff', label: 'DONE', glow: 'rgba(16, 255, 170, 0.3)' },
  COLLAPSING: { primary: '#00e5ff', secondary: '#8b5cf6', label: '', glow: 'rgba(0, 229, 255, 0.1)' },
  ERROR:      { primary: '#ff3366', secondary: '#f59e0b', label: 'TRY AGAIN', glow: 'rgba(255, 51, 102, 0.4)' },
};

// ── Siri / Assistant Organic Fluid Orb Canvas ───────────────────────
function SiriOrbCanvas({ wakeState, mouthVal }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    const width = canvas.width = 240;
    const height = canvas.height = 240;
    const cx = width / 2;
    const cy = height / 2;

    let animId;
    let step = 0;
    let currentVol = 0;

    const render = () => {
      step += 0.04;
      ctx.clearRect(0, 0, width, height);

      // Target volume smoothing
      const targetVol = typeof mouthVal === 'number' ? mouthVal : 0;
      currentVol += (targetVol - currentVol) * 0.25;

      const isListening = wakeState === 'LISTENING' || wakeState === 'CAPTURING';
      const isSpeaking  = wakeState === 'SPEAKING';
      const isThinking  = wakeState === 'PROCESSING' || wakeState === 'HANDOFF';

      // Base radius calculation
      const dynamicVol = isSpeaking ? currentVol : (isListening ? 0.35 : (isThinking ? 0.25 : 0.15));
      const baseRadius = 52 + dynamicVol * 30;

      // 1. Ambient Outer Glow Aura
      const outerGrad = ctx.createRadialGradient(cx, cy, baseRadius * 0.4, cx, cy, baseRadius * 1.8);
      if (isListening) {
        outerGrad.addColorStop(0, 'rgba(16, 255, 170, 0.35)');
        outerGrad.addColorStop(0.5, 'rgba(0, 229, 255, 0.18)');
        outerGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      } else if (isThinking) {
        outerGrad.addColorStop(0, 'rgba(139, 92, 246, 0.4)');
        outerGrad.addColorStop(0.6, 'rgba(236, 72, 153, 0.15)');
        outerGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      } else if (isSpeaking) {
        outerGrad.addColorStop(0, 'rgba(0, 229, 255, 0.45)');
        outerGrad.addColorStop(0.5, 'rgba(16, 255, 170, 0.22)');
        outerGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      } else {
        outerGrad.addColorStop(0, 'rgba(0, 229, 255, 0.3)');
        outerGrad.addColorStop(0.6, 'rgba(251, 191, 36, 0.15)');
        outerGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      }
      ctx.fillStyle = outerGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, baseRadius * 1.8, 0, Math.PI * 2);
      ctx.fill();

      // 2. Multi-layered Fluid Wave Layers (Siri Style Undulation)
      const layers = [
        { color: 'rgba(0, 229, 255, 0.75)', freq: 3, speed: 1.2, offset: 0, radMod: 1.0 },
        { color: 'rgba(139, 92, 246, 0.70)', freq: 4, speed: -0.9, offset: Math.PI / 3, radMod: 0.92 },
        { color: 'rgba(16, 255, 170, 0.65)', freq: 5, speed: 1.5, offset: Math.PI / 2, radMod: 0.85 },
      ];

      layers.forEach((layer) => {
        ctx.save();
        ctx.beginPath();
        const pts = 36;
        for (let i = 0; i <= pts; i++) {
          const theta = (i / pts) * Math.PI * 2;
          const wobble = Math.sin(theta * layer.freq + step * layer.speed + layer.offset);
          const amp = (isSpeaking || isListening) ? (8 + dynamicVol * 16) : (isThinking ? 6 : 4);
          const r = (baseRadius * layer.radMod) + wobble * amp;
          const x = cx + Math.cos(theta) * r;
          const y = cy + Math.sin(theta) * r;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.fillStyle = layer.color;
        ctx.globalCompositeOperation = 'screen';
        ctx.filter = 'blur(6px)';
        ctx.fill();
        ctx.restore();
      });

      // 3. Inner Radiant Core
      ctx.save();
      const coreGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, baseRadius * 0.75);
      coreGrad.addColorStop(0, '#ffffff');
      coreGrad.addColorStop(0.3, isListening ? '#10ffaa' : (isThinking ? '#c084fc' : '#00e5ff'));
      coreGrad.addColorStop(0.85, isThinking ? '#7c3aed' : '#0066cc');
      coreGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, baseRadius * 0.75, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // 4. Rotating Energy Particles
      ctx.save();
      const particleCount = isThinking ? 12 : 8;
      for (let p = 0; p < particleCount; p++) {
        const pAngle = (p / particleCount) * Math.PI * 2 + (step * (isThinking ? 2.2 : 0.8));
        const pDist = baseRadius * (0.95 + Math.sin(step * 2 + p) * 0.15);
        const px = cx + Math.cos(pAngle) * pDist;
        const py = cy + Math.sin(pAngle) * pDist;

        ctx.fillStyle = '#ffffff';
        ctx.shadowColor = isListening ? '#10ffaa' : '#00e5ff';
        ctx.shadowBlur = 8;
        ctx.beginPath();
        ctx.arc(px, py, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      animId = requestAnimationFrame(render);
    };

    animId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(animId);
  }, [wakeState, mouthVal]);

  return (
    <canvas
      ref={canvasRef}
      style={{
        width: 200,
        height: 200,
        display: 'block',
        pointerEvents: 'none',
        filter: 'drop-shadow(0 0 16px rgba(0, 229, 255, 0.45))',
      }}
    />
  );
}

// ── Siri Soundwave Equalizer Bars ──────────────────────────────────
function SiriWaveBars({ active, isSpeaking, color }) {
  const bars = [0.4, 0.8, 0.6, 1.0, 0.7, 0.85, 0.5];
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 3.5, height: 18 }}>
      {bars.map((h, i) => (
        <div
          key={i}
          style={{
            width: 3,
            borderRadius: 99,
            background: color,
            boxShadow: `0 0 8px ${color}`,
            height: active ? `${Math.max(25, h * 100)}%` : '25%',
            animation: active ? `siriBarBounce ${0.35 + (i % 3) * 0.12}s ease-in-out infinite alternate` : 'none',
            animationDelay: `${i * 0.08}s`,
            transition: 'height 0.2s ease',
          }}
        />
      ))}
    </div>
  );
}

// ── Main WakeOverlay Component ─────────────────────────────────────
export default function WakeOverlay() {
  const [wakeState, setWakeState]   = useState('STANDBY');
  const [transcript, setTranscript] = useState('');
  const [visible, setVisible]       = useState(false);
  const [mouthVal, setMouthVal]     = useState(0);

  const collapseTimer = useRef(null);
  const silenceTimer  = useRef(null);

  // ── AEC Bridge — tell IPC when TTS is speaking ──────────────────
  useEffect(() => {
    window.__novaWakeOverlayMouth = (v) => {
      setMouthVal(v);
      window.__novaMouth = v;
    };
    return () => { window.__novaWakeOverlayMouth = null; };
  }, []);

  // ── Body & Mode Setup on Mount ───────────────────────────────────
  useEffect(() => {
    document.body.classList.add('wake-overlay-mode');
    document.documentElement.classList.add('wake-overlay-mode');

    const isDesktop = typeof window !== 'undefined' && !!window.novaDesktop;
    if (isDesktop) {
      desktopTtsQueue.setVoiceController(voiceController);
    }

    return () => {
      document.body.classList.remove('wake-overlay-mode');
      document.documentElement.classList.remove('wake-overlay-mode');
      voiceController.setLiveMode(false);
    };
  }, []);

  // ── Authoritative Collapse to Standby ───────────────────────────
  const initiateCollapse = useCallback(() => {
    clearTimeout(collapseTimer.current);
    clearTimeout(silenceTimer.current);

    setWakeState('COLLAPSING');
    voiceController.setLiveMode(false);
    window.__novaMouth = 0;
    setMouthVal(0);

    collapseToStandby();

    if (window.novaDesktop?.notifyWakeState) {
      window.novaDesktop.notifyWakeState('RETURNING_TO_STANDBY', {});
    }

    setTimeout(() => {
      setVisible(false);
      setTranscript('');
      setWakeState('STANDBY');
      if (window.novaDesktop?.notifyWakeState) {
        window.novaDesktop.notifyWakeState('STANDBY', {});
      }
    }, 600);
  }, []);

  // ── Handle Voice Command (Route to Brain + TTS) ─────────────────
  const handleVoiceCommand = useCallback(async (text) => {
    if (!text || !text.trim()) return;
    clearTimeout(silenceTimer.current);

    const lower = text.toLowerCase().trim();
    setTranscript(text);
    setWakeState('PROCESSING');

    // Intent: Open Main Window
    const openIntents = ['open nova', 'nova kholo', 'show nova', 'nova software kholo', 'open chat', 'show chat', 'nova open karo'];
    if (openIntents.some((i) => lower.includes(i))) {
      window.novaDesktop?.openMainWindow?.();
      transitionTo(WAKE_SESSION_STATE.COMPLETING, {});
      setTimeout(() => initiateCollapse(), 1000);
      return;
    }

    // Intent: Dismiss / Cancel
    const stopIntents = ['stop', 'cancel', 'never mind', 'kuch nahi', 'band karo', 'dismiss'];
    if (stopIntents.some((i) => lower.includes(i))) {
      initiateCollapse();
      return;
    }

    // Route command to Nova Brain
    try {
      window.novaDesktop?.notifyWakeSpeakingStart?.();
      const payload = buildHandoffPayload(text);
      let speakingStarted = false;

      desktopTtsQueue.startSession({
        onSentenceStart: () => {
          if (!speakingStarted) {
            speakingStarted = true;
            setWakeState('SPEAKING');
          }
        },
        onAmplitude: (v) => {
          window.__novaMouth = v;
          setMouthVal(v);
        },
        onEnd: () => {
          window.__novaMouth = 0;
          setMouthVal(0);
          window.novaDesktop?.notifyWakeSpeakingDone?.();
          setWakeState('COMPLETING');
          collapseTimer.current = setTimeout(() => initiateCollapse(), 2200);
        },
      });

      voiceController.notifySpeakingStart();

      await askBrainStream(text, {
        onSentence: (sentence) => {
          if (!speakingStarted) {
            speakingStarted = true;
            setWakeState('SPEAKING');
            voiceController.notifySpeakingStart();
          }
          desktopTtsQueue.enqueue(sentence, 'neutral');
        },
        onEmotion: () => {},
        onDone: (fullText) => {
          voiceController.registerNovaUtterance(fullText || '');
          desktopTtsQueue.setStreamComplete();
        },
        onError: (err) => {
          console.warn('[WakeOverlay] Brain error:', err);
          window.novaDesktop?.notifyWakeSpeakingDone?.();
          setWakeState('ERROR');
          setTimeout(() => initiateCollapse(), 2000);
        },
      }, payload.sessionId);

    } catch (err) {
      console.error('[WakeOverlay] Command processing error:', err);
      window.novaDesktop?.notifyWakeSpeakingDone?.();
      setWakeState('ERROR');
      setTimeout(() => initiateCollapse(), 2000);
    }
  }, [initiateCollapse]);

  // ── Start Live Listening (Microphone) ───────────────────────────
  const startLiveListening = useCallback(() => {
    verifyMicrophoneAccess().then(({ available }) => {
      if (!available) {
        console.warn('[WakeOverlay] Mic not available');
        setWakeState('ERROR');
        setTimeout(() => initiateCollapse(), 2000);
        return;
      }

      // Auto-dismiss if silence persists for 8 seconds
      clearTimeout(silenceTimer.current);
      silenceTimer.current = setTimeout(() => {
        console.log('[WakeOverlay] Silence timeout — returning to standby');
        initiateCollapse();
      }, 8000);

      voiceController.setLiveMode(true, {
        onCommand: (text) => {
          if (!text?.trim()) return;
          console.log('[WakeOverlay] User command recognized:', text);
          clearTimeout(silenceTimer.current);
          handleVoiceCommand(text);
        },
        onInterim: (partial) => {
          if (partial?.trim()) {
            clearTimeout(silenceTimer.current);
            setTranscript(partial);
            setWakeState('CAPTURING');
          }
        },
        onStatusChange: (s) => {
          if (s === 'listening') setWakeState('LISTENING');
          if (s === 'thinking')  setWakeState('PROCESSING');
          if (s === 'speaking')  setWakeState('SPEAKING');
        },
        onInterrupt: () => {
          desktopTtsQueue.stop();
          window.__novaMouth = 0;
          setMouthVal(0);
        },
        onError: (err) => {
          console.warn('[WakeOverlay] Voice listen error:', err);
          setWakeState('ERROR');
          setTimeout(() => initiateCollapse(), 2000);
        },
      });
    });
  }, [handleVoiceCommand, initiateCollapse]);

  // ── IPC Handlers ───────────────────────────────────────────────
  const handleStateUpdate = useCallback(({ state, sessionId, wakePhrase, rawText, command, confidence, timestamp }) => {
    if (!state) return;
    console.log('[WakeOverlay] State update received:', state, { sessionId, wakePhrase, command });

    // Ensure window elements are visible for any active state
    if (state !== 'STANDBY' && state !== 'COLLAPSING' && state !== 'RETURNING_TO_STANDBY') {
      setVisible(true);
    }

    setWakeState(state);

    if (state === 'WAKING' || state === 'WAKE_DETECTED') {
      beginWakeSession({
        sessionId: sessionId || `WAKE_${Date.now()}`,
        wakePhrase: wakePhrase || 'nova',
        confidence: confidence || 1,
        timestamp: timestamp || Date.now(),
        rawText: rawText || wakePhrase,
      });

      const trimmedCmd = command ? command.trim() : '';
      if (trimmedCmd) {
        // Compound phrase like "Hey Nova what's the weather"
        setTranscript(trimmedCmd);
        setTimeout(() => handleVoiceCommand(trimmedCmd), 400);
      } else {
        // Just "Hey Nova" → transition to active listening
        setTranscript('');
        setTimeout(() => {
          setWakeState('LISTENING');
          startLiveListening();
        }, 350);
      }
    } else if (state === 'LISTENING') {
      startLiveListening();
    } else if (state === 'STANDBY' || state === 'COLLAPSING' || state === 'RETURNING_TO_STANDBY') {
      clearTimeout(collapseTimer.current);
      clearTimeout(silenceTimer.current);
      voiceController.setLiveMode(false);
      setTimeout(() => {
        setVisible(false);
        setTranscript('');
        setWakeState('STANDBY');
      }, 600);
    }
  }, [handleVoiceCommand, startLiveListening]);

  const handleTranscriptUpdate = useCallback(({ text, interim }) => {
    if (text || interim) setTranscript(interim || text || '');
  }, []);

  useEffect(() => {
    const cleanups = [];

    if (window.novaDesktop?.onWakeOverlayShow) {
      cleanups.push(window.novaDesktop.onWakeOverlayShow(() => {
        console.log('[WakeOverlay] onWakeOverlayShow event triggered');
        setVisible(true);
        setWakeState('WAKING');
      }));
    }

    if (window.novaDesktop?.onWakeOverlayHide) {
      cleanups.push(window.novaDesktop.onWakeOverlayHide(() => {
        setWakeState('COLLAPSING');
        setTimeout(() => {
          setVisible(false);
          setWakeState('STANDBY');
          setTranscript('');
        }, 600);
      }));
    }

    if (window.novaDesktop?.onOverlayStateUpdate) {
      cleanups.push(window.novaDesktop.onOverlayStateUpdate(handleStateUpdate));
    }

    if (window.novaDesktop?.onOverlayTranscriptUpdate) {
      cleanups.push(window.novaDesktop.onOverlayTranscriptUpdate(handleTranscriptUpdate));
    }

    return () => cleanups.forEach((fn) => { try { fn?.(); } catch (_) {} });
  }, [handleStateUpdate, handleTranscriptUpdate]);

  const theme = STATE_THEMES[wakeState] || STATE_THEMES.WAKING;
  const isListening = wakeState === 'LISTENING' || wakeState === 'CAPTURING';
  const isSpeaking  = wakeState === 'SPEAKING';
  const isThinking  = wakeState === 'PROCESSING' || wakeState === 'HANDOFF' || wakeState === 'EXECUTING';

  return (
    <>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;900&family=Space+Grotesk:wght@400;500;600;700&display=swap');

        * { box-sizing: border-box; margin: 0; padding: 0; }

        body, html {
          background: transparent !important;
          overflow: hidden;
          width: 100vw;
          height: 100vh;
        }

        @keyframes siriBarBounce {
          0% { transform: scaleY(0.3); }
          100% { transform: scaleY(1.0); }
        }

        @keyframes siriOrbPulse {
          0%, 100% { transform: scale(1); }
          50% { transform: scale(1.06); }
        }

        @keyframes siriAuraBreathe {
          0%, 100% { opacity: 0.6; transform: scale(0.95); }
          50% { opacity: 0.95; transform: scale(1.05); }
        }
      `}</style>

      <div
        id="nova-wake-overlay"
        style={{
          position: 'fixed',
          inset: 0,
          width: '100vw',
          height: '100vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'flex-end',
          paddingBottom: 24,
          background: 'transparent',
          pointerEvents: 'none',
          opacity: visible ? 1 : 0,
          transform: visible ? 'translateY(0) scale(1)' : 'translateY(24px) scale(0.92)',
          transition: 'opacity 0.4s cubic-bezier(0.16, 1, 0.3, 1), transform 0.4s cubic-bezier(0.16, 1, 0.3, 1)',
        }}
      >
        {/* Glowing Siri / Assistant Sound Orb */}
        <div
          style={{
            position: 'relative',
            width: 200,
            height: 200,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            marginBottom: -20,
            animation: (isListening || isSpeaking) ? 'siriOrbPulse 2.2s ease-in-out infinite' : 'none',
          }}
        >
          <SiriOrbCanvas wakeState={wakeState} mouthVal={mouthVal} />
        </div>

        {/* Dynamic Glassmorphism Assistant Pill */}
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            maxWidth: 420,
            width: '90%',
            gap: 8,
            pointerEvents: 'none',
          }}
        >
          {/* Main Status Pill */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              padding: '10px 22px',
              borderRadius: 999,
              background: 'rgba(6, 14, 32, 0.86)',
              backdropFilter: 'blur(30px) saturate(180%)',
              border: `1.5px solid ${theme.primary}55`,
              boxShadow: `0 8px 32px rgba(0, 0, 0, 0.65), 0 0 24px ${theme.glow}`,
              transition: 'border-color 0.4s ease, box-shadow 0.4s ease',
            }}
          >
            {/* Equalizer Wave / Status Dot */}
            {(isListening || isSpeaking) ? (
              <SiriWaveBars active={true} isSpeaking={isSpeaking} color={theme.primary} />
            ) : (
              <div
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: theme.primary,
                  boxShadow: `0 0 10px 3px ${theme.primary}`,
                }}
              />
            )}

            {/* Assistant Label */}
            <span
              style={{
                fontFamily: "'Orbitron', sans-serif",
                fontSize: '0.72rem',
                fontWeight: 700,
                letterSpacing: '0.18em',
                color: theme.primary,
                textTransform: 'uppercase',
                textShadow: `0 0 10px ${theme.primary}88`,
              }}
            >
              {theme.label}
            </span>
          </div>

          {/* Real-Time Live Transcript Preview */}
          {transcript && (
            <div
              style={{
                padding: '10px 20px',
                borderRadius: 18,
                background: 'rgba(8, 16, 36, 0.82)',
                backdropFilter: 'blur(24px)',
                border: '1px solid rgba(0, 229, 255, 0.2)',
                boxShadow: '0 6px 20px rgba(0, 0, 0, 0.5)',
                maxWidth: '100%',
                animation: 'fadeIn 0.25s ease',
              }}
            >
              <p
                style={{
                  fontFamily: "'Space Grotesk', sans-serif",
                  fontSize: '0.88rem',
                  fontWeight: 600,
                  color: '#ffffff',
                  margin: 0,
                  textAlign: 'center',
                  lineHeight: 1.4,
                  textShadow: '0 2px 8px rgba(0, 0, 0, 0.8)',
                }}
              >
                "{transcript}"
              </p>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
