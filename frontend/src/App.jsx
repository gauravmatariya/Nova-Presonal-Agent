/**
 * App.jsx — Nova Virtual Companion v3.0
 * ═══════════════════════════════════════════════════════════════════
 *
 * ARCHITECTURE (Z-index layers):
 *   z-0   → Layer 1: NovaVRM 3D Canvas — position:fixed, z-index:0
 *           The canvas is a module-level singleton that persists across
 *           React re-renders (StrictMode-safe).
 *   z-10  → Layer 2: Ambient gradient overlays (no pointer events)
 *   z-50  → Layer 3: Sci-Fi HUD UI (pointer-events-none on container,
 *                    pointer-events-auto on interactive buttons)
 *   z-55  → Cinematic subtitles
 *   z-60  → Chat drawer and toggle button
 *
 * FEATURES:
 *   • Full VRM avatar with SpringBones + lip-sync + emotion
 *   • Voice conversation via backend /api/nova/chat
 *   • Web Speech API microphone input
 *   • ElevenLabs TTS via backend /api/tts
 *   • Real-time AudioContext lip-sync driven in NovaVRM engine
 *   • Sci-Fi HUD: status, chat, microphone
 *   • Cinematic subtitles while speaking
 */

import React, {
  useState, useEffect, useRef, useCallback,
} from 'react';
import NovaCompanion from './components/NovaCompanion.jsx';
import { askBrainStream, abortBrainRequest } from './services/brain.js';
import { getNovaTTS } from './services/voice.js';
import { createWakeWordEngine, WAKE_PHASE } from './services/wakeWord.js';

// ── Constants ──────────────────────────────────────────────────────
const BACKEND = 'http://127.0.0.1:8000';

const STATUS_COLORS = {
  idle:      '#00e5ff',
  listening: '#10ffaa',
  live:      '#10ffaa',
  thinking:  '#8b5cf6',
  speaking:  '#00e5ff',
  waking:    '#fbbf24',
  error:     '#ff3366',
};

const STATUS_LABELS = {
  idle:      'STANDBY',
  listening: 'LISTENING',
  live:      'LIVE',
  thinking:  'PROCESSING',
  speaking:  'SPEAKING',
  waking:    'WAKING',
  error:     'ERROR',
};

// ── Helpers ────────────────────────────────────────────────────────
const ts = () => new Date().toLocaleTimeString('en-US', { hour12: false });
const lerp = (a, b, t) => a + (b - a) * t;

// ── Sub-Components ─────────────────────────────────────────────────

/** HUD corner accent */
function HudCorners() {
  const c = { position: 'absolute', width: 14, height: 14, pointerEvents: 'none' };
  const b = '1.5px solid rgba(0,229,255,0.4)';
  return (
    <>
      <div style={{ ...c, top: 0, left: 0,   borderTop: b, borderLeft: b }} />
      <div style={{ ...c, top: 0, right: 0,  borderTop: b, borderRight: b }} />
      <div style={{ ...c, bottom: 0, left: 0,  borderBottom: b, borderLeft: b }} />
      <div style={{ ...c, bottom: 0, right: 0, borderBottom: b, borderRight: b }} />
    </>
  );
}

/** Animated waveform bars — shown while speaking */
function VoiceWave({ active, color = '#00e5ff' }) {
  const bars = [0.5, 0.9, 0.65, 1.0, 0.7, 0.85, 0.55, 0.95, 0.6, 0.8];
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 3,
      height: 28, opacity: active ? 1 : 0,
      transition: 'opacity 0.3s ease',
    }}>
      {bars.map((h, i) => (
        <div key={i} style={{
          width: 3, borderRadius: 2,
          background: color,
          boxShadow: `0 0 6px ${color}`,
          height: active ? `${h * 100}%` : '20%',
          animation: active ? `novaBar ${0.4 + i * 0.07}s ease-in-out infinite alternate` : 'none',
          animationDelay: `${i * 0.05}s`,
          transition: 'height 0.2s ease',
        }} />
      ))}
    </div>
  );
}

/** Cinematic subtitle overlay — bottom center */
function Subtitles({ text, visible }) {
  return (
    <div style={{
      position: 'absolute',
      bottom: '9%', left: '50%',
      transform: 'translateX(-50%)',
      width: '75%', maxWidth: 700,
      textAlign: 'center',
      pointerEvents: 'none',
      zIndex: 55,
      opacity: visible ? 1 : 0,
      transition: 'opacity 0.45s ease-in-out',
    }}>
      <p style={{
        fontFamily: "'Space Grotesk', sans-serif",
        fontSize: 'clamp(1.1rem, 2.6vw, 1.6rem)',
        fontWeight: 600,
        color: '#ffffff',
        letterSpacing: '0.02em',
        lineHeight: 1.45,
        textShadow: `
          0 0 4px rgba(0,0,0,1),
          0 0 10px rgba(0,0,0,0.9),
          0 4px 14px rgba(0,0,0,0.7)
        `,
        background: 'radial-gradient(ellipse at center, rgba(0,0,0,0.45) 0%, rgba(0,0,0,0) 70%)',
        padding: '18px 36px',
        borderRadius: 100,
        margin: 0,
      }}>
        {text}
      </p>
    </div>
  );
}

