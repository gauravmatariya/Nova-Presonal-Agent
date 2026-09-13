/**
 * WakeOverlay.jsx — Nova Master UX + Voice + Listening + Live Mode Experience
 * ══════════════════════════════════════════════════════════════════════════════
 *
 * Requirements Guarantee:
 *   1. WAKE PHRASE IS NOT A TASK: "Hey Nova", "Nova", "Okay Nova" are control signals
 *      only. They NEVER produce chat messages, tasks, LLM requests, or TTS responses.
 *   2. ZERO VOICE ON WAKE: On wake detection, Nova visually wakes, enters LISTENING
 *      state immediately, and produces ZERO spoken voice response.
 *   3. REAL-TIME PROCEDURAL CORE: Siri / Assistant organic fluid energy orb animated
 *      in real-time canvas with multi-spectral aura (Cyan, Emerald, Violet, Gold).
 *   4. COMPACT GLASS CAPSULE: Translucent glassmorphism capsule docked at bottom-center
 *      with real-time microphone audio visualizer, dynamic status text, and live transcript.
 *   5. SAME-BREATH COMMANDS: "Hey Nova YouTube kholo" strips wake phrase and routes
 *      only "YouTube kholo" to Nova Master for execution.
 *   6. CONTINUOUS LIVE MODE: Multi-turn continuous conversation mode toggled via UI button
 *      or voice command ("Live mode on" / "Live mode band karo").
 *   7. CANONICAL FEMALE VOICE: Nova speaks strictly using canonical female voice.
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
  CAPTURING:  { primary: '#00e5ff', secondary: '#10ffaa', label: 'HEARING...', glow: 'rgba(0, 229, 255, 0.5)' },
  LIVE:       { primary: '#10ffaa', secondary: '#00e5ff', label: 'LIVE LISTENING...', glow: 'rgba(16, 255, 170, 0.6)' },
  PROCESSING: { primary: '#8b5cf6', secondary: '#ec4899', label: 'THINKING...', glow: 'rgba(139, 92, 246, 0.45)' },
  HANDOFF:    { primary: '#8b5cf6', secondary: '#00e5ff', label: 'ROUTING...', glow: 'rgba(139, 92, 246, 0.4)' },
  EXECUTING:  { primary: '#8b5cf6', secondary: '#00e5ff', label: 'EXECUTING...', glow: 'rgba(139, 92, 246, 0.4)' },
  SPEAKING:   { primary: '#00e5ff', secondary: '#10ffaa', label: 'NOVA SPEAKING', glow: 'rgba(0, 229, 255, 0.45)' },
  COMPLETING: { primary: '#10ffaa', secondary: '#00e5ff', label: 'DONE', glow: 'rgba(16, 255, 170, 0.3)' },
  COLLAPSING: { primary: '#00e5ff', secondary: '#8b5cf6', label: '', glow: 'rgba(0, 229, 255, 0.1)' },
  ERROR:      { primary: '#ff3366', secondary: '#f59e0b', label: 'TRY AGAIN', glow: 'rgba(255, 51, 102, 0.4)' },
};

// ── Wake Word Helpers (Control Signal Protection) ───────────────────
export function isPureWakePhrase(text) {
  if (!text || typeof text !== 'string') return false;
  const clean = text.trim().toLowerCase().replace(/^[.,;:!?\-_'"]+/, '').replace(/[.,;:!?\-_'"]+$/, '').trim();
  const purePatterns = [
    /^(?:hey|hay|hi|hello|oh|wake\s*up|yo|ok|okay|okie)?\s*(?:nova|noah|noba|nowa|novah|lova|नोवा|नौवा|नोभा)[.!?]*$/i,
    /^(?:nova|noah|noba|nowa|novah|lova|नोवा)$/i,
    /^(?:hey\s*nova|ok\s*nova|okay\s*nova|hi\s*nova|hello\s*nova|हे\s*नोवा)$/i,
  ];
  return purePatterns.some((p) => p.test(clean));
}

export function stripWakePhrase(text) {
  if (!text || typeof text !== 'string') return '';
  const wakePrefix = /^(?:hey|hay|hi|hello|oh|wake\s*up|yo|ok|okay|okie|हे|ओह|अरे)?\s*(?:nova|noah|noba|nowa|novah|lova|नोवा|नौवा|नोभा)[,.\s]*/i;
  const stripped = text.replace(wakePrefix, '').replace(/^[.,;:!?\-_'"]+/, '').replace(/[.,;:!?\-_'"]+$/, '').trim();
  return stripped;
}

// ── Siri / Assistant Organic Fluid Orb Canvas ───────────────────────
function SiriOrbCanvas({ wakeState, mouthVal }) {
  const canvasRef = useRef(null);
  const mouthRef  = useRef(mouthVal);
  const stateRef  = useRef(wakeState);

  useEffect(() => {
    mouthRef.current = mouthVal;
  }, [mouthVal]);

  useEffect(() => {
    stateRef.current = wakeState;
  }, [wakeState]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    console.log('[ANIMATION_INIT_STARTED] Initializing SiriOrbCanvas 2D context');

    const ctx = canvas.getContext('2d', { alpha: true });
    const width = canvas.width = 240;
    const height = canvas.height = 240;
    const cx = width / 2;
    const cy = height / 2;

    let animId;
    let step = 0;
    let currentVol = 0;
    let hasLoggedStart = false;

    console.log('[ANIMATION_INIT_COMPLETE] Context ready, starting render loop');

    const render = () => {
      if (!hasLoggedStart) {
        console.log('[ANIMATION_STARTED] Render frame loop actively running');
        hasLoggedStart = true;
      }

      step += 0.04;
      ctx.clearRect(0, 0, width, height);

      // Target volume smoothing from real microphone or TTS audio
      const targetVol = typeof mouthRef.current === 'number' ? mouthRef.current : 0;
      currentVol += (targetVol - currentVol) * 0.22;

      const curr = stateRef.current;
      const isSpeaking  = curr === 'SPEAKING';
      const isThinking  = curr === 'PROCESSING' || curr === 'HANDOFF' || curr === 'EXECUTING' || curr === 'THINKING';
      const isError     = curr === 'ERROR';
      const isListening = !isSpeaking && !isThinking && !isError;

      // Color profiles for smooth 200-350ms transition
      const COLOR_PALETTES = {
        LISTENING: {
          coreMid:  [0, 229, 255],
          coreDeep: [0, 75, 200],
          ringA:    [0, 229, 255],
          ringB:    [16, 255, 170],
          ringC:    [0, 180, 255],
          aura:     [0, 229, 255],
        },
        THINKING: {
          coreMid:  [192, 132, 252],
          coreDeep: [124, 58, 237],
          ringA:    [168, 85, 247],
          ringB:    [139, 92, 246],
          ringC:    [217, 70, 239],
          aura:     [139, 92, 246],
        },
        SPEAKING: {
          coreMid:  [244, 63, 94],
          coreDeep: [217, 70, 239],
          ringA:    [236, 72, 153],
          ringB:    [244, 63, 94],
          ringC:    [168, 85, 247],
          aura:     [236, 72, 153],
        }
      };

      const targetPalette = isThinking ? COLOR_PALETTES.THINKING : (isSpeaking ? COLOR_PALETTES.SPEAKING : COLOR_PALETTES.LISTENING);
      const rgbStr = (arr, a = 1) => `rgba(${Math.round(arr[0])}, ${Math.round(arr[1])}, ${Math.round(arr[2])}, ${a})`;

      // Dynamic volume and pulse
      const dynamicVol = isSpeaking ? currentVol : (isListening ? Math.max(0.12, currentVol * 1.5) : 0.15);
      const baseRadius = 46 + dynamicVol * 22;

      // 1. Ambient Outer Glow Aura
      const outerGrad = ctx.createRadialGradient(cx, cy, baseRadius * 0.35, cx, cy, baseRadius * 1.9);
      outerGrad.addColorStop(0, rgbStr(targetPalette.aura, 0.45));
      outerGrad.addColorStop(0.55, rgbStr(targetPalette.aura, 0.18));
      outerGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = outerGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, baseRadius * 1.9, 0, Math.PI * 2);
      ctx.fill();

      // ── Concentric Orbital Rings ──
      // Ring C: Outer partial arc (~12.5s rotation)
      const ringCAngle = step * 0.50;
      const ringCRadius = baseRadius * 1.62;
      ctx.save();
      ctx.lineWidth = 1.6;
      ctx.strokeStyle = rgbStr(targetPalette.ringC, 0.5);
      ctx.shadowColor = rgbStr(targetPalette.ringC, 0.6);
      ctx.shadowBlur = 8;
      ctx.beginPath();
      ctx.arc(cx, cy, ringCRadius, ringCAngle, ringCAngle + 1.2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(cx, cy, ringCRadius, ringCAngle + Math.PI, ringCAngle + Math.PI + 1.2);
      ctx.stroke();
      ctx.restore();

      // Ring B: Middle dashed ring (~6.0s reverse rotation)
      const ringBAngle = -step * 1.05;
      const ringBRadius = baseRadius * 1.30;
      ctx.save();
      ctx.lineWidth = 1.8;
      ctx.strokeStyle = rgbStr(targetPalette.ringB, 0.7);
      ctx.shadowColor = rgbStr(targetPalette.ringB, 0.75);
      ctx.shadowBlur = 9;
      ctx.translate(cx, cy);
      ctx.rotate(ringBAngle);
      ctx.setLineDash([7, 8]);
      ctx.beginPath();
      ctx.arc(0, 0, ringBRadius, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.restore();

      // Ring A: Inner continuous ring with 2 orbital nodes (~8.7s rotation)
      const ringAAngle = step * 0.72;
      const ringARadius = baseRadius * 1.02;
      ctx.save();
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = rgbStr(targetPalette.ringA, 0.6);
      ctx.shadowColor = rgbStr(targetPalette.ringA, 0.65);
      ctx.shadowBlur = 7;
      ctx.beginPath();
      ctx.arc(cx, cy, ringARadius, 0, Math.PI * 2);
      ctx.stroke();
      for (let k = 0; k < 2; k++) {
        const thetaK = ringAAngle + (k * Math.PI);
        const nx = cx + Math.cos(thetaK) * ringARadius;
        const ny = cy + Math.sin(thetaK) * ringARadius;
        ctx.fillStyle = '#ffffff';
        ctx.shadowColor = rgbStr(targetPalette.ringA, 0.9);
        ctx.shadowBlur = 10;
        ctx.beginPath();
        ctx.arc(nx, ny, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // 2. Concentric Inner Energy Corona (Strictly Circular)
      ctx.save();
      const coronaR = baseRadius * 0.75;
      ctx.lineWidth = 2.0;
      ctx.strokeStyle = rgbStr(targetPalette.ringA, 0.85);
      ctx.shadowColor = rgbStr(targetPalette.ringA, 0.9);
      ctx.shadowBlur = 14;
      ctx.beginPath();
      ctx.arc(cx, cy, coronaR, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      // 3. Inner Radiant Core
      ctx.save();
      const coreR = baseRadius * 0.58;
      const coreGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR);
      coreGrad.addColorStop(0, '#ffffff');
      coreGrad.addColorStop(0.35, rgbStr(targetPalette.coreMid, 1));
      coreGrad.addColorStop(0.85, rgbStr(targetPalette.coreDeep, 1));
      coreGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, coreR, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // 4. Bright Energetic Center Dot
      ctx.save();
      const dotR = 4.5 + dynamicVol * 3.0;
      ctx.fillStyle = '#ffffff';
      ctx.shadowColor = '#ffffff';
      ctx.shadowBlur = 14;
      ctx.beginPath();
      ctx.arc(cx, cy, dotR, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      animId = requestAnimationFrame(render);
    };

    animId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(animId);
  }, []);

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

// ── Siri Soundwave Equalizer Bars (Audio Reactive) ─────────────────
function SiriWaveBars({ active, isSpeaking, mouthVal = 0, color }) {
  const bars = [0.35, 0.75, 0.5, 0.95, 0.6, 0.85, 0.4];
  const dynamicFactor = Math.max(0.2, Math.min(1.0, mouthVal * 2.5));

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 3.5, height: 18 }}>
      {bars.map((h, i) => {
        const heightPct = active ? Math.max(25, Math.min(100, h * dynamicFactor * 100)) : 25;
        return (
          <div
            key={i}
            style={{
              width: 3,
              borderRadius: 99,
              background: color,
              boxShadow: `0 0 8px ${color}`,
              height: `${heightPct}%`,
              animationName: (!mouthVal && active) ? 'siriBarBounce' : 'none',
              animationDuration: `${0.35 + (i % 3) * 0.12}s`,
              animationTimingFunction: 'ease-in-out',
              animationIterationCount: 'infinite',
              animationDirection: 'alternate',
              animationDelay: `${i * 0.08}s`,
              transition: 'height 0.08s ease',
            }}
          />
        );
      })}
    </div>
  );
}

// ── Main WakeOverlay Component ─────────────────────────────────────
export default function WakeOverlay() {
  const [wakeState, setWakeState]   = useState('STANDBY');
  const [transcript, setTranscript] = useState('');
  const [visible, setVisible]       = useState(false);
  const [mouthVal, setMouthVal]     = useState(0);
  const [isLiveMode, setIsLiveMode] = useState(false);

  const collapseTimer = useRef(null);
  const silenceTimer  = useRef(null);
  const isLiveModeRef = useRef(false);
  const wakeStateRef  = useRef('STANDBY');

  // Synchronize state references for callbacks
  useEffect(() => {
    isLiveModeRef.current = isLiveMode;
  }, [isLiveMode]);

  useEffect(() => {
    wakeStateRef.current = wakeState;
  }, [wakeState]);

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
    setIsLiveMode(false);
    isLiveModeRef.current = false;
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

    // 1. RULE #2 & #3: Wake phrase is a control signal ONLY, NEVER a task or LLM request
    if (isPureWakePhrase(text)) {
      console.log('[WakeOverlay] Pure wake phrase ignored as task:', text);
      setTranscript('');
      setWakeState(isLiveModeRef.current ? 'LIVE' : 'LISTENING');
      return;
    }

    // 2. Clean compound wake phrases: "Hey Nova YouTube kholo" -> "YouTube kholo"
    const cleanedCommand = stripWakePhrase(text);
    if (!cleanedCommand || cleanedCommand.length < 2 || isPureWakePhrase(cleanedCommand)) {
      console.log('[WakeOverlay] Empty or wake-only command after stripping:', text);
      setTranscript('');
      setWakeState(isLiveModeRef.current ? 'LIVE' : 'LISTENING');
      return;
    }

    const lower = cleanedCommand.toLowerCase().trim();
    setTranscript(cleanedCommand);
    setWakeState('PROCESSING');

    // 3. Live Mode Voice Triggers (Requirements #30, #31, #32)
    const liveModeStartIntents = [
      'live mode', 'start live mode', 'live mode on', 'live mode chalu karo',
      'live mode start karo', 'continuous mode', 'continuous conversation'
    ];
    if (liveModeStartIntents.some((i) => lower.includes(i))) {
      console.log('[WakeOverlay] Live Mode enabled via voice intent');
      setIsLiveMode(true);
      isLiveModeRef.current = true;
      setWakeState('LIVE');
      setTranscript('Live Mode Active');
      setTimeout(() => {
        setTranscript('');
        setWakeState('LISTENING');
        startLiveListening();
      }, 900);
      return;
    }

    const liveModeStopIntents = [
      'live mode band karo', 'live mode off', 'stop live mode', 'exit live mode',
      'bas nova', 'nova stop'
    ];
    if (liveModeStopIntents.some((i) => lower.includes(i))) {
      console.log('[WakeOverlay] Live Mode ended via voice intent');
      setIsLiveMode(false);
      isLiveModeRef.current = false;
      initiateCollapse();
      return;
    }

    // 4. Intent: Open Main Window
    const openIntents = ['open nova', 'nova kholo', 'show nova', 'nova software kholo', 'open chat', 'show chat', 'nova open karo'];
    if (openIntents.some((i) => lower.includes(i))) {
      window.novaDesktop?.openMainWindow?.();
      transitionTo(WAKE_SESSION_STATE.COMPLETING, {});
      setTimeout(() => initiateCollapse(), 1000);
      return;
    }

    // 5. Intent: Dismiss / Cancel
    const stopIntents = ['stop', 'cancel', 'never mind', 'kuch nahi', 'band karo', 'dismiss'];
    if (stopIntents.some((i) => lower.includes(i))) {
      initiateCollapse();
      return;
    }

    // 6. Route command to Nova Master Brain
    try {
      window.novaDesktop?.notifyWakeSpeakingStart?.();
      const payload = buildHandoffPayload(cleanedCommand);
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

          // Continuous Live Mode Turn-Taking
          if (isLiveModeRef.current) {
            setTimeout(() => {
              setTranscript('');
              setWakeState('LIVE');
              startLiveListening();
            }, 500);
          } else {
            // Normal Wake Mode: collapse back to standby
            collapseTimer.current = setTimeout(() => initiateCollapse(), 1800);
          }
        },
      });

      voiceController.notifySpeakingStart();

      await askBrainStream(cleanedCommand, {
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

      // Auto-dismiss if silence persists for 8 seconds (only in non-live mode)
      clearTimeout(silenceTimer.current);
      if (!isLiveModeRef.current) {
        silenceTimer.current = setTimeout(() => {
          console.log('[WakeOverlay] Silence timeout — returning to standby');
          initiateCollapse();
        }, 8000);
      }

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
            if (!isPureWakePhrase(partial)) {
              setTranscript(stripWakePhrase(partial) || partial);
              setWakeState('CAPTURING');
            }
          }
        },
        onAmplitude: (amp) => {
          // Dynamic microphone audio reactivity
          if (wakeStateRef.current !== 'SPEAKING') {
            const scaled = Math.min(1.0, amp * 3.8);
            setMouthVal(scaled);
          }
        },
        onStatusChange: (s) => {
          if (s === 'listening') setWakeState(isLiveModeRef.current ? 'LIVE' : 'LISTENING');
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

  // ── Toggle Live Mode Button Handler ─────────────────────────────
  const handleToggleLiveMode = useCallback((e) => {
    e?.stopPropagation?.();
    setIsLiveMode((prev) => {
      const next = !prev;
      isLiveModeRef.current = next;
      console.log(`[WakeOverlay] Live mode clicked: ${next ? 'ON' : 'OFF'}`);
      if (next) {
        setWakeState('LIVE');
      } else {
        setWakeState('LISTENING');
      }
      return next;
    });
  }, []);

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

      const rawCmd = command ? command.trim() : '';
      const cleanCmd = stripWakePhrase(rawCmd);

      if (cleanCmd && cleanCmd.length >= 2 && !isPureWakePhrase(cleanCmd)) {
        // Compound phrase like "Hey Nova YouTube kholo"
        setTranscript(cleanCmd);
        setTimeout(() => handleVoiceCommand(cleanCmd), 350);
      } else {
        // Pure wake phrase ("Hey Nova", "Nova", "Okay Nova")
        // ZERO VOICE RESPONSE. Immediate visual transition to LISTENING!
        setTranscript('');
        setTimeout(() => {
          setWakeState(isLiveModeRef.current ? 'LIVE' : 'LISTENING');
          startLiveListening();
        }, 250);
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
    const val = interim || text || '';
    if (!isPureWakePhrase(val)) {
      setTranscript(stripWakePhrase(val) || val);
    }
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
        if (isLiveModeRef.current || wakeStateRef.current === 'SPEAKING') return;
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
  const isListening = wakeState === 'LISTENING' || wakeState === 'CAPTURING' || wakeState === 'LIVE';
  const isSpeaking  = wakeState === 'SPEAKING';
  const isThinking  = wakeState === 'PROCESSING' || wakeState === 'HANDOFF' || wakeState === 'EXECUTING';
  const isShown     = visible || (wakeState !== 'STANDBY' && wakeState !== 'COLLAPSING' && wakeState !== 'RETURNING_TO_STANDBY');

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

        @keyframes livePulseDot {
          0%, 100% { transform: scale(1); opacity: 1; }
          50% { transform: scale(1.4); opacity: 0.6; }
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
          opacity: isShown ? 1 : 0,
          transform: isShown ? 'translateY(0) scale(1)' : 'translateY(24px) scale(0.92)',
          transition: 'opacity 0.4s cubic-bezier(0.16, 1, 0.3, 1), transform 0.4s cubic-bezier(0.16, 1, 0.3, 1)',
        }}
      >
        {/* Real-time Procedural Siri / Assistant Fluid Energy Orb */}
        <div
          style={{
            position: 'relative',
            width: 200,
            height: 200,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            marginBottom: -22,
            animation: (isListening || isSpeaking) ? 'siriOrbPulse 2.2s ease-in-out infinite' : 'none',
          }}
        >
          <SiriOrbCanvas wakeState={wakeState} mouthVal={mouthVal} />
        </div>

        {/* Compact Dynamic Glass Voice Capsule Container */}
        <div
          onMouseEnter={() => window.novaDesktop?.setIgnoreMouseEvents?.(false)}
          onMouseLeave={() => window.novaDesktop?.setIgnoreMouseEvents?.(true, { forward: true })}
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            maxWidth: 440,
            width: '92%',
            gap: 8,
            pointerEvents: 'auto',
          }}
        >
          {/* Main Glass Voice Capsule */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              padding: '10px 18px',
              borderRadius: 999,
              background: 'rgba(6, 14, 32, 0.88)',
              backdropFilter: 'blur(30px) saturate(180%)',
              border: `1.5px solid ${theme.primary}55`,
              boxShadow: `0 8px 32px rgba(0, 0, 0, 0.65), 0 0 24px ${theme.glow}`,
              transition: 'border-color 0.4s ease, box-shadow 0.4s ease',
              cursor: 'default',
            }}
          >
            {/* Equalizer Wave / Status Indicator */}
            {(isListening || isSpeaking) ? (
              <SiriWaveBars active={true} isSpeaking={isSpeaking} mouthVal={mouthVal} color={theme.primary} />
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

            {/* Status Label */}
            <span
              style={{
                fontFamily: "'Orbitron', sans-serif",
                fontSize: '0.72rem',
                fontWeight: 700,
                letterSpacing: '0.18em',
                color: theme.primary,
                textTransform: 'uppercase',
                textShadow: `0 0 10px ${theme.primary}88`,
                userSelect: 'none',
              }}
            >
              {theme.label}
            </span>

            {/* Interactive Live Mode Control Button */}
            <button
              id="nova-live-mode-toggle"
              type="button"
              onClick={handleToggleLiveMode}
              title={isLiveMode ? 'Disable continuous conversation mode' : 'Enable continuous conversation mode (speak freely without wake words)'}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                padding: '4px 10px',
                borderRadius: 999,
                background: isLiveMode ? 'rgba(16, 255, 170, 0.22)' : 'rgba(255, 255, 255, 0.08)',
                border: isLiveMode ? '1px solid #10ffaa' : '1px solid rgba(255, 255, 255, 0.15)',
                boxShadow: isLiveMode ? '0 0 12px rgba(16, 255, 170, 0.5)' : 'none',
                color: isLiveMode ? '#10ffaa' : 'rgba(255, 255, 255, 0.75)',
                fontFamily: "'Space Grotesk', sans-serif",
                fontSize: '0.64rem',
                fontWeight: 700,
                letterSpacing: '0.08em',
                cursor: 'pointer',
                transition: 'all 0.2s ease',
              }}
            >
              <span
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: '50%',
                  background: isLiveMode ? '#10ffaa' : '#888888',
                  boxShadow: isLiveMode ? '0 0 6px #10ffaa' : 'none',
                  animation: isLiveMode ? 'livePulseDot 1.4s ease-in-out infinite' : 'none',
                }}
              />
              {isLiveMode ? 'LIVE: ON' : 'LIVE MODE'}
            </button>

            {/* Quick Dismiss Button */}
            <button
              type="button"
              onClick={initiateCollapse}
              title="Close wake overlay"
              style={{
                background: 'transparent',
                border: 'none',
                color: 'rgba(255, 255, 255, 0.45)',
                fontSize: '0.85rem',
                cursor: 'pointer',
                padding: '0 4px',
                lineHeight: 1,
                display: 'flex',
                alignItems: 'center',
                transition: 'color 0.2s ease',
              }}
              onMouseEnter={(e) => { e.currentTarget.style.color = '#ff3366'; }}
              onMouseLeave={(e) => { e.currentTarget.style.color = 'rgba(255, 255, 255, 0.45)'; }}
            >
              ✕
            </button>
          </div>

          {/* Real-Time Live Transcript Preview */}
          {transcript && (
            <div
              style={{
                padding: '8px 18px',
                borderRadius: 16,
                background: 'rgba(8, 16, 36, 0.86)',
                backdropFilter: 'blur(24px)',
                border: '1px solid rgba(0, 229, 255, 0.25)',
                boxShadow: '0 6px 20px rgba(0, 0, 0, 0.55)',
                maxWidth: '100%',
                animation: 'fadeIn 0.25s ease',
              }}
            >
              <p
                style={{
                  fontFamily: "'Space Grotesk', sans-serif",
                  fontSize: '0.86rem',
                  fontWeight: 600,
                  color: '#ffffff',
                  margin: 0,
                  textAlign: 'center',
                  lineHeight: 1.35,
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
