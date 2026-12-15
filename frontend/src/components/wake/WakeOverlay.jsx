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
import { askBrainStream } from '../../services/brain.js';
import voiceController, { verifyMicrophoneAccess } from '../../services/desktopVoice.js';
import desktopTtsQueue from '../../services/desktopTtsQueue.js';
import {
  WAKE_SESSION_STATE,
  transitionTo,
  beginWakeSession,
  collapseToStandby,
  buildHandoffPayload,
  getState as getWakeState,
} from '../../services/novaWakeSession.js';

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
    /^(?:hey|hay|hi|hello|oh|wake\s*up|wack\s*up|yo|ok|okay|okie|arre|are|mere|mera|meri|kuch|kuchh|sun|suno|bol|bolo)?\s*(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\s+va|know\s+va|lova|nuva|noo\s*va|no\s*wa|नोवा|नौवा|नोभा|नोआ|नवा)[.!?]*$/i,
    /^(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\s+va|know\s+va|lova|nuva|noo\s*va|no\s*wa|नोवा)$/i,
    /^(?:hey\s*nova|ok\s*nova|okay\s*nova|hi\s*nova|hello\s*nova|हे\s*नोवा|मेरे\s*नोवा|कुछ\s*नोवा)$/i,
  ];
  return purePatterns.some((p) => p.test(clean));
}

export function stripWakePhrase(text) {
  if (!text || typeof text !== 'string') return '';
  const wakePrefix = /^(?:hey|hay|hi|hello|oh|wake\s*up|wack\s*up|yo|ok|okay|okie|arre|are|mere|mera|meri|kuch|kuchh|sun|suno|bol|bolo|हे|ओह|अरे|मेरे|मेरा|मेरी|कुछ|सुनो|सुन)?\s*(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\s+va|know\s+va|lova|nuva|noo\s*va|no\s*wa|नोवा|नौवा|नोभा|नोआ|नवा)[,.\s]*/i;
  const stripped = text.replace(wakePrefix, '').replace(/^[.,;:!?\-_'"]+/, '').replace(/[.,;:!?\-_'"]+$/, '').trim();
  return stripped;
}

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
    if (val && val.trim()) {
      setTranscript(val.trim());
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
  const isShown     = visible || (wakeState !== 'STANDBY' && wakeState !== 'COLLAPSING' && wakeState !== 'RETURNING_TO_STANDBY');

  const orbRef = useRef(null);
  const captionRef = useRef(null);
  const barsRef = useRef(null);
  const visual = useRef({});
  visual.current = {state: wakeState, volume: mouthVal, visible: isShown};
  useEffect(() => {
    if (!isShown) return;
    const orb = window.NovaOrb(orbRef.current, () => visual.current, barsRef.current.children ? Array.from(barsRef.current.children) : []);
    return () => orb.destroy();
  }, [isShown]);
  useEffect(() => {
    const box = captionRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [transcript]);

  return (
    <div id="nova-wake-overlay" className={'nova-stage' + (isShown ? '' : ' hidden')} aria-hidden={!isShown}>
      <div className="nova-core" aria-hidden="true"><canvas ref={orbRef} /></div>
      <div className="nova-panel" onMouseEnter={() => window.novaDesktop?.setIgnoreMouseEvents?.(false)}
        onMouseLeave={() => window.novaDesktop?.setIgnoreMouseEvents?.(true, { forward: true })}>
        <div className="nova-surface">
          <div className="nova-head">
            <div className="nova-brand"><i className="nova-mark" />NOVA</div>
            <div className="nova-actions">
              <button id="nova-live-mode-toggle" type="button" aria-pressed={isLiveMode}
                className={isLiveMode ? 'active' : ''} onClick={handleToggleLiveMode}>
                {isLiveMode ? 'Live on' : 'Live mode'}
              </button>
              <button data-close type="button" aria-label="Close overlay" onClick={initiateCollapse}>&times;</button>
            </div>
          </div>
          <div ref={captionRef} className="nova-caption"><p className={transcript ? '' : 'placeholder'}>{transcript || 'Listening for command...'}</p></div>
          <div className="nova-state"><div ref={barsRef} className="nova-eq" aria-hidden="true">{Array.from({length:6}, (_,i) => <i className="eq-bar" key={i}/>)}</div>{theme.label}</div>
        </div>
      </div>
    </div>
  );
}