/** Ambient background gradients — no pointer events, sits above VRM canvas */
function AmbientBg({ status }) {
  const isSpeaking  = status === 'speaking';
  const isListening = status === 'listening';
  const isThinking  = status === 'thinking';

  const glow = isListening ? 'rgba(16,255,170,0.06)'
             : isThinking  ? 'rgba(139,92,246,0.06)'
             : isSpeaking  ? 'rgba(0,229,255,0.06)'
             :                'rgba(26,108,255,0.04)';

  return (
    <div style={{
      position: 'fixed', inset: 0,
      pointerEvents: 'none', overflow: 'hidden', zIndex: 10,
    }}>
      {/* Center radial */}
      <div style={{
        position: 'absolute', inset: 0,
        background: `radial-gradient(ellipse 60% 80% at 50% 50%, ${glow}, transparent 70%)`,
        transition: 'background 1.5s ease',
      }} />
      {/* Bottom purple vignette */}
      <div style={{
        position: 'absolute', inset: 0,
        background: 'radial-gradient(circle at 50% 105%, rgba(139,92,246,0.08), transparent 60%)',
      }} />
      {/* Subtle scanline */}
      <div style={{
        position: 'absolute', inset: 0,
        backgroundImage: 'repeating-linear-gradient(0deg, transparent, transparent 2px, rgba(0,229,255,0.012) 2px, rgba(0,229,255,0.012) 4px)',
      }} />
    </div>
  );
}

/** Status indicator pill — top left */
function StatusPill({ status, backendOnline }) {
  const color = STATUS_COLORS[status] ?? '#00e5ff';
  const label = STATUS_LABELS[status]  ?? 'STANDBY';
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 10,
      padding: '8px 16px',
      background: 'rgba(4,12,30,0.75)',
      backdropFilter: 'blur(24px)',
      border: `1px solid ${color}33`,
      borderRadius: 999,
      boxShadow: `0 0 20px ${color}22`,
    }}>
      {/* Pulsing dot */}
      <div style={{
        width: 7, height: 7, borderRadius: '50%',
        background: color,
        boxShadow: `0 0 8px 2px ${color}`,
        animation: status !== 'idle' ? 'novaDotPulse 1.2s ease-in-out infinite' : 'none',
      }} />
      <span style={{
        fontFamily: 'Orbitron, sans-serif',
        fontSize: '0.65rem',
        letterSpacing: '0.18em',
        color,
        fontWeight: 700,
      }}>
        NOVA · {label}
      </span>
      <div style={{
        width: 1, height: 14,
        background: 'rgba(0,229,255,0.15)',
      }} />
      <span style={{
        fontFamily: 'Orbitron, sans-serif',
        fontSize: '0.6rem',
        letterSpacing: '0.12em',
        color: backendOnline ? '#10ffaa' : '#ff3366',
      }}>
        {backendOnline ? 'ONLINE' : 'OFFLINE'}
      </span>
    </div>
  );
}

/** Clock display — top right */
function ClockDisplay() {
  const [time, setTime] = useState(ts());
  useEffect(() => {
    const iv = setInterval(() => setTime(ts()), 1000);
    return () => clearInterval(iv);
  }, []);
  return (
    <div style={{
      fontFamily: 'Orbitron, sans-serif',
      fontSize: '1.1rem',
      letterSpacing: '0.12em',
      color: '#00e5ff',
      textShadow: '0 0 12px rgba(0,229,255,0.5)',
      padding: '8px 16px',
      background: 'rgba(4,12,30,0.65)',
      backdropFilter: 'blur(20px)',
      border: '1px solid rgba(0,229,255,0.12)',
      borderRadius: 12,
    }}>
      {time}
    </div>
  );
}

/** Chat message bubble */
function ChatBubble({ role, text, emotion }) {
  const isNova = role === 'nova';
  const emoColors = {
    smile: '#10ffaa', blush: '#f472b6', sad: '#8b5cf6',
    angry: '#ff3366', surprised: '#fbbf24', neutral: '#00e5ff',
  };
  const emoColor = emoColors[emotion] ?? '#00e5ff';
  return (
    <div style={{
      display: 'flex',
      justifyContent: isNova ? 'flex-start' : 'flex-end',
      marginBottom: 10,
      animation: 'novaBubbleIn 0.4s cubic-bezier(.22,1,.36,1) forwards',
    }}>
      <div style={{
        maxWidth: '88%',
        padding: '10px 14px',
        borderRadius: isNova ? '4px 14px 14px 14px' : '14px 4px 14px 14px',
        background: isNova
          ? `rgba(4,12,30,0.85)`
          : 'rgba(0,229,255,0.08)',
        border: `1px solid ${isNova ? emoColor + '30' : 'rgba(0,229,255,0.2)'}`,
        backdropFilter: 'blur(20px)',
        boxShadow: isNova ? `0 0 12px ${emoColor}18` : 'none',
      }}>
        {isNova && (
          <div style={{
            fontFamily: 'Orbitron, sans-serif',
            fontSize: '0.55rem',
            letterSpacing: '0.18em',
            color: emoColor,
            marginBottom: 5,
            textTransform: 'uppercase',
          }}>
            Nova {emotion && emotion !== 'neutral' ? `· ${emotion}` : ''}
          </div>
        )}
        <p style={{
          fontFamily: "'Space Grotesk', sans-serif",
          fontSize: '0.88rem',
          color: isNova ? '#e8f4ff' : 'rgba(232,244,255,0.75)',
          lineHeight: 1.5,
          margin: 0,
          whiteSpace: 'pre-wrap',
        }}>
          {text}
        </p>
      </div>
    </div>
  );
}

// ── Main App ────────────────────────────────────────────────────────
export default function App() {
  const novaRef      = useRef(null);  // NovaVRM imperative API
  const chatEndRef   = useRef(null);  // auto-scroll
  const ttsRef       = useRef(null);  // NovaTTS instance
  const engineRef    = useRef(null);  // wakeWord engine singleton

  const [status,        setStatus]        = useState('idle');
  const [messages,      setMessages]      = useState([]);
  const [subtitle,      setSubtitle]      = useState('');
  const [showSubtitle,  setShowSubtitle]  = useState(false);
  const [isChatOpen,    setIsChatOpen]    = useState(false);
  const [inputText,     setInputText]     = useState('');
  const [backendOnline, setBackendOnline] = useState(false);
  const [isMicAvail,    setIsMicAvail]    = useState(false);
  const [vrmLoaded,     setVrmLoaded]     = useState(false);
  const [loadPct,       setLoadPct]       = useState(0);
  const [isLiveMode,    setIsLiveMode]    = useState(false);
  // Partial streaming text shown before full response is ready
  const [streamingText, setStreamingText] = useState('');

  // ── Backend ping ──────────────────────────────────────────────────
  useEffect(() => {
    const check = async () => {
      try {
        const r = await fetch(`${BACKEND}/api/nova/health`, { signal: AbortSignal.timeout(4000) });
        setBackendOnline(r.ok);
      } catch {
        setBackendOnline(false);
      }
    };
    check();
    const iv = setInterval(check, 15000);
    return () => clearInterval(iv);
  }, []);

  // ── Init TTS ──────────────────────────────────────────────────────
  useEffect(() => {
    ttsRef.current = getNovaTTS();
  }, []);

  // ── Mic availability ─────────────────────────────────────────────
  useEffect(() => {
    if ('SpeechRecognition' in window || 'webkitSpeechRecognition' in window) {
      setIsMicAvail(true);
    }
  }, []);

  // ── Auto-scroll chat ─────────────────────────────────────────────
  useEffect(() => {
    if (isChatOpen) {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isChatOpen]);

  // ── VRM callbacks ─────────────────────────────────────────────────
  const handleVrmLoaded = useCallback((vrm) => {
    console.log('[App] VRM ready:', vrm);
    setVrmLoaded(true);
    setTimeout(() => {
      novaRef.current?.setEmotion('smile');
      setTimeout(() => novaRef.current?.setEmotion('neutral'), 2000);
    }, 500);
  }, []);

  // ── Show subtitle helper ───────────────────────────────────────────
  const showSub = useCallback((text) => {
    setSubtitle(text);
    setShowSubtitle(true);
  }, []);

  const hideSub = useCallback(() => {
    setShowSubtitle(false);
    setTimeout(() => setSubtitle(''), 500);
  }, []);

  // ── Speak a Nova response — notifies voice engine before/after ─────
  const speakResponse = useCallback(async (text, emotion = 'neutral') => {
    setStatus('speaking');
    novaRef.current?.setEmotion(emotion);
    // showSub(text); // Removed to prevent Nova's text showing on main screen overlay

    // Tell the voice engine Nova is about to speak (pauses listening loop)
    engineRef.current?.notifySpeakingStart();

    try {
      const res = await fetch(`${BACKEND}/api/tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, emotion }),
        signal: AbortSignal.timeout(15000),
      });

      if (res.ok) {
        const data = await res.json();
        if (data.audio_b64 && novaRef.current?.isReady()) {
          await novaRef.current.playBase64Audio(data.audio_b64, emotion);
        } else {
          await ttsRef.current?.speak(text, {
            onAmplitude: (v) => { window.__novaMouth = v; },
            onEnd: () => { window.__novaMouth = 0; },
          });
        }
      } else {
        await ttsRef.current?.speak(text, {
          onAmplitude: (v) => { window.__novaMouth = v; },
          onEnd: () => { window.__novaMouth = 0; },
        });
      }
    } catch {
      await ttsRef.current?.speak(text, {
        onAmplitude: (v) => { window.__novaMouth = v; },
        onEnd: () => { window.__novaMouth = 0; },
      });
    }

    hideSub();
    novaRef.current?.setEmotion('neutral');
    window.__novaMouth = 0;
    setStatus('idle');

    // Tell the voice engine Nova finished speaking (resumes live listening loop)
    engineRef.current?.notifySpeakingDone();
  }, [showSub, hideSub]);

  // ── Send a message to Nova brain (shared by chat, voice, live mode) ─
  const sendMessage = useCallback(async (userText) => {
    if (!userText?.trim()) return;
    const trimmed = userText.trim();

    const userMsg = { role: 'user', text: trimmed, id: Date.now() };
    setMessages(prev => [...prev, userMsg]);
    setInputText('');
    setStatus('thinking');
    setStreamingText('');
    novaRef.current?.setEmotion('neutral');

    // ONLY open chat panel if user explicitly asks for it
    const lower = trimmed.toLowerCase();
    const chatIntents = ['open chat', 'show chat', 'open chatbot', 'let me talk to you'];
    if (chatIntents.some(intent => lower.includes(intent))) {
      setIsChatOpen(true);
    }

    let accumulatedText = '';
    let emotion   = 'neutral';

    try {
      const success = await askBrainStream(trimmed, {
        onSentence: (text) => {
          accumulatedText += (accumulatedText ? ' ' : '') + text;
          // Show partial response as it streams in
          setStreamingText(accumulatedText);
        },
        onEmotion: (e) => { emotion = e; },
        onDone: async (receivedFullText) => {
          const finalText = receivedFullText || accumulatedText;
          // Clear streaming display and add final message
          setStreamingText('');
          const novaMsg = { role: 'nova', text: finalText, emotion, id: Date.now() + 1 };
          setMessages(prev => [...prev, novaMsg]);
          await speakResponse(finalText, emotion);
        },
        onError: async () => {
          const errMsg = 'Sorry, something went wrong. Please try again.';
          setStreamingText('');
          const novaMsg = { role: 'nova', text: errMsg, emotion: 'sad', id: Date.now() + 1 };
          setMessages(prev => [...prev, novaMsg]);
          await speakResponse(errMsg, 'sad');
        },
      });

      if (!success && !accumulatedText) {
        const errMsg = backendOnline
          ? 'Nova is thinking... please try again.'
          : 'Backend is offline. Please start the server.';
        setStreamingText('');
        const novaMsg = { role: 'nova', text: errMsg, emotion: 'sad', id: Date.now() + 1 };
        setMessages(prev => [...prev, novaMsg]);
        await speakResponse(errMsg, 'sad');
      }
    } catch (err) {
      console.error('[App] Brain error:', err);
      const errMsg = backendOnline
        ? 'I had trouble processing that. Can you try again?'
        : 'Backend is offline. Please start the server.';
      setStreamingText('');
      const novaMsg = { role: 'nova', text: errMsg, emotion: 'sad', id: Date.now() + 1 };
      setMessages(prev => [...prev, novaMsg]);
      await speakResponse(errMsg, 'sad');
    }

    // Signal processing done so live mode can resume listening
    engineRef.current?.notifyProcessingDone();
  }, [speakResponse, backendOnline]);

  // ── Init Wake Word Engine (runs once after sendMessage is stable) ──
  useEffect(() => {
    if (!isMicAvail || engineRef.current) return;

    const engine = createWakeWordEngine({
      // Wake word detected — flash waking indicator
      onWake: () => {
        setStatus('waking');
        novaRef.current?.setEmotion('smile');
      },

      // Command received (wake+command or live mode utterance)
      onCommand: (text) => {
        console.log('[Nova Engine] Command:', text);
        sendMessage(text);
      },

      // Phase changes drive status bar
      onPhaseChange: (phase) => {
        switch (phase) {
          case WAKE_PHASE.PASSIVE:
            if (!engineRef.current?.isSpeaking()) setStatus('idle');
            break;
          case WAKE_PHASE.WAKING:
            setStatus('waking');
            break;
          case WAKE_PHASE.LISTENING:
            setStatus('listening');
            break;
          case WAKE_PHASE.LIVE_LISTENING:
            setStatus('listening');
            break;
          case WAKE_PHASE.LIVE_IDLE:
            if (!engineRef.current?.isSpeaking()) setStatus('live');
            break;
          case WAKE_PHASE.EXECUTING:
            setStatus('thinking');
            break;
          case WAKE_PHASE.OFF:
            setStatus('idle');
            setIsLiveMode(false);
            break;
        }
      },

      // Interim transcript — show partial user speech as subtitle
      onInterim: (text) => {
        if (text?.trim()) showSub('🎤 ' + text);
      },

      // Live mode toggle
      onLiveModeChange: (active) => {
        setIsLiveMode(active);
        if (!active) {
          setStatus('idle');
          novaRef.current?.setEmotion('neutral');
          hideSub();
        }
      },

      // Error handling
      onError: (err) => {
        console.warn('[Nova Engine] Error:', err);
        if (err === 'not-allowed') {
          setStatus('error');
        }
      },

      onMicPermission: (granted) => {
        if (!granted) setStatus('error');
      },

      // Interrupt — Nova was mid-speech and user spoke
      onInterrupt: () => {
        novaRef.current?.stopAudio?.();
        ttsRef.current?.stop?.();
        abortBrainRequest();
        hideSub();
        window.__novaMouth = 0;
      },
    });

    engineRef.current = engine;
    engine.start();
    console.log('[Nova Engine] Wake word engine started (passive mode)');

    return () => {
      engine.stop();
      engineRef.current = null;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isMicAvail]);

  // ── Keyboard submit ────────────────────────────────────────────────
  const handleKeyDown = useCallback((e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage(inputText);
    }
  }, [sendMessage, inputText]);

  // ── Mic button = Live Mode toggle ─────────────────────────────────
  const toggleLiveMode = useCallback(() => {
    const engine = engineRef.current;
    if (!engine) return;
    const nowLive = engine.toggleLiveMode();
    setIsLiveMode(nowLive);
    if (nowLive) {
      setStatus('live');
    } else {
      setStatus('idle');
      novaRef.current?.setEmotion('neutral');
      hideSub();
    }
  }, [hideSub]);

  // ── Interrupt Nova while speaking ─────────────────────────────────
  const interrupt = useCallback(() => {
    novaRef.current?.stopAudio?.();
    ttsRef.current?.stop?.();
    abortBrainRequest();
    hideSub();
    window.__novaMouth = 0;
    setStatus('idle');
    engineRef.current?.handleInterruptComplete();
  }, [hideSub]);

  // ── Quick suggestions ─────────────────────────────────────────────
  const suggestions = [
    "What's the weather like?",
    'Tell me something interesting',
    'Set a reminder for me',
    'What can you do?',
  ];

  const statusColor = STATUS_COLORS[status] ?? '#00e5ff';
  const isListening = status === 'listening';
  const isLive = isLiveMode;

  return (
    <>
      {/* ══════════════════════════════════════════════════════════
          ALL layers use position:fixed + explicit z-index.
          They are siblings under a React Fragment — no parent
          stacking context that could trap children.
          ══════════════════════════════════════════════════════════ */}

      {/* ── LAYER 0 (z-0): 3D VRM Canvas + loading overlay ── */}
      <NovaCompanion
        ref={novaRef}
        onLoaded={handleVrmLoaded}
        onLoadProgress={setLoadPct}
        onError={(e) => console.error('[App] VRM Error:', e)}
      />

      {/* ── LAYER 1 (z-10): Ambient gradients ── */}
      <AmbientBg status={status} />

      {/* ── LAYER 2 (z-50): Sci-Fi HUD overlay ── */}
      <div style={{
        position: 'fixed', inset: 0,
        zIndex: 50,
        pointerEvents: 'none',
        display: 'flex',
        flexDirection: 'column',
      }}>




        {/* ── TOP BAR ── */}
        <div style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          padding: '20px 24px 0',
          pointerEvents: 'none',
        }}>
          {/* Status pill — left */}
          <StatusPill status={status} backendOnline={backendOnline} />

          {/* Nova wordmark — center */}
          <div style={{
            position: 'absolute',
            left: '50%',
            transform: 'translateX(-50%)',
            top: 20,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 4,
          }}>
            <span style={{
              fontFamily: 'Orbitron, sans-serif',
              fontSize: '1.1rem',
              letterSpacing: '0.5em',
              fontWeight: 900,
              textTransform: 'uppercase',
              background: 'linear-gradient(135deg, #00e5ff 0%, #8b5cf6 100%)',
              WebkitBackgroundClip: 'text',
              WebkitTextFillColor: 'transparent',
              backgroundClip: 'text',
              filter: 'drop-shadow(0 0 12px rgba(0,229,255,0.4))',
            }}>
              NOVA
            </span>
            <span style={{
              fontFamily: 'Orbitron, sans-serif',
              fontSize: '0.45rem',
              letterSpacing: '0.35em',
              color: 'rgba(0,229,255,0.4)',
            }}>
              AI · COMPANION · v3.0
            </span>
            {/* Live Mode indicator pill */}
            {isLive && (
              <div style={{
                marginTop: 4,
                display: 'flex', alignItems: 'center', gap: 5,
                background: 'rgba(16,255,170,0.1)',
                border: '1px solid rgba(16,255,170,0.4)',
                borderRadius: 20, padding: '2px 10px',
                animation: 'novaLivePulse 1.5s ease-in-out infinite',
              }}>
                <div style={{ width: 6, height: 6, borderRadius: '50%', background: '#10ffaa', boxShadow: '0 0 6px #10ffaa' }} />
                <span style={{ fontFamily: 'Orbitron, sans-serif', fontSize: '0.45rem', letterSpacing: '0.2em', color: '#10ffaa' }}>LIVE</span>
              </div>
            )}
          </div>

          {/* Clock — right */}
          <ClockDisplay />
        </div>

        {/* ── SPACER ── */}
        <div style={{ flex: 1 }} />

        {/* ── CINEMATIC SUBTITLES (z-55 inside overlay) ── */}
        <Subtitles text={subtitle} visible={showSubtitle} />

        {/* ── RIGHT-SIDE FLOATING TOGGLE BUTTON (when closed) ── */}
        {!isChatOpen && (
          <div style={{
            position: 'absolute',
            right: 28,
            top: '50%',
            transform: 'translateY(-50%)',
            pointerEvents: 'auto',
            zIndex: 60,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 12,
          }}>
            <button
              onClick={() => setIsChatOpen(true)}
              title="Open Nova Chat"
              style={{
                width: 62,
                height: 62,
                borderRadius: '50%',
                background: 'linear-gradient(135deg, rgba(0,229,255,0.2) 0%, rgba(139,92,246,0.25) 100%)',
                border: '1.5px solid rgba(0,229,255,0.5)',
                backdropFilter: 'blur(20px)',
                WebkitBackdropFilter: 'blur(20px)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                boxShadow: '0 0 24px rgba(0,229,255,0.35), inset 0 0 14px rgba(0,229,255,0.15)',
                transition: 'all 0.3s cubic-bezier(.22,1,.36,1)',
                animation: 'novaFloatPulse 3s ease-in-out infinite',
              }}
              onMouseEnter={e => {
                e.currentTarget.style.transform = 'scale(1.12) translateY(-2px)';
                e.currentTarget.style.borderColor = '#00e5ff';
                e.currentTarget.style.boxShadow = '0 0 35px rgba(0,229,255,0.6), inset 0 0 20px rgba(0,229,255,0.3)';
              }}
              onMouseLeave={e => {
                e.currentTarget.style.transform = 'scale(1)';
                e.currentTarget.style.borderColor = 'rgba(0,229,255,0.5)';
                e.currentTarget.style.boxShadow = '0 0 24px rgba(0,229,255,0.35), inset 0 0 14px rgba(0,229,255,0.15)';
              }}
            >
              {/* Sci-fi chat icon */}
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none">
                <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" stroke="#00e5ff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                <circle cx="8.5" cy="11.5" r="1" fill="#00e5ff"/>
                <circle cx="12" cy="11.5" r="1" fill="#00e5ff"/>
                <circle cx="15.5" cy="11.5" r="1" fill="#00e5ff"/>
              </svg>

              {/* Message count badge if any */}
              {messages.length > 0 && (
                <div style={{
                  position: 'absolute',
                  top: -2,
                  right: -2,
                  width: 18,
                  height: 18,
                  borderRadius: '50%',
                  background: '#10ffaa',
                  color: '#010308',
                  fontSize: '0.65rem',
                  fontWeight: 800,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  boxShadow: '0 0 8px #10ffaa',
                }}>
                  {messages.length}
                </div>
              )}
            </button>

            <span style={{
              fontFamily: 'Orbitron, sans-serif',
              fontSize: '0.6rem',
              letterSpacing: '0.15em',
              color: 'rgba(0,229,255,0.75)',
              textShadow: '0 0 8px rgba(0,229,255,0.4)',
              userSelect: 'none',
            }}>
              CHAT
            </span>
          </div>
        )}

        {/* ── GLOBAL MIC / LIVE MODE BUTTON (bottom-left, visible when chatbox is closed) ── */}
        {isMicAvail && !isChatOpen && (
          <div style={{
            position: 'absolute',
            left: 28,
            bottom: 40,
            pointerEvents: 'auto',
            zIndex: 60,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 8,
          }}>
            <button
              id="nova-global-mic-btn"
              onClick={toggleLiveMode}
              title={isLive ? 'Stop Live Mode' : 'Start Live Mode — say Nova to wake'}
              style={{
                width: 56,
                height: 56,
                borderRadius: '50%',
                background: isLive
                  ? 'linear-gradient(135deg, rgba(16,255,170,0.25) 0%, rgba(0,229,255,0.2) 100%)'
                  : 'linear-gradient(135deg, rgba(0,229,255,0.1) 0%, rgba(139,92,246,0.15) 100%)',
                border: isLive
                  ? '1.5px solid rgba(16,255,170,0.7)'
                  : '1.5px solid rgba(0,229,255,0.4)',
                backdropFilter: 'blur(20px)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                boxShadow: isLive
                  ? '0 0 28px rgba(16,255,170,0.5), inset 0 0 14px rgba(16,255,170,0.2)'
                  : '0 0 18px rgba(0,229,255,0.25)',
                transition: 'all 0.3s cubic-bezier(.22,1,.36,1)',
                animation: isLive ? 'novaMicPulse 1.2s ease-in-out infinite' : 'novaFloatPulse 3s ease-in-out infinite',
              }}
            >
              {isLive ? (
                <svg width="20" height="20" viewBox="0 0 24 24" fill="#10ffaa">
                  <rect x="4" y="4" width="16" height="16" rx="3"/>
                </svg>
              ) : (
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
                  <rect x="9" y="2" width="6" height="11" rx="3" stroke="rgba(0,229,255,0.9)" strokeWidth="2"/>
                  <path d="M5 10a7 7 0 0014 0" stroke="rgba(0,229,255,0.9)" strokeWidth="2" strokeLinecap="round"/>
                  <line x1="12" y1="19" x2="12" y2="23" stroke="rgba(0,229,255,0.9)" strokeWidth="2" strokeLinecap="round"/>
                  <line x1="9" y1="23" x2="15" y2="23" stroke="rgba(0,229,255,0.9)" strokeWidth="2" strokeLinecap="round"/>
                </svg>
              )}
            </button>
            <span style={{
              fontFamily: 'Orbitron, sans-serif',
              fontSize: '0.55rem',
              letterSpacing: '0.1em',
              color: isLive ? '#10ffaa' : 'rgba(0,229,255,0.6)',
              textShadow: isLive ? '0 0 8px rgba(16,255,170,0.5)' : 'none',
            }}>
              {isLive ? 'STOP' : 'LIVE'}
            </span>
          </div>
        )}

        {/* ── RIGHT-SIDE VERTICALLY CENTERED CHAT PANEL (when open) ── */}
        {isChatOpen && (
          <div style={{
            position: 'absolute',
            right: 28,
            top: '50%',
            transform: 'translateY(-50%)',
            width: 'clamp(320px, 28vw, 420px)',
            height: 'clamp(460px, 72vh, 620px)',
            display: 'flex',
            flexDirection: 'column',
            background: 'rgba(4,12,30,0.85)',
            backdropFilter: 'blur(32px)',
            WebkitBackdropFilter: 'blur(32px)',
            border: `1.5px solid ${statusColor}40`,
            borderRadius: 24,
            boxShadow: `0 0 40px ${statusColor}22, 0 12px 40px rgba(0,0,0,0.7)`,
            pointerEvents: 'auto',
            zIndex: 60,
            animation: 'novaRightDrawerIn 0.35s cubic-bezier(.22,1,.36,1) forwards',
            overflow: 'hidden',
          }}>
            <HudCorners />

            {/* ── PANEL HEADER ── */}
            <div style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '14px 18px',
              borderBottom: '1px solid rgba(0,229,255,0.12)',
              background: 'rgba(2,6,16,0.5)',
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <div style={{
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: statusColor,
                  boxShadow: `0 0 8px ${statusColor}`,
                }} />
                <span style={{
                  fontFamily: 'Orbitron, sans-serif',
                  fontSize: '0.75rem',
                  letterSpacing: '0.15em',
                  color: '#e8f4ff',
                  fontWeight: 700,
                }}>
                  NOVA LINK // CHAT
                </span>
              </div>

              {/* Close (X) button */}
              <button
                onClick={() => setIsChatOpen(false)}
                title="Minimize Chat"
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: 8,
                  background: 'rgba(0,229,255,0.06)',
                  border: '1px solid rgba(0,229,255,0.2)',
                  color: 'rgba(0,229,255,0.7)',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transition: 'all 0.2s ease',
                }}
                onMouseEnter={e => {
                  e.currentTarget.style.background = 'rgba(255,51,102,0.2)';
                  e.currentTarget.style.borderColor = 'rgba(255,51,102,0.5)';
                  e.currentTarget.style.color = '#ff3366';
                }}
                onMouseLeave={e => {
                  e.currentTarget.style.background = 'rgba(0,229,255,0.06)';
                  e.currentTarget.style.borderColor = 'rgba(0,229,255,0.2)';
                  e.currentTarget.style.color = 'rgba(0,229,255,0.7)';
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                  <path d="M18 6L6 18M6 6l12 12" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                </svg>
              </button>
            </div>

            {/* ── CHAT MESSAGES BODY ── */}
            <div style={{
              flex: 1,
              padding: '16px',
              overflowY: 'auto',
              display: 'flex',
              flexDirection: 'column',
              gap: 4,
            }}>
              {messages.length === 0 && !streamingText ? (
                <div style={{
                  flex: 1,
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: 16,
                  textAlign: 'center',
                  color: 'rgba(0,229,255,0.4)',
                  padding: '20px',
                }}>
                  <div style={{
                    width: 50,
                    height: 50,
                    borderRadius: '50%',
                    background: 'rgba(0,229,255,0.05)',
                    border: '1px dashed rgba(0,229,255,0.25)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}>
                    <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" stroke="rgba(0,229,255,0.5)" strokeWidth="1.5"/>
                    </svg>
                  </div>
                  <div>
                    <div style={{ fontFamily: 'Orbitron, sans-serif', fontSize: '0.75rem', color: '#00e5ff', marginBottom: 4 }}>
                      READY TO ASSIST
                    </div>
                    <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.8rem' }}>
                      Say something or pick a suggestion below
                    </div>
                  </div>

                  {/* Suggestions list in empty state */}
                  <div style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                    width: '100%',
                    marginTop: 8,
                  }}>
                    {suggestions.map((s, i) => (
                      <button
                        key={i}
                        onClick={() => sendMessage(s)}
                        style={{
                          fontFamily: "'Space Grotesk', sans-serif",
                          fontSize: '0.75rem',
                          color: 'rgba(0,229,255,0.8)',
                          background: 'rgba(0,229,255,0.04)',
                          border: '1px solid rgba(0,229,255,0.12)',
                          borderRadius: 12,
                          padding: '8px 12px',
                          cursor: 'pointer',
                          textAlign: 'left',
                          transition: 'all 0.2s ease',
                        }}
                        onMouseEnter={e => {
                          e.currentTarget.style.background = 'rgba(0,229,255,0.12)';
                          e.currentTarget.style.borderColor = 'rgba(0,229,255,0.35)';
                          e.currentTarget.style.color = '#00e5ff';
                        }}
                        onMouseLeave={e => {
                          e.currentTarget.style.background = 'rgba(0,229,255,0.04)';
                          e.currentTarget.style.borderColor = 'rgba(0,229,255,0.12)';
                          e.currentTarget.style.color = 'rgba(0,229,255,0.8)';
                        }}
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <>
                  {messages.map(m => (
                    <ChatBubble key={m.id} role={m.role} text={m.text} emotion={m.emotion} />
                  ))}
                  {/* Live streaming bubble — shows partial response as it arrives */}
                  {streamingText && (
                    <div style={{
                      alignSelf: 'flex-start',
                      maxWidth: '82%',
                      background: 'linear-gradient(135deg, rgba(0,229,255,0.06) 0%, rgba(139,92,246,0.08) 100%)',
                      border: '1px solid rgba(0,229,255,0.15)',
                      borderRadius: '4px 16px 16px 16px',
                      padding: '10px 14px',
                      animation: 'novaBubbleIn 0.2s ease',
                    }}>
                      <div style={{
                        fontFamily: 'Orbitron, sans-serif',
                        fontSize: '0.6rem',
                        letterSpacing: '0.12em',
                        color: '#00e5ff',
                        marginBottom: 4,
                        opacity: 0.7,
                        display: 'flex', alignItems: 'center', gap: 6,
                      }}>
                        NOVA
                        <span style={{ display: 'inline-flex', gap: 2 }}>
                          <span style={{ width: 4, height: 4, borderRadius: '50%', background: '#00e5ff', animation: 'novaDotPulse 1s ease 0s infinite' }} />
                          <span style={{ width: 4, height: 4, borderRadius: '50%', background: '#00e5ff', animation: 'novaDotPulse 1s ease 0.2s infinite' }} />
                          <span style={{ width: 4, height: 4, borderRadius: '50%', background: '#00e5ff', animation: 'novaDotPulse 1s ease 0.4s infinite' }} />
                        </span>
                      </div>
                      <p style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.85rem', color: '#c8ddf0', margin: 0, lineHeight: 1.55 }}>
                        {streamingText}
                      </p>
                    </div>
                  )}
                </>
              )}
              <div ref={chatEndRef} />
            </div>

            {/* ── INPUT ROW (FOOTER) ── */}
            <div style={{
              padding: '12px 14px',
              borderTop: '1px solid rgba(0,229,255,0.1)',
              background: 'rgba(2,6,16,0.6)',
              display: 'flex',
              flexDirection: 'column',
              gap: 8,
            }}>
              <div style={{
                display: 'flex',
                gap: 8,
                alignItems: 'center',
              }}>
                {/* Text input */}
                <div style={{
                  flex: 1,
                  position: 'relative',
                  background: 'rgba(4,12,30,0.9)',
                  border: `1px solid ${status === 'idle' ? 'rgba(0,229,255,0.2)' : statusColor + '60'}`,
                  borderRadius: 16,
                  display: 'flex',
                  alignItems: 'center',
                  paddingLeft: 14,
                  paddingRight: 6,
                  transition: 'border-color 0.3s, box-shadow 0.3s',
                  boxShadow: status !== 'idle' ? `0 0 16px ${statusColor}18` : 'none',
                }}>
                  {status === 'speaking' && (
                    <div style={{ marginRight: 6 }}>
                      <VoiceWave active color="#00e5ff" />
                    </div>
                  )}
                  {status === 'listening' && (
                    <div style={{ marginRight: 6 }}>
                      <VoiceWave active color="#10ffaa" />
                    </div>
                  )}

                  <input
                    value={inputText}
                    onChange={e => setInputText(e.target.value)}
                    onKeyDown={handleKeyDown}
                    placeholder={
                      status === 'listening' ? 'Listening...' :
                      status === 'thinking'  ? 'Thinking...' :
                      status === 'speaking'  ? 'Speaking...' :
                      'Message Nova...'
                    }
                    disabled={status !== 'idle'}
                    style={{
                      flex: 1,
                      background: 'transparent',
                      border: 'none',
                      outline: 'none',
                      fontFamily: "'Space Grotesk', sans-serif",
                      fontSize: '0.85rem',
                      color: '#e8f4ff',
                      padding: '10px 0',
                      caretColor: '#00e5ff',
                      opacity: status !== 'idle' ? 0.5 : 1,
                    }}
                  />

                  {/* Send button */}
                  <button
                    onClick={() => sendMessage(inputText)}
                    disabled={!inputText.trim() || status !== 'idle'}
                    style={{
                      width: 32,
                      height: 32,
                      flexShrink: 0,
                      borderRadius: 10,
                      background: inputText.trim() && status === 'idle'
                        ? 'linear-gradient(135deg, #00e5ff, #1a6cff)'
                        : 'rgba(0,229,255,0.07)',
                      border: 'none',
                      cursor: inputText.trim() && status === 'idle' ? 'pointer' : 'not-allowed',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      transition: 'all 0.2s ease',
                    }}
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                      <path d="M22 2L11 13" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                      <path d="M22 2L15 22 11 13 2 9l20-7z" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                    </svg>
                  </button>
                </div>

                {/* Mic button — now toggles Live Mode */}
                <button
                  id="nova-mic-btn"
                  onClick={toggleLiveMode}
                  disabled={!isMicAvail}
                  title={isLive ? 'Stop Live Mode' : 'Start Live Mode (continuous conversation)'}
                  style={{
                    width: 42,
                    height: 42,
                    flexShrink: 0,
                    borderRadius: 14,
                    background: isLive
                      ? 'rgba(16,255,170,0.18)'
                      : 'rgba(4,12,30,0.9)',
                    border: isLive
                      ? '1.5px solid rgba(16,255,170,0.6)'
                      : '1px solid rgba(0,229,255,0.2)',
                    cursor: isMicAvail ? 'pointer' : 'not-allowed',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    transition: 'all 0.25s ease',
                    boxShadow: isLive ? '0 0 20px rgba(16,255,170,0.35)' : 'none',
                    animation: isLive ? 'novaMicPulse 1.2s ease-in-out infinite' : 'none',
                  }}
                >
                  {isLive ? (
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="#10ffaa">
                      <rect x="4" y="4" width="16" height="16" rx="2"/>
                    </svg>
                  ) : (
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
                      <rect x="9" y="2" width="6" height="11" rx="3"
                        stroke={isListening ? '#10ffaa' : 'rgba(0,229,255,0.7)'}
                        strokeWidth="2"/>
                      <path d="M5 10a7 7 0 0014 0" stroke={isListening ? '#10ffaa' : 'rgba(0,229,255,0.7)'} strokeWidth="2" strokeLinecap="round"/>
                      <line x1="12" y1="19" x2="12" y2="23" stroke={isListening ? '#10ffaa' : 'rgba(0,229,255,0.7)'} strokeWidth="2" strokeLinecap="round"/>
                      <line x1="9" y1="23" x2="15" y2="23" stroke={isListening ? '#10ffaa' : 'rgba(0,229,255,0.7)'} strokeWidth="2" strokeLinecap="round"/>
                    </svg>
                  )}
                </button>

                {/* Interrupt button — only when speaking or thinking */}
                {(status === 'speaking' || status === 'thinking') && (
                  <button
                    onClick={interrupt}
                    title="Stop Nova"
                    style={{
                      width: 42,
                      height: 42,
                      flexShrink: 0,
                      borderRadius: 14,
                      background: 'rgba(255,51,102,0.15)',
                      border: '1px solid rgba(255,51,102,0.4)',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      transition: 'all 0.2s ease',
                    }}
                  >
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="#ff3366">
                      <rect x="4" y="4" width="16" height="16" rx="2"/>
                    </svg>
                  </button>
                )}
              </div>
            </div>
          </div>
        )}

      </div>

      {/* ── VRM Load progress bar (bottom, full width, z-60) ── */}
      {!vrmLoaded && loadPct > 0 && loadPct < 100 && (
        <div style={{
          position: 'absolute', bottom: 0, left: 0, right: 0,
          height: 2, zIndex: 60,
          background: 'rgba(0,229,255,0.08)',
        }}>
          <div style={{
            height: '100%',
            width: `${loadPct}%`,
            background: 'linear-gradient(90deg, #00e5ff, #8b5cf6)',
            transition: 'width 0.3s ease',
            boxShadow: '0 0 8px rgba(0,229,255,0.6)',
          }} />
        </div>
      )}

      {/* ── Global keyframe injections ── */}
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@400;700;900&family=Space+Grotesk:wght@400;500;600&display=swap');

        @keyframes novaDotPulse {
          0%, 100% { opacity: 1; transform: scale(1); }
          50%       { opacity: 0.5; transform: scale(1.4); }
        }
        @keyframes novaBubbleIn {
          0%   { opacity: 0; transform: translateY(10px) scale(0.97); }
          60%  { opacity: 1; transform: translateY(-2px) scale(1.01); }
          100% { opacity: 1; transform: translateY(0) scale(1); }
        }
        @keyframes novaMicPulse {
          0%, 100% { box-shadow: 0 0 20px rgba(16,255,170,0.25); }
          50%       { box-shadow: 0 0 35px rgba(16,255,170,0.55); }
        }
        @keyframes novaFloatPulse {
          0%, 100% { transform: translateY(-50%) scale(1); }
          50%       { transform: translateY(-50%) scale(1.06); }
        }
        @keyframes novaRightDrawerIn {
          0%   { opacity: 0; transform: translateY(-50%) translateX(40px) scale(0.95); }
          60%  { opacity: 1; transform: translateY(-50%) translateX(-4px) scale(1.01); }
          100% { opacity: 1; transform: translateY(-50%) translateX(0) scale(1); }
        }
        @keyframes novaBar {
          from { transform: scaleY(0.3); }
          to   { transform: scaleY(1); }
        }
        @keyframes novaLivePulse {
          0%, 100% { box-shadow: 0 0 8px rgba(16,255,170,0.3); opacity: 0.85; }
          50%       { box-shadow: 0 0 18px rgba(16,255,170,0.7); opacity: 1; }
        }

        /* Scrollbar */
        ::-webkit-scrollbar { width: 3px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb {
          background: linear-gradient(180deg, #00e5ff, #8b5cf6);
          border-radius: 4px;
        }
      `}</style>
    </>
  );
}
