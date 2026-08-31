import React, { useState, useEffect, useLayoutEffect, useRef, useCallback } from 'react';
import { getReply, QUICK_COMMANDS } from './data/replies.js';
import { executeAction } from './data/actions.js';
import { askBrain, askBrainStream, abortBrainRequest, clearMemory, getSmartGreeting, getLastEmotion, getLastSuggestion } from './services/brain.js';
import { useBackendStatus, STATUS, markBackendOnline } from './services/status.js';
import { createWakeWordEngine, WAKE_PHASE } from './services/wakeWord.js';
import { getNovaTTS } from './services/voice.js';
import Nova3D from './components/Nova3D.jsx';
import VRMDebug from './components/VRMDebug.jsx';
import NovaCore from './components/NovaCore.jsx';
import NovaActivityFeed from './components/NovaActivityFeed.jsx';

const ts = () => new Date().toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' });

const INIT_LOG = [
  { id: 1, icon: '⚡', text: 'Quantum core boot', time: '20:00:01', type: 'ok' },
  { id: 2, icon: '🧠', text: 'Neural mesh linked', time: '20:00:03', type: 'ok' },
  { id: 3, icon: '🛡️', text: 'Encryption verified', time: '20:00:05', type: 'ok' },
  { id: 4, icon: '🌐', text: 'Network tunnels up', time: '20:00:08', type: 'ok' },
  { id: 5, icon: '🤖', text: 'AI engine online', time: '20:00:11', type: 'active' },
];

const METRICS = [
  { key: 'CPU', base: 34, color: '#00e5ff', s: '#0099bb' },
  { key: 'RAM', base: 58, color: '#8b5cf6', s: '#5b21b6' },
  { key: 'GPU', base: 21, color: '#10ffaa', s: '#0acc88' },
  { key: 'NET', base: 74, color: '#fbbf24', s: '#b45309' },
];

const MODULES = [
  { name: 'AI Engine', state: 'ONLINE', c: '#10ffaa' },
  { name: 'Voice Recog', state: 'STANDBY', c: '#fbbf24' },
  { name: 'Memory Bank', state: 'ONLINE', c: '#10ffaa' },
  { name: 'API Bridge', state: 'ONLINE', c: '#10ffaa' },
  { name: 'Firewall', state: 'ACTIVE', c: '#00e5ff' },
];


/* Background — gradient overlays only, no solid fill so VRM canvas shows through */
function Bg({ state }) {
  const isSpeaking = state === 'speaking';
  return (
    <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none', overflow: 'hidden', zIndex: 6 }}>
      <div style={{ position: 'absolute', inset: 0, background: 'radial-gradient(ellipse 60% 80% at 50% 50%, rgba(26,108,255,0.04), transparent 70%)', transition: 'all 2s ease', opacity: isSpeaking ? 0.8 : 0.5 }} />
      <div style={{ position: 'absolute', inset: 0, background: 'radial-gradient(circle at 50% 100%, rgba(139,92,246,0.08), transparent 60%)' }} />
    </div>
  );
}

/* Thinking particles — orbit around orb during processing */
function ThinkingParticles({ size }) {
  const particles = [
    { id: 0,  angle:   0, r: size * 0.62, dur: 3.2, delay: 0,    pSize: 4, color: '#a855f7' },
    { id: 1,  angle:  45, r: size * 0.72, dur: 4.1, delay: 0.4,  pSize: 3, color: '#8b5cf6' },
    { id: 2,  angle:  90, r: size * 0.58, dur: 2.8, delay: 0.8,  pSize: 5, color: '#c084fc' },
    { id: 3,  angle: 135, r: size * 0.78, dur: 3.7, delay: 1.2,  pSize: 3, color: '#a855f7' },
    { id: 4,  angle: 180, r: size * 0.65, dur: 4.5, delay: 0.6,  pSize: 4, color: '#7c3aed' },
    { id: 5,  angle: 225, r: size * 0.70, dur: 3.0, delay: 1.5,  pSize: 3, color: '#8b5cf6' },
    { id: 6,  angle: 270, r: size * 0.55, dur: 3.9, delay: 0.2,  pSize: 5, color: '#c084fc' },
    { id: 7,  angle: 315, r: size * 0.75, dur: 2.6, delay: 1.8,  pSize: 3, color: '#a855f7' },
  ];
  return (
    <div style={{ position: 'absolute', width: size, height: size, top: 0, left: 0, pointerEvents: 'none', zIndex: 5 }}>
      {particles.map(p => (
        <div
          key={p.id}
          style={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            width: p.pSize,
            height: p.pSize,
            borderRadius: '50%',
            background: p.color,
            boxShadow: `0 0 ${p.pSize * 3}px ${p.pSize * 2}px ${p.color}88`,
            '--start-angle': `${p.angle}deg`,
            '--orbit-r': `${p.r}px`,
            marginLeft: -p.pSize / 2,
            marginTop:  -p.pSize / 2,
            animation: `think-orbit ${p.dur}s ease-in-out infinite, think-particle-glow ${p.dur * 0.6}s ease-in-out infinite`,
            animationDelay: `${p.delay}s, ${p.delay}s`,
          }}
        />
      ))}
    </div>
  );
}

/* Full premium orb */
function Orb({ state }) {
  const size = 180;
  
  // Define state-based styles
  const isSpeaking = state === 'speaking';
  const isThinking = state === 'thinking';
  const isListening = state === 'listening';

  const coreClass = isSpeaking ? 'orb-core-speaking' : isThinking ? 'orb-core-thinking' : isListening ? 'orb-core-listening' : 'orb-core-idle';
  const ringSpeedMult = isSpeaking ? 0.3 : isThinking ? 0.5 : isListening ? 0.7 : 1;
  const mainColor = isThinking ? 'rgba(168,85,247' : isListening ? 'rgba(16,255,170' : 'rgba(0,229,255';
  const glowColor = isThinking ? '#a855f7' : isListening ? '#10ffaa' : '#00e5ff';
  
  return (
    <div style={{ position: 'relative', width: size, height: size, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, transition: 'all 0.5s ease' }}>
      {/* Thinking orbital particles — only rendered in thinking state */}
      {isThinking && <ThinkingParticles size={size} />}

      {/* Wave rings */}
      {[0, 1, 2].map(i => (
        <div key={i} style={{ position: 'absolute', borderRadius: '50%', width: size + 30 + i * 40, height: size + 30 + i * 40, border: `1px solid ${mainColor},0.15)`, animation: `wave-expand ${ (isSpeaking ? 1.5 : isListening ? 2 : 3) + i * 1.4}s ease-out infinite`, animationDelay: `${i * (isSpeaking ? 0.4 : 1.2)}s`, transition: 'all 0.5s ease' }} />
      ))}
      {/* Outer dashed ring */}
      <div className={isThinking ? 'ring-erratic' : 'ring-cw'} style={{ position: 'absolute', width: size - 4, height: size - 4, borderRadius: '50%', border: `1px dashed ${mainColor},0.25)`, animationDuration: `${25 * ringSpeedMult}s`, transition: 'border-color 0.5s ease' }} />
      {/* Mid ring with 3 dots */}
      <div className={isThinking ? 'ring-erratic-rev' : 'ring-ccw'} style={{ position: 'absolute', width: size - 32, height: size - 32, borderRadius: '50%', border: `1px solid ${mainColor},0.40)`, animationDuration: `${18 * ringSpeedMult}s` }}>
        {[0, 120, 240].map(d => (
          <div key={d} style={{ position: 'absolute', top: '50%', left: '50%', width: 6, height: 6, borderRadius: '50%', background: glowColor, boxShadow: `0 0 10px 3px ${glowColor}`, transform: `rotate(${d}deg) translateX(${(size - 32) / 2 - 3}px) translateY(-50%)`, transition: 'all 0.5s ease' }} />
        ))}
      </div>
      {/* Fast inner ring with dot */}
      <div className='ring-cw' style={{ position: 'absolute', width: size - 62, height: size - 62, borderRadius: '50%', border: `1.5px solid ${mainColor},0.5)`, animationDuration: `${7 * ringSpeedMult}s`, transition: 'border-color 0.5s ease' }}>
        <div style={{ position: 'absolute', top: 0, left: '50%', transform: 'translateX(-50%) translateY(-50%)', width: 8, height: 8, borderRadius: '50%', background: glowColor, boxShadow: `0 0 15px 5px ${glowColor}`, transition: 'all 0.5s ease' }} />
      </div>
      {/* Core */}
      <div className={coreClass} style={{ width: 90, height: 90, borderRadius: '50%', position: 'relative', zIndex: 10, border: `2px solid ${mainColor},0.7)`, background: isThinking
        ? `radial-gradient(circle at 36% 32%, rgba(255,255,255,0.25) 0%, rgba(168,85,247,0.85) 18%, rgba(99,102,241,0.65) 45%, rgba(139,92,246,0.55) 72%, rgba(6,10,28,0.95) 100%)`
        : `radial-gradient(circle at 36% 32%, rgba(255,255,255,0.3) 0%, ${mainColor},0.8) 18%, rgba(26,108,255,0.7) 45%, rgba(139,92,246,0.6) 72%, rgba(6,10,28,0.95) 100%)`, display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer', transition: 'all 0.5s ease' }}>
        <div style={{ position: 'absolute', inset: 0, borderRadius: '50%', background: 'linear-gradient(135deg,rgba(255,255,255,0.25) 0%,transparent 55%)', pointerEvents: 'none' }} />
        <svg width="36" height="36" viewBox="0 0 44 44" fill="none">
          <polygon points="22,4 38,13 38,31 22,40 6,31 6,13" stroke="rgba(255,255,255,0.9)" strokeWidth="1.5" fill={`${mainColor},0.15)`} style={{transition: 'fill 0.5s ease'}}/>
          <circle cx="22" cy="22" r="5" fill="white" opacity="0.95" />
          {[0, 60, 120, 180, 240, 300].map(d => <line key={d} x1="22" y1="16" x2="22" y2="11" stroke="rgba(255,255,255,0.6)" strokeWidth="1.2" transform={`rotate(${d} 22 22)`} />)}
        </svg>
      </div>
      {/* Label */}
      <div style={{ position: 'absolute', bottom: -30, display: 'flex', alignItems: 'center', gap: 6 }}>
        <div style={{ width: 7, height: 7, borderRadius: '50%', background: glowColor, boxShadow: `0 0 8px 2px ${glowColor}`, animation: 'blink 2.2s ease-in-out infinite', transition: 'all 0.5s ease' }} />
        <span className="font-display" style={{ color: glowColor, fontSize: 9, letterSpacing: '0.25em', transition: 'color 0.5s ease' }}>{state.toUpperCase()}</span>
      </div>
    </div>
  );
}

/* Typing dots */
function Dots() {
  return (
    <div style={{ display: 'flex', gap: 5, padding: '12px 16px', alignItems: 'center' }}>
      {[0, 1, 2].map(i => <div key={i} style={{ width: 7, height: 7, borderRadius: '50%', background: 'var(--cyan)', animation: 'blink 1.2s ease-in-out infinite', animationDelay: `${i * 0.2}s` }} />)}
    </div>
  );
}

/* Emotion indicator colors */
const EMOTION_COLORS = {
  happy: '#10ffaa',
  sad: '#8b5cf6',
  angry: '#ff3366',
  confused: '#fbbf24',
  urgent: '#ff6644',
  neutral: '#00e5ff',
};

const EMOTION_ICONS = {
  happy: '😊',
  sad: '🤗',
  angry: '😌',
  confused: '💡',
  urgent: '⚡',
  neutral: '',
};

/* Message bubble with emotion awareness */
function Bubble({ m }) {
  const u = m.role === 'user';
  // ── Null safety: text can be undefined if backend sends actions only ──
  const rawText = (m.text != null ? String(m.text) : '');
  const [displayedText, setDisplayedText] = useState(u ? rawText : '');
  const emotionData = m.emotion; // attached by processCommand

  useEffect(() => {
    if (u) return;
    if (!rawText) { setDisplayedText(''); return; }
    setDisplayedText(''); // reset on text change
    let i = 0;
    const t = setInterval(() => {
      i++;
      setDisplayedText(rawText.slice(0, i));
      if (i >= rawText.length) clearInterval(t);
    }, 15);
    return () => clearInterval(t);
  }, [rawText, u]);

  // ── Null safety for emotion ───────────────────────────────────────
  const detectedEmotion = emotionData?.detected || null;
  const emotionColor = detectedEmotion ? (EMOTION_COLORS[detectedEmotion] || EMOTION_COLORS.neutral) : null;
  const emotionIcon  = detectedEmotion ? (EMOTION_ICONS[detectedEmotion]  || '') : '';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: u ? 'flex-end' : 'flex-start', gap: 4, animation: 'card-in 0.5s cubic-bezier(0.34, 1.56, 0.64, 1) forwards' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 1 }}>
        {!u && <div style={{ width: 20, height: 20, borderRadius: '50%', background: 'linear-gradient(135deg,#00e5ff,#1a6cff)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 9, fontWeight: 800, color: 'white', flexShrink: 0 }}>N</div>}
        <span className="font-display" style={{ fontSize: 9, color: 'var(--text-muted)', letterSpacing: '0.08em' }}>{u ? 'YOU' : 'NOVA'} · {m.time}</span>
        {/* Emotion badge on NOVA replies */}
        {!u && detectedEmotion && detectedEmotion !== 'neutral' && (
          <span style={{
            fontSize: 8, padding: '1px 6px', borderRadius: 99,
            background: `${emotionColor}18`,
            border: `1px solid ${emotionColor}40`,
            color: emotionColor,
            fontFamily: 'var(--font-display)',
            letterSpacing: '0.1em',
          }}>
            {emotionIcon} {detectedEmotion.toUpperCase()}
          </span>
        )}
      </div>
      <div style={{ maxWidth: '82%', padding: '11px 15px', borderRadius: u ? '18px 18px 4px 18px' : '18px 18px 18px 4px', background: u ? 'linear-gradient(135deg,rgba(0,229,255,0.15),rgba(26,108,255,0.22))' : 'rgba(8,18,45,0.75)', border: `1px solid ${u ? 'rgba(0,229,255,0.28)' : 'rgba(255,255,255,0.06)'}`, backdropFilter: 'blur(12px)', boxShadow: u ? '0 4px 20px rgba(0,229,255,0.12)' : 'none' }}>
        <p style={{ fontSize: 13, lineHeight: 1.65, color: u ? '#e8f4ff' : 'var(--text-secondary)', fontFamily: 'var(--font-body)', margin: 0, whiteSpace: 'pre-wrap' }}>{displayedText}{!u && displayedText.length < rawText.length && <span style={{display:'inline-block', width:4, height:12, background:'var(--cyan)', animation:'blink 1s infinite', verticalAlign:'middle', marginLeft:2}}/>}</p>
      </div>
    </div>
  );
}


/* Left panel — collapsible drawer */
function LogPanel({ log, onClose }) {
  const r = useRef(); useEffect(() => { if (r.current) r.current.scrollTop = r.current.scrollHeight; }, [log]);
  return (
    <div className="glass-panel scan-overlay" style={{ display: 'flex', flexDirection: 'column', height: '100%', borderRadius: 20, overflow: 'hidden', position: 'relative', boxShadow: '0 0 40px rgba(0,229,255,0.12), 0 8px 32px rgba(0,0,0,0.6)' }}>
      <div className="hud-tl" /><div className="hud-tr" /><div className="hud-bl" /><div className="hud-br" />
      <div style={{ padding: '15px 16px 12px', display: 'flex', alignItems: 'center', gap: 8 }}>
        <div style={{ width: 7, height: 7, borderRadius: '50%', background: 'var(--cyan)', boxShadow: '0 0 6px 2px var(--cyan-dim)', animation: 'blink 2.2s ease-in-out infinite' }} />
        <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.22em' }}>COMMAND LOG</span>
        <span className="pill pill-cyan" style={{ marginLeft: 'auto' }}>{log.length}</span>
        {onClose && (
          <button
            onClick={onClose}
            title="Close"
            style={{
              marginLeft: 6, width: 22, height: 22, borderRadius: 7,
              background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)',
              cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
              flexShrink: 0, transition: 'all 0.15s ease',
            }}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.5)" strokeWidth="2.5" strokeLinecap="round">
              <line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        )}
      </div>
      <div className="panel-divider" />
      <div ref={r} style={{ flex: 1, overflowY: 'auto', padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 6 }}>
        {log.map(c => (
          <div key={c.id} className="glass-card" style={{ padding: '10px 12px', display: 'flex', gap: 10, alignItems: 'flex-start' }}>
            <span style={{ fontSize: 13, marginTop: 1 }}>{c.icon}</span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <p style={{ fontSize: 11, color: 'var(--text-primary)', lineHeight: 1.4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.text}</p>
              <p className="font-display" style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 2 }}>{c.time}</p>
            </div>
            <div style={{ width: 7, height: 7, borderRadius: '50%', background: c.type === 'active' ? '#10ffaa' : 'var(--cyan)', boxShadow: `0 0 4px 1px ${c.type === 'active' ? '#0acc88' : 'var(--cyan-dim)'}`, marginTop: 3, flexShrink: 0 }} />
          </div>
        ))}
      </div>
      <div className="panel-divider" />
      <div style={{ padding: '10px 16px', textAlign: 'center' }}>
        <span className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.15em' }}>ALL SYSTEMS NORMAL</span>
      </div>
    </div>
  );
}

function StatusPanel({ tick, onClose }) {
  const [now, setNow] = useState(new Date());
  const [metricsData, setMetricsData] = useState(null);

  useEffect(() => { const id = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(id); }, []);

  useEffect(() => {
    const fetchMetrics = async () => {
      try {
        const res = await fetch('http://127.0.0.1:8000/api/metrics');
        if (res.ok) {
          const data = await res.json();
          setMetricsData(data);
          markBackendOnline();
        }
      } catch {
        console.warn("Backend metrics unavailable, using mock data.");
      }
    };
    fetchMetrics();
    const id = setInterval(fetchMetrics, 5000);  // PERF: was 2000ms
    return () => clearInterval(id);
  }, []);

  const ms = METRICS.map(m => {
    let val = m.base + Math.round(Math.sin(tick / 4 + m.base) * 10);
    if (metricsData) {
      if (m.key === 'CPU') val = Math.round(metricsData.cpu);
      if (m.key === 'RAM') val = Math.round(metricsData.ram);
      if (m.key === 'GPU') val = Math.round(metricsData.gpu);
      if (m.key === 'NET') val = Math.round(metricsData.net);
    }
    return { ...m, v: Math.min(98, Math.max(6, val)) };
  });
  return (
    <div className="glass-panel" style={{ display: 'flex', flexDirection: 'column', height: '100%', borderRadius: 20, overflow: 'hidden', position: 'relative', boxShadow: '0 0 40px rgba(0,229,255,0.12), 0 8px 32px rgba(0,0,0,0.6)' }}>
      <div className="hud-tl" /><div className="hud-tr" /><div className="hud-bl" /><div className="hud-br" />
      <div style={{ padding: '15px 16px 12px', display: 'flex', alignItems: 'center', gap: 8 }}>
        <div style={{ width: 7, height: 7, borderRadius: '50%', background: '#10ffaa', boxShadow: '0 0 6px 2px #0acc88', animation: 'blink 2.2s ease-in-out infinite' }} />
        <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.22em' }}>SYSTEM STATUS</span>
        <span className="pill pill-green" style={{ marginLeft: 'auto' }}>LIVE</span>
        {onClose && (
          <button
            onClick={onClose}
            title="Close"
            style={{
              marginLeft: 6, width: 22, height: 22, borderRadius: 7,
              background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)',
              cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
              flexShrink: 0, transition: 'all 0.15s ease',
            }}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.5)" strokeWidth="2.5" strokeLinecap="round">
              <line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        )}
      </div>
      <div className="panel-divider" />
      <div style={{ flex: 1, overflowY: 'auto', padding: '14px', display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 11 }}>
          {ms.map(m => (
            <div key={m.key}>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 5 }}>
                <span className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.15em' }}>{m.key}</span>
                <span className="font-display" style={{ color: m.color, fontSize: 11, fontWeight: 700 }}>{m.v}%</span>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${m.v}%`, background: `linear-gradient(90deg,${m.color},${m.color}88)`, boxShadow: `0 0 8px ${m.s}` }} />
              </div>
            </div>
          ))}
        </div>
        <div className="panel-divider" />
        <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
          <p className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.15em', marginBottom: 4 }}>MODULES</p>
          {MODULES.map(m => (
            <div key={m.name} className="glass-card" style={{ padding: '8px 12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{m.name}</span>
              <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                <div style={{ width: 6, height: 6, borderRadius: '50%', background: m.c, boxShadow: `0 0 5px 1px ${m.c}88` }} />
                <span className="font-display" style={{ fontSize: 8, color: m.c, letterSpacing: '0.1em' }}>{m.state}</span>
              </div>
            </div>
          ))}
        </div>
        <div className="panel-divider" />
        <div className="glass-card" style={{ padding: '14px', textAlign: 'center' }}>
          <p className="font-display" style={{ color: 'var(--text-muted)', fontSize: 8, letterSpacing: '0.2em', marginBottom: 6 }}>SYSTEM CLOCK</p>
          <p className="font-display" style={{ color: 'var(--cyan)', fontSize: 20, letterSpacing: '0.12em', fontWeight: 700 }}>{now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</p>
          <p style={{ color: 'var(--text-muted)', fontSize: 10, marginTop: 4 }}>{now.toDateString()}</p>
        </div>
      </div>
    </div>
  );
}

/* Backend Status Badge — shown in header */
function BackendStatusBadge({ status, brainInfo, onReconnect }) {
  const isOnline   = status === STATUS.ONLINE;
  const isChecking = status === STATUS.CHECKING;
  const isOffline  = status === STATUS.OFFLINE;

  const dotColor = isOnline ? '#10ffaa' : isChecking ? '#fbbf24' : '#ff3366';
  const dotGlow  = isOnline ? '#0acc88' : isChecking ? '#b36200' : '#cc0033';
  const label    = isOnline
    ? (brainInfo?.provider ? brainInfo.provider.toUpperCase() : 'BACKEND')
    : isChecking ? 'CONNECTING…' : 'STANDBY';
  const bgColor  = isOnline
    ? 'rgba(16,255,170,0.08)'
    : isChecking ? 'rgba(251,191,36,0.08)'
    : 'rgba(255,51,102,0.10)';
  const borderColor = isOnline
    ? 'rgba(16,255,170,0.22)'
    : isChecking ? 'rgba(251,191,36,0.22)'
    : 'rgba(255,51,102,0.30)';
  const textColor = isOnline ? '#10ffaa' : isChecking ? '#fbbf24' : '#ff6688';

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <div
        title={isOnline ? `Brain: ${brainInfo?.message || 'online'}` : 'Reconnecting to backend...'}
        style={{
          display: 'flex', alignItems: 'center', gap: 5,
          padding: '3px 9px', borderRadius: 99,
          background: bgColor, border: `1px solid ${borderColor}`,
          cursor: isOffline ? 'pointer' : 'default',
          transition: 'all 0.3s ease',
        }}
        onClick={isOffline || isChecking ? onReconnect : undefined}
      >
        <div style={{
          width: 5, height: 5, borderRadius: '50%',
          background: dotColor,
          boxShadow: `0 0 6px 2px ${dotGlow}`,
          animation: isChecking ? 'blink 1s ease-in-out infinite' : isOnline ? 'blink 3s ease-in-out infinite' : 'none',
        }} />
        <span className="font-display" style={{ fontSize: 8, color: textColor, letterSpacing: '0.14em' }}>
          {label}
        </span>
      </div>
      {isOffline && (
        <button
          onClick={onReconnect}
          title="Click to retry backend connection"
          style={{
            display: 'flex', alignItems: 'center', gap: 4,
            padding: '3px 9px', borderRadius: 99, cursor: 'pointer',
            background: 'rgba(255,51,102,0.10)', border: '1px solid rgba(255,51,102,0.30)',
            fontFamily: 'var(--font-display)', fontSize: 8, color: '#ff6688',
            letterSpacing: '0.14em', transition: 'all 0.2s ease',
          }}
          onMouseEnter={e => { e.target.style.background = 'rgba(255,51,102,0.20)'; e.target.style.color = '#ff3366'; }}
          onMouseLeave={e => { e.target.style.background = 'rgba(255,51,102,0.10)'; e.target.style.color = '#ff6688'; }}
        >
          ↺ RECONNECT
        </button>
      )}
    </div>
  );
}

/* ── AlwaysOnVoiceBar ─────────────────────────────────────────────
   Replaces the old mic button. Shows the always-on listening state,
   wake flash, waveform animation, and a tap-to-speak fallback.
────────────────────────────────────────────────────────────────── */
function AlwaysOnVoiceBar({ wakePhase, isListening, isSpeaking, typing, micGranted, wakeFlash, onTapToSpeak, liveMode }) {
  const isActive   = isListening || wakePhase === WAKE_PHASE.WAKING;
  const isPassive  = wakePhase === WAKE_PHASE.PASSIVE || wakePhase === WAKE_PHASE.STANDBY;
  const isLiveListen = wakePhase === WAKE_PHASE.LIVE_LISTENING;
  const isLiveIdle = wakePhase === WAKE_PHASE.LIVE_IDLE;
  const isDenied   = micGranted === false;

  // Pick label + color based on state
  const label  = isDenied    ? 'MIC BLOCKED'   :
                 wakeFlash   ? 'WAKE WORD!'     :
                 isLiveListen? 'LIVE LISTENING' :
                 isListening ? 'LISTENING'      :
                 isSpeaking  ? 'SPEAKING'       :
                 typing      ? 'PROCESSING'     :
                 isLiveIdle  ? 'LIVE — READY'   :
                 isPassive   ? 'SAY "HEY NOVA"' : 'STANDBY';

  const dotColor = isDenied   ? '#ff3366'  :
                   wakeFlash  ? '#fbbf24'  :
                   isLiveListen? '#ff6644' :
                   isListening ? '#00e5ff' :
                   isSpeaking  ? '#00e5ff' :
                   typing      ? '#a855f7' :
                   isLiveIdle  ? '#ff8040' :
                   isPassive   ? '#10ffaa' : '#444';

  const bgColor = wakeFlash  ? 'rgba(251,191,36,0.12)'  :
                  isLiveListen? 'rgba(255,100,68,0.10)'  :
                  isListening ? 'rgba(0,229,255,0.08)'   :
                  isDenied    ? 'rgba(255,51,102,0.08)'  :
                  isLiveIdle  ? 'rgba(255,128,64,0.06)'  :
                  isPassive   ? 'rgba(16,255,170,0.05)'  : 'rgba(255,255,255,0.03)';

  const borderColor = wakeFlash  ? 'rgba(251,191,36,0.4)'  :
                      isLiveListen? 'rgba(255,100,68,0.4)'  :
                      isListening ? 'rgba(0,229,255,0.35)'  :
                      isDenied    ? 'rgba(255,51,102,0.35)' :
                      isLiveIdle  ? 'rgba(255,128,64,0.25)' :
                      isPassive   ? 'rgba(16,255,170,0.2)'  : 'rgba(255,255,255,0.06)';

  // Waveform bars — animated during active listening
  const BARS = [3, 5, 8, 12, 8, 14, 9, 6, 11, 7, 4, 10, 6, 13, 5, 8, 4, 3];

  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 10,
      padding: '8px 14px', borderRadius: 12,
      background: bgColor,
      border: `1px solid ${borderColor}`,
      transition: 'all 0.4s ease',
      minHeight: 40,
    }}>
      {/* Status dot */}
      <div style={{
        width: 7, height: 7, borderRadius: '50%', flexShrink: 0,
        background: dotColor,
        boxShadow: `0 0 8px 2px ${dotColor}88`,
        animation: wakeFlash ? 'blink 0.3s ease-in-out infinite' :
                   isActive   ? 'blink 0.6s ease-in-out infinite' :
                   isPassive  ? 'blink 3s ease-in-out infinite' : 'none',
        transition: 'all 0.3s ease',
      }} />

      {/* Waveform — shown when actively listening */}
      {isListening && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 2, height: 20 }}>
          {BARS.map((h, i) => (
            <div key={i} style={{
              width: 2.5, borderRadius: 2,
              background: dotColor,
              opacity: 0.7,
              height: h,
              animation: `voice-bar-${(i % 4) + 1} ${0.5 + (i % 3) * 0.15}s ease-in-out infinite`,
              animationDelay: `${i * 0.04}s`,
            }} />
          ))}
        </div>
      )}

      {/* Label */}
      <span className="font-display" style={{
        fontSize: 9, letterSpacing: '0.18em',
        color: dotColor, flex: 1,
        transition: 'color 0.3s ease',
      }}>
        {label}
      </span>

      {/* Interim transcript while listening */}
      {isListening && (
        <span style={{
          fontSize: 11, color: 'var(--text-secondary)',
          fontFamily: 'var(--font-body)', maxWidth: 200,
          overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
        }}>
          {/* val is shown in input below — intentionally empty here */}
        </span>
      )}

      {/* Tap-to-speak button — always visible as fallback */}
      <button
        onClick={onTapToSpeak}
        disabled={typing}
        title={isListening ? 'Stop listening' : isDenied ? 'Click to allow mic access' : 'Tap to speak'}
        style={{
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          width: 32, height: 32, borderRadius: 10, flexShrink: 0,
          background: isListening  ? 'rgba(0,229,255,0.15)' :
                      isDenied     ? 'rgba(255,51,102,0.12)' :
                                     'rgba(255,255,255,0.06)',
          border: `1px solid ${isListening ? 'rgba(0,229,255,0.4)' : isDenied ? 'rgba(255,51,102,0.3)' : 'rgba(255,255,255,0.1)'}`,
          cursor: typing ? 'not-allowed' : 'pointer',
          transition: 'all 0.2s ease',
          position: 'relative', overflow: 'hidden',
        }}
      >
        {isListening && (
          <div style={{
            position: 'absolute', inset: 0, borderRadius: 10,
            background: 'rgba(0,229,255,0.15)',
            animation: 'ping-slow 1.5s ease-in-out infinite',
          }} />
        )}
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none"
          stroke={isListening ? '#00e5ff' : isDenied ? '#ff3366' : 'rgba(255,255,255,0.5)'}
          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
          style={{ zIndex: 1, transition: 'all 0.2s ease' }}
        >
          {isListening ? (
            // Square stop icon when listening
            <rect x="6" y="6" width="12" height="12" rx="2" />
          ) : (
            // Mic icon when idle
            <>
              <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
              <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
              <line x1="12" y1="19" x2="12" y2="23" />
              <line x1="8" y1="23" x2="16" y2="23" />
            </>
          )}
        </svg>
      </button>
    </div>
  );
}

export default function App() {
  const [log, setLog] = useState(INIT_LOG);
  const [msgs, setMsgs] = useState(() => {
    try { const s = localStorage.getItem('nova-chat'); return s ? JSON.parse(s) : []; } catch { return []; }
  });
  const [typing, setTyping] = useState(false);
  const [tick, setTick] = useState(0);
  const [val, setVal] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [wakePhase, setWakePhase] = useState(WAKE_PHASE.OFF);
  const [micGranted, setMicGranted] = useState(null); // null=unknown, true=granted, false=denied
  const [wakeFlash, setWakeFlash] = useState(false);  // brief visual flash on wake
  const [logOpen, setLogOpen] = useState(false);       // collapsible log drawer
  const [unreadLog, setUnreadLog] = useState(0);       // unread log entries badge
  const [statusOpen, setStatusOpen] = useState(false); // collapsible status drawer
  const [chatOpen, setChatOpen] = useState(true);     // chat always open by default ✅

  const [liveMode, setLiveMode] = useState(false);     // active conversation mode
  const { status: backendStatus, brainInfo, recheck } = useBackendStatus();
  const chatRef      = useRef();
  const engineRef    = useRef(null);   // wake word engine
  const sendRef      = useRef(null);   // always-current send fn
  const speakRef     = useRef(null);   // always-current speak fn (used by SA-9 alert handler)
  const cmdQueueRef  = useRef([]);     // command queue
  const processingRef= useRef(false);  // one command at a time
  const stuckTimer   = useRef(null);   // processing-stuck watchdog

  const h = new Date().getHours();
  const localGreetings = h < 12
    ? ['Good morning! What are we working on today?', 'Morning! I\'m ready when you are.', 'Good morning — let\'s make today count.']
    : h < 17
    ? ['Good afternoon. What\'s on your mind?', 'Hey there! How can I help this afternoon?', 'Afternoon! What do you need?']
    : ['Good evening. How can I help?', 'Evening! What are we doing tonight?', 'Good evening — I\'m here whenever you need me.'];
  const [greeting, setGreeting] = useState(() => localGreetings[Math.floor(Math.random() * localGreetings.length)]);
  const [audioAmplitude, setAudioAmplitude] = useState(0);
  const [suggestion, setSuggestion] = useState(null); // proactive suggestion from AI
  
  // Cinematic Subtitles & Emotion State
  const [currentEmotion, setCurrentEmotion] = useState('neutral');
  const [currentSubtitle, setCurrentSubtitle] = useState('');
  const subtitleTimeoutRef = useRef(null);

  // ── Fetch smart greeting from backend on mount ─────────────────
  useEffect(() => {
    getSmartGreeting().then(g => { if (g) setGreeting(g); });
  }, []);

  // ── TTS singleton ref ─────────────────────────────────────────
  const ttsRef = useRef(null);
  function getTTS() {
    if (!ttsRef.current) ttsRef.current = getNovaTTS({
      openai_voice: 'nova',
      openai_model: 'tts-1-hd',
      speed: 0.95,
      voice_name: 'Google UK English Female',
      rate: 0.95,
      pitch: 1.05,
    });
    return ttsRef.current;
  }

  // ── speak: neural TTS → real amplitude → core animation ──────
  function speak(text) {
    if (!text) return;

    console.log('[NOVA] speak() called, text length:', text.length);

    // PERF: Truncate long responses for TTS — cut at sentence boundary for natural speech
    let speakText = text;
    if (speakText.length > 600) {
      // Find the last sentence-ending punctuation before 600 chars
      const cutoff = speakText.slice(0, 600);
      const lastSentence = cutoff.search(/[.!?।…][^.!?।…]*$/);
      speakText = lastSentence > 200 ? cutoff.slice(0, lastSentence + 1) : cutoff;
    }

    // 1. Stop any currently playing audio (without resetting speak state)
    const tts = getTTS();
    tts.stop();
    window.speechSynthesis?.cancel();
    abortBrainRequest();

    // 2. Instantly lock state → SPEAKING (prevents listening during API latency)
    setIsSpeaking(true);
    setAudioAmplitude(0);
    engineRef.current?.notifySpeakingStart?.();

    // 3. Start speaking (speak() internally resets _stopped flag)
    tts.speak(speakText, {
      onStart:     () => { 
        console.log('[NOVA] TTS playback started');
        if (subtitleTimeoutRef.current) clearTimeout(subtitleTimeoutRef.current);
      },
      onEnd:       () => { 
        console.log('[NOVA] TTS playback ended');
        setIsSpeaking(false); 
        setAudioAmplitude(0); 
        engineRef.current?.notifySpeakingDone?.();
        
        // Hide subtitle and reset emotion 3 seconds after speaking stops
        if (subtitleTimeoutRef.current) clearTimeout(subtitleTimeoutRef.current);
        subtitleTimeoutRef.current = setTimeout(() => {
          setCurrentSubtitle('');
          setCurrentEmotion('neutral');
        }, 3000);
      },
      onAmplitude: (v)  => { setAudioAmplitude(v); window.__novaMouth = Math.min(1, v * 2); },
    });
  }

  // ── interruptNova: INSTANTLY stop everything ──────────────────
  function interruptNova() {
    // 1. Stop TTS audio immediately
    getTTS().stop();
    window.speechSynthesis?.cancel();
    // 2. Abort any in-flight brain request
    abortBrainRequest();
    // 3. Reset UI state
    setIsSpeaking(false);
    setAudioAmplitude(0);
    if (subtitleTimeoutRef.current) clearTimeout(subtitleTimeoutRef.current);
    setCurrentSubtitle('');
    setCurrentEmotion('neutral');
  }

  // ── processCommand: streaming-first with interrupt support ────
  async function processCommand(rawText) {
    const t = rawText.trim();
    if (!t) { processingRef.current = false; runQueue(); return; }

    // STATE GUARD: If NOVA is speaking, interrupt first
    if (isSpeaking) {
      interruptNova();
    }

    // Stop any pending requests — user is giving a new command
    interruptNova();

    const msgId = Date.now();
    setMsgs(p => [...p, { id: msgId,     role: 'user',   text: t, time: ts() }]);
    setLog(p  => [...p, { id: msgId + 1, icon: '💬',        text: t, time: ts(), type: 'active' }]);
    setVal('');
    setTyping(true);

    clearTimeout(stuckTimer.current);
    stuckTimer.current = setTimeout(() => {
      setTyping(false); processingRef.current = false; runQueue();
    }, 30_000);  // Generous timeout for Anthropic thinking mode (was 15s)

    let released = false;
    function release(delay = 200) {
      if (released) return; released = true;
      clearTimeout(stuckTimer.current);
      setTimeout(() => { 
        processingRef.current = false; 
        engineRef.current?.notifyProcessingDone?.();
        runQueue(); 
      }, delay);
    }

    // ── STREAMING PATH — sentence-by-sentence delivery for fast TTS ──
    try {
      let fullReply = '';
      let emotionData = null;
      let firstSentenceReceived = false;

      const streamSuccess = await askBrainStream(t, {
        onSentence: (text, index, total) => {
          fullReply += (index > 0 ? ' ' : '') + text;
          setCurrentSubtitle(fullReply);

          if (!firstSentenceReceived) {
            firstSentenceReceived = true;
            setTyping(false);
            // Show the message bubble (will be updated as more sentences arrive)
            setMsgs(p => [...p, { id: msgId + 2, role: 'nova', text: fullReply, time: ts(), emotion: emotionData }]);
            setLog(p => [...p, { id: msgId + 3, icon: '🤖', text: 'Streaming reply', time: ts(), type: 'ok' }]);
          } else {
            // Update the existing message with accumulated text
            setMsgs(p => {
              const msgs = [...p];
              const idx = msgs.findIndex(m => m.id === msgId + 2);
              if (idx >= 0) {
                msgs[idx] = { ...msgs[idx], text: fullReply, emotion: emotionData };
              }
              return msgs;
            });
          }
        },

        onEmotion: (emotion) => {
          emotionData = emotion;
          setCurrentEmotion(emotion || 'neutral');
        },

        onContext: (context) => {
          if (context?.suggestion) {
            setSuggestion(context.suggestion);
          }
        },

        onActions: (actions) => {
          if (actions?.length > 0) {
            const successCount = actions.filter(a => a.success).length;
            setLog(p => [...p, {
              id: msgId + 4,
              icon: successCount === actions.length ? '✅' : '⚠️',
              text: `${successCount}/${actions.length} actions executed`,
              time: ts(),
              type: 'active'
            }]);
            
            // Fallback: If backend sends open_url or search_web, make sure frontend opens it too
            // just in case backend's os.startfile didn't pop up over the browser.
            actions.forEach(a => {
              // FIX: Use a.type (not a.action) — matches the shape from nova_router
              if ((a.type === 'open_url' || a.type === 'search_web' || a.type === 'open_website') && a.target) {
                const url = a.target.startsWith('http') ? a.target : `https://${a.target}`;
                window.open(url, '_blank');
              }
            });
          }
        },

        onDone: (finalText) => {
          console.log('[NOVA Debug] Stream done, full text length:', finalText?.length);
          // Update the message bubble with the final complete text
          if (finalText) {
            setMsgs(p => {
              const msgs = [...p];
              const idx = msgs.findIndex(m => m.id === msgId + 2);
              if (idx >= 0) {
                msgs[idx] = { ...msgs[idx], text: finalText, emotion: emotionData };
              }
              return msgs;
            });
            // Speak the full response via TTS (single speak call — cleaner than per-sentence)
            speak(finalText);
          }
          release(300);
        },

        onError: (errorMsg) => {
          console.warn('[NOVA] Stream error:', errorMsg);
          // Will fall through to classic path
        },
      });

      if (streamSuccess && firstSentenceReceived) {
        // Streaming worked — we're done
        return;
      }
    } catch (err) {
      console.warn('[NOVA] Stream failed, trying classic:', err);
    }

    // ── CLASSIC BRAIN PATH — fallback if streaming unavailable ───
    try {
      const brainReply = await askBrain(t);
      if (brainReply) {
        setTyping(false);
        const emotionData = getLastEmotion();
        setCurrentSubtitle(brainReply);
        if (emotionData) setCurrentEmotion(emotionData);
        setMsgs(p => [...p, { id: msgId + 2, role: 'nova', text: brainReply, time: ts(), emotion: emotionData }]);
        setLog(p  => [...p, { id: msgId + 3, icon: '🤖', text: 'Reply', time: ts(), type: 'ok' }]);
        speak(brainReply);
        const sug = getLastSuggestion();
        if (sug) setSuggestion(sug);
        release(300);
        return;
      }
    } catch (err) {
      console.warn('[NOVA] Brain error:', err);
    }

    // ── ACTION ENGINE — try frontend action handling ─────────────
    // This handles: open X, search X, navigate to X, etc.
    try {
      const action = await executeAction(t);
      if (action?.isAction) {
        const raw = action.text || '';
        const displayText = raw.split('\n')
          .filter(l => { const s = l.trim(); return s && !s.startsWith('Auto-send') && !s.startsWith('💡 Press') && !s.startsWith('👆'); })
          .join('\n').trim() || raw;
        setTyping(false);
        setMsgs(p => [...p, { id: msgId + 2, role: 'nova', text: displayText, time: ts() }]);
        setLog(p  => [...p, { id: msgId + 3, icon: action.success ? '✅' : '⚠️', text: action.success ? 'Done' : 'Failed', time: ts(), type: action.success ? 'ok' : 'active' }]);
        speak(displayText); release(400);
        return;
      }
    } catch (err) { console.warn('[NOVA] Action error:', err); }

    // ── LOCAL REPLY (last resort — conversational response) ──────
    const reply = getReply(t);
    setTyping(false);
    setMsgs(p => [...p, { id: msgId + 2, role: 'nova', text: reply, time: ts() }]);
    setLog(p  => [...p, { id: msgId + 3, icon: '🤖', text: 'Reply', time: ts(), type: 'ok' }]);
    speak(reply); release(400);
  }

  // ── Queue runner ──────────────────────────────────────────────
  function runQueue() {
    if (processingRef.current) return;
    const next = cmdQueueRef.current.shift();
    if (!next) return;
    processingRef.current = true;
    processCommand(next);
  }

  // ── send: entry point — splits "then" into queue ─────────────
  const send = (text) => {
    const t = (text || val).trim();
    if (!t) return;
    setVal('');
    const parts = t.split(/,?\s+then\s+/i).map(p => p.trim()).filter(Boolean);
    cmdQueueRef.current.push(...parts);
    runQueue();
  };

  useLayoutEffect(() => { sendRef.current = send; });
  // ── speakRef: always-current speak fn — prevents stale closure in SA-9 WS handler ──
  useLayoutEffect(() => { speakRef.current = speak; });

  // ── Wake Word Engine — Always-On Passive Listening + Interrupt ─
  useEffect(() => {
    const engine = createWakeWordEngine({
      onPhaseChange: (p) => {
        setWakePhase(p);
        setIsListening(
          p === WAKE_PHASE.LISTENING || 
          p === WAKE_PHASE.WAKING || 
          p === WAKE_PHASE.LIVE_LISTENING ||
          p === WAKE_PHASE.INTERRUPT_LISTENING
        );
      },
      onWake: () => {
        setVal('');
        // Brief visual flash when wake word is detected
        setWakeFlash(true);
        setTimeout(() => setWakeFlash(false), 600);
      },
      onCommand: (transcript) => { sendRef.current?.(transcript); },
      onInterim: (partial) => setVal(partial),
      onMicPermission: (granted) => setMicGranted(granted),
      onLiveModeChange: (active) => {
        setLiveMode(active);
        if (active) setChatOpen(true); // Auto-open chat when going live
      },
      // NEW: Interrupt handler — user spoke while NOVA was speaking
      onInterrupt: (interruptText) => {
        console.log('[NOVA] User interrupted with:', interruptText);
        // 1. Stop TTS and abort brain request immediately
        interruptNova();
        // 2. Notify engine that speaking stopped
        engine.handleInterruptComplete?.();
        // 3. Process the interrupt text as a new command
        if (interruptText && interruptText.trim().length >= 2) {
          // Short delay to ensure clean state transition
          setTimeout(() => {
            sendRef.current?.(interruptText);
          }, 100);
        }
      },
      onError: (errCode) => {
        if (errCode === 'not-allowed') {
          setMicGranted(false);
          console.warn('[NOVA] Mic permission denied — voice disabled');
        }
      },
    });
    engineRef.current = engine;

    // Start after a short delay (let the UI render first)
    const t = setTimeout(() => engine.start(), 800);
    return () => { clearTimeout(t); engine.stop(); };
  }, []);

  const toggleLiveMode = () => {
    engineRef.current?.toggleLiveMode?.();
  };

  // ── Manual tap-to-speak (backup for denied mic / mobile) ──────
  const tapToSpeak = useCallback(() => {
    const engine = engineRef.current;
    if (!engine) return;
    if (isListening) {
      engine.forcePassive?.() || engine.forceStandby?.();
    } else {
      setVal('');
      engine.triggerManualListen();
    }
  }, [isListening]);

  useEffect(() => { const id = setInterval(() => setTick(t => t + 1), 2000); return () => clearInterval(id); }, []);
  useEffect(() => { if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight; }, [msgs, typing]);
  useEffect(() => { try { localStorage.setItem('nova-chat', JSON.stringify(msgs.slice(-50))); } catch { /* storage full or private mode */ } }, [msgs]);

  // ── Step 6: SA-9 Proactive Alert WebSocket Listener ─────────────
  // Connects to the same /ws/nova-status channel.
  // On NOVA_ALERT: Nova speaks proactively WITHOUT any user input.
  useEffect(() => {
    let ws = null;
    let reconnectTimer = null;
    let dead = false;

    function connect() {
      if (dead) return;
      try {
        ws = new WebSocket('ws://127.0.0.1:8000/ws/nova-status');

        ws.onopen = () => {
          markBackendOnline();
        };

        ws.onmessage = (e) => {
          markBackendOnline();
          try {
            const event = JSON.parse(e.data);
            if (event.event !== 'NOVA_ALERT') return;

            const { speak_text, alert_type, severity } = event.data || {};
            if (!speak_text) return;

            // Add a system message bubble so user can see it in chat
            const alertId = Date.now();
            const icon = alert_type === 'battery' ? '🔋' : alert_type === 'cpu' ? '⚡' : '⚠️';
            setMsgs(p => [...p, {
              id:   alertId,
              role: 'nova',
              text: speak_text,
              time: ts(),
              system: true,
              alertType: alert_type,
              severity,
            }]);
            setLog(p => [...p, {
              id:   alertId + 1,
              icon,
              text: `Proactive alert: ${alert_type}`,
              time: ts(),
              type: severity === 'critical' ? 'error' : 'active',
            }]);

            // Speak it out loud immediately via ElevenLabs
            // Use speakRef to avoid stale closure (effect has empty [] deps)
            speakRef.current?.(speak_text);
            console.log(`[NOVA-SA9] Proactive alert: ${alert_type} → "${speak_text}"`);
            // Also add to chat log so user sees it in the bubble
            setLog(p => [...p, {
              id:   alertId + 2,
              icon: '🔔',
              text: `SA-9 alert spoken via ElevenLabs`,
              time: ts(),
              type: 'active',
            }]);
          } catch (parseErr) {
            // Ignore malformed events
          }
        };

        ws.onerror = () => { /* suppress — onclose handles reconnect */ };

        ws.onclose = () => {
          if (!dead) {
            reconnectTimer = setTimeout(connect, 2500);
          }
        };
      } catch {
        if (!dead) reconnectTimer = setTimeout(connect, 2500);
      }
    }

    // Slight delay so the main WS (ActivityFeed) connects first
    reconnectTimer = setTimeout(connect, 1000);

    return () => {
      dead = true;
      clearTimeout(reconnectTimer);
      try { ws?.close(); } catch { /* ignore */ }
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const clearChat = () => {
    setMsgs([]);
    localStorage.removeItem('nova-chat');
    interruptNova();
    clearMemory('default');
  };

  // ── Track unread log entries when panel is closed ───────────
  const prevLogLen = useRef(log.length);
  useEffect(() => {
    const added = log.length - prevLogLen.current;
    prevLogLen.current = log.length;
    if (added > 0 && !logOpen) setUnreadLog(n => n + added);
  }, [log, logOpen]);

  // Calculate Orb state
  let orbState = 'idle';
  if (isSpeaking) orbState = 'speaking';
  else if (isListening) orbState = 'listening';
  else if (typing) orbState = 'thinking';

  return (
    <div style={{ position: 'relative', height: '100%', display: 'flex', flexDirection: 'column', background: 'transparent', overflow: 'hidden' }}>

      {/* ── LAYER 1: 3D VRM Canvas (fixed, full-screen, under all UI) ── */}
      <div style={{ position: 'fixed', inset: 0, zIndex: 5, pointerEvents: 'none' }}>
        <VRMDebug />
      </div>

      <Bg state={orbState} />

      {/* Top bar */}
      <header style={{ position: 'relative', zIndex: 10, display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 28px', height: 54, background: 'rgba(1,3,8,0.82)', backdropFilter: 'blur(24px)', borderBottom: '1px solid var(--border-subtle)', flexShrink: 0, transition: 'all 1s ease', boxShadow: isSpeaking ? '0 0 30px rgba(0,229,255,0.1)' : 'none' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={{ width: 8, height: 8, borderRadius: '50%', background: '#10ffaa', boxShadow: '0 0 8px 2px #0acc88', animation: 'blink 2.2s ease-in-out infinite' }} />
          <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.28em' }}>NOVA OS v2.0</span>
          {isSpeaking ? (
            <div style={{ display: 'flex', gap: 2, alignItems: 'center', marginLeft: 6 }}>
              <div style={{ width: 2, height: 6, background: '#00e5ff', animation: 'blink 0.8s infinite' }} />
              <div style={{ width: 2, height: 10, background: '#00e5ff', animation: 'blink 1s infinite', animationDelay: '0.2s' }} />
              <div style={{ width: 2, height: 4, background: '#00e5ff', animation: 'blink 0.6s infinite', animationDelay: '0.4s' }} />
            </div>
          ) : (
            <span className="pill pill-cyan" style={{ marginLeft: 4 }}>ALPHA</span>
          )}
        </div>
        <nav style={{ display: 'flex', gap: 2 }}>
          {['Dashboard', 'Analytics', 'Memory', 'Settings'].map((n, i) => (
            <button key={n} className={`nav-btn ${i === 0 ? 'active' : ''}`}>{n}</button>
          ))}
        </nav>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <BackendStatusBadge status={backendStatus} brainInfo={brainInfo} onReconnect={recheck} />
          
          <button
            onClick={() => setStatusOpen(o => !o)}
            title="System Status"
            style={{
              width: 32, height: 32, borderRadius: 10,
              background: statusOpen ? 'rgba(0,229,255,0.15)' : 'rgba(255,255,255,0.06)',
              border: `1px solid ${statusOpen ? 'rgba(0,229,255,0.45)' : 'rgba(255,255,255,0.1)'}`,
              cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
              transition: 'all 0.2s', position: 'relative'
            }}
          >
            <div style={{ position: 'absolute', top: -3, right: -3, width: 8, height: 8, borderRadius: '50%', background: '#10ffaa', boxShadow: '0 0 6px #0acc88' }} />
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={statusOpen ? '#00e5ff' : "rgba(255,255,255,0.8)"} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="18" height="18" rx="2" />
              <path d="M3 9h18" /><path d="M9 21V9" />
            </svg>
          </button>

          <span className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9 }}>{new Date().toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })}</span>
          <div style={{ width: 32, height: 32, borderRadius: '50%', background: 'linear-gradient(135deg,#00e5ff,#1a6cff)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 13, color: 'white', boxShadow: '0 0 14px rgba(0,229,255,0.3)' }}>N</div>
        </div>
      </header>

      {/* ── Log drawer overlay (click-outside closes) ─────────── */}
      {logOpen && (
        <div
          onClick={() => setLogOpen(false)}
          style={{
            position: 'fixed', inset: 0, zIndex: 40,
            background: 'rgba(1,3,8,0.45)',
            backdropFilter: 'blur(2px)',
            animation: 'fade-in 0.22s ease',
          }}
        />
      )}

      {/* ── Log drawer panel (Left) ─────────────────────────────────────── */}
      <div style={{
        position: 'fixed', top: 54, left: 0, bottom: 28,
        width: 270, zIndex: 50,
        transform: logOpen ? 'translateX(0)' : 'translateX(-285px)',
        transition: 'transform 0.32s cubic-bezier(0.4,0,0.2,1)',
        padding: '14px 14px 14px 14px',
        pointerEvents: logOpen ? 'auto' : 'none',
      }}>
        <div
          onClick={e => e.stopPropagation()}
          style={{ height: '100%' }}
        >
          <LogPanel log={log} onClose={() => setLogOpen(false)} />
        </div>
      </div>

      {/* ── Floating Log Toggle Button (Left) ───────────────────────────── */}
      <button
        id="log-toggle-btn"
        onClick={() => { setLogOpen(o => !o); setUnreadLog(0); }}
        title="Command Log"
        style={{
          position: 'fixed',
          left: logOpen ? 275 : 16,
          top: '50%',
          transform: 'translateY(-50%)',
          zIndex: 55,
          width: 38, height: 38,
          borderRadius: 12,
          background: logOpen
            ? 'rgba(0,229,255,0.15)'
            : 'rgba(8,18,45,0.85)',
          border: `1px solid ${logOpen ? 'rgba(0,229,255,0.45)' : 'rgba(0,229,255,0.2)'}`,
          backdropFilter: 'blur(16px)',
          boxShadow: logOpen
            ? '0 0 20px rgba(0,229,255,0.25), 0 4px 24px rgba(0,0,0,0.4)'
            : '0 0 10px rgba(0,229,255,0.1), 0 4px 16px rgba(0,0,0,0.5)',
          cursor: 'pointer',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          transition: 'all 0.32s cubic-bezier(0.4,0,0.2,1)',
          flexShrink: 0,
        }}
      >
        {/* Activity icon */}
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
          stroke={logOpen ? '#00e5ff' : 'rgba(0,229,255,0.7)'}
          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
          style={{ transition: 'stroke 0.2s ease' }}
        >
          <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
        </svg>
        {/* Unread badge */}
        {!logOpen && unreadLog > 0 && (
          <div style={{
            position: 'absolute', top: -4, right: -4,
            minWidth: 16, height: 16, borderRadius: 99,
            background: '#00e5ff',
            color: '#010308',
            fontSize: 8, fontWeight: 800,
            fontFamily: 'var(--font-display)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            padding: '0 4px',
            boxShadow: '0 0 8px 2px rgba(0,229,255,0.6)',
            animation: 'blink 2s ease-in-out infinite',
          }}>
            {unreadLog > 99 ? '99+' : unreadLog}
          </div>
        )}
      </button>

      {/* Main layout — no side panels, full width center */}
      <main className="main-content" style={{ position: 'relative', zIndex: 10, flex: 1, display: 'flex', gap: 16, padding: '18px 64px 18px 64px', overflow: 'hidden', minHeight: 0 }}>

        {/* Center column */}
        <section style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minWidth: 0, gap: 0 }}>

          {/* Title */}
          <div className="anim-fade-up" style={{ textAlign: 'center', paddingTop: 4, paddingBottom: 20, flexShrink: 0 }}>
            <p className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.35em', marginBottom: 8 }}>CONVERSATIONAL AI AGENT</p>
            <h1 className="font-display title-pulse gradient-cyan" style={{ fontSize: 'clamp(3rem,6vw,5rem)', fontWeight: 900, letterSpacing: '0.18em', lineHeight: 1, marginBottom: 8 }}>NOVA</h1>
            <p style={{ color: 'var(--text-secondary)', fontSize: 13, fontWeight: 400 }}>{greeting}</p>
          </div>

          {/* (3D Avatar is rendered as a full-screen fixed layer below) */}

          {/* Cinematic Subtitles */}
          <div className={`cinematic-subtitles ${currentSubtitle ? 'visible' : ''}`}>
            {currentSubtitle}
          </div>

        </section>
      </main>

      {/* ── Chat drawer overlay (click-outside closes) ─────────── */}
      {chatOpen && (
        <div
          onClick={() => setChatOpen(false)}
          style={{
            position: 'fixed', inset: 0, zIndex: 40,
            background: 'rgba(1,3,8,0.45)',
            backdropFilter: 'blur(2px)',
            animation: 'fade-in 0.22s ease',
          }}
        />
      )}

      {/* ── Chat drawer panel (Right) ─────────────────────────────────────── */}
      <div style={{
        position: 'fixed', top: 54, right: 0, bottom: 28,
        width: 340, zIndex: 50,
        transform: chatOpen ? 'translateX(0)' : 'translateX(355px)',
        transition: 'transform 0.32s cubic-bezier(0.4,0,0.2,1)',
        padding: '14px 14px 14px 14px',
        pointerEvents: chatOpen ? 'auto' : 'none',
        display: 'flex', flexDirection: 'column'
      }}>
        <div onClick={e => e.stopPropagation()} style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
          {/* Chat panel */}
          <div className={`glass-panel panel-glow-${orbState}`} style={{ width: '100%', flex: 1, display: 'flex', flexDirection: 'column', borderRadius: 20, overflow: 'hidden', position: 'relative', minHeight: 0, transition: 'box-shadow 0.8s ease, border-color 0.8s ease', boxShadow: '0 0 40px rgba(0,229,255,0.12), 0 8px 32px rgba(0,0,0,0.6)' }}>
            <div className="hud-tl" /><div className="hud-tr" /><div className="hud-bl" /><div className="hud-br" />
            <div style={{ padding: '13px 16px 11px', display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
              <div style={{ width: 7, height: 7, borderRadius: '50%', background: 'var(--cyan)', boxShadow: '0 0 6px 2px var(--cyan-dim)', animation: 'blink 2.2s ease-in-out infinite' }} />
              <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.22em' }}>CONVERSATION</span>
              {msgs.length > 0 && <button onClick={clearChat} style={{ marginLeft: 'auto', background: 'rgba(255,51,102,0.10)', border: '1px solid rgba(255,51,102,0.25)', borderRadius: 99, padding: '3px 10px', cursor: 'pointer', fontFamily: 'var(--font-display)', fontSize: 8, color: '#ff3366', letterSpacing: '0.1em', transition: 'all 0.2s' }}>CLEAR</button>}
              <span className="pill pill-cyan" style={{ marginLeft: msgs.length > 0 ? 6 : 'auto' }}>{msgs.length} MSG</span>
              <button
                onClick={() => setChatOpen(false)}
                title="Close"
                style={{
                  marginLeft: 6, width: 22, height: 22, borderRadius: 7,
                  background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)',
                  cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
                  flexShrink: 0, transition: 'all 0.15s ease',
                }}
              >
                <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.5)" strokeWidth="2.5" strokeLinecap="round">
                  <line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" />
                </svg>
              </button>
            </div>
            <div className="panel-divider" />

            {/* Messages */}
            <div ref={chatRef} style={{ flex: 1, overflowY: 'auto', padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 14, minHeight: 0 }}>
              {msgs.length === 0
                ? <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <p style={{ color: 'var(--text-muted)', fontSize: 13, fontFamily: 'var(--font-body)', textAlign: 'center' }}>Talk to NOVA naturally<br/>She's listening</p>
                </div>
                : msgs.filter(m => m && m.role).map(m => <Bubble key={m.id} m={m} />)

              }
              {typing && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <div style={{ width: 20, height: 20, borderRadius: '50%', background: 'linear-gradient(135deg,#00e5ff,#1a6cff)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 9, fontWeight: 800, color: 'white', flexShrink: 0 }}>N</div>
                  <div className="glass-card" style={{ borderRadius: '16px 16px 16px 4px' }}><Dots /></div>
                </div>
              )}
            </div>

            <div className="panel-divider" />
            {/* Input bar */}
            <div style={{ padding: '12px 14px', flexShrink: 0 }}>
              {/* Proactive AI suggestion chip */}
              {suggestion && (
                <div style={{
                  display: 'flex', alignItems: 'center', gap: 6,
                  marginBottom: 8, padding: '6px 12px', borderRadius: 10,
                  background: 'rgba(251,191,36,0.08)',
                  border: '1px solid rgba(251,191,36,0.25)',
                  animation: 'card-in 0.4s cubic-bezier(0.34, 1.56, 0.64, 1) forwards',
                }}>
                  <span style={{ fontSize: 12 }}>💡</span>
                  <span style={{ flex: 1, fontSize: 11, color: '#fbbf24', fontFamily: 'var(--font-body)' }}>{suggestion}</span>
                  <button
                    className="chip"
                    onClick={() => { send(suggestion); setSuggestion(null); }}
                    style={{ background: 'rgba(251,191,36,0.15)', borderColor: 'rgba(251,191,36,0.4)', color: '#fbbf24' }}
                  >Yes</button>
                  <button
                    onClick={() => setSuggestion(null)}
                    style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'rgba(255,255,255,0.3)', fontSize: 12 }}
                  >✕</button>
                </div>
              )}
              {/* Quick chips */}
              <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexWrap: 'wrap' }}>
                {QUICK_COMMANDS.map(c => <button key={c.cmd} className="chip" onClick={() => send(c.cmd)} disabled={typing}>{c.label}</button>)}
              </div>

              {/* Always-on voice status bar */}
              <div style={{ marginBottom: 8 }}>
                <AlwaysOnVoiceBar
                  wakePhase={wakePhase}
                  isListening={isListening}
                  isSpeaking={isSpeaking}
                  typing={typing}
                  micGranted={micGranted}
                  wakeFlash={wakeFlash}
                  onTapToSpeak={tapToSpeak}
                  liveMode={liveMode}
                />
              </div>

              {/* Text input row */}
              <div className="glass-input" style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px' }}>
                <input
                  id="nova-input"
                  autoComplete="off"
                  style={{
                    flex: 1, background: 'transparent', border: 'none', outline: 'none',
                    color: 'var(--text-primary)', fontSize: 14, fontFamily: 'var(--font-body)',
                    opacity: (typing || isListening) ? 0.5 : 1, width: '100%'
                  }}
                  placeholder={
                    isListening ? '🎤 Listening...' :
                    typing      ? '🤔 Thinking...'  :
                    isSpeaking  ? '🔊 Speaking...'  :
                                  'Type message...'
                  }
                  value={val}
                  onChange={e => setVal(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && send()}
                  disabled={typing || isListening}
                />
                <button
                  id="nova-send"
                  className="send-btn"
                  onClick={() => send()}
                  disabled={typing || val.trim() === ''}
                  style={{ opacity: (typing || val.trim() === '') ? 0.4 : 1, flexShrink: 0 }}
                >
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" />
                  </svg>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* ── Floating Chat Toggle Button (Right) ───────────────────────────── */}
      <button
        id="chat-toggle-btn"
        onClick={() => setChatOpen(o => !o)}
        title="Conversation"
        style={{
          position: 'fixed',
          right: chatOpen ? 345 : 16,
          top: '50%',
          transform: 'translateY(-50%)',
          zIndex: 55,
          width: 38, height: 38,
          borderRadius: 12,
          background: chatOpen
            ? 'rgba(0,229,255,0.15)'
            : 'rgba(8,18,45,0.85)',
          border: `1px solid ${chatOpen ? 'rgba(0,229,255,0.45)' : 'rgba(0,229,255,0.2)'}`,
          backdropFilter: 'blur(16px)',
          boxShadow: chatOpen
            ? '0 0 20px rgba(0,229,255,0.25), 0 4px 24px rgba(0,0,0,0.4)'
            : '0 0 10px rgba(0,229,255,0.1), 0 4px 16px rgba(0,0,0,0.5)',
          cursor: 'pointer',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          transition: 'all 0.32s cubic-bezier(0.4,0,0.2,1)',
          flexShrink: 0,
        }}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
          stroke={chatOpen ? '#00e5ff' : 'rgba(0,229,255,0.7)'}
          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
          style={{ transition: 'stroke 0.2s ease' }}
        >
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      </button>

      {/* ── Status drawer overlay (click-outside closes) ─────────── */}
      {statusOpen && (
        <div
          onClick={() => setStatusOpen(false)}
          style={{
            position: 'fixed', inset: 0, zIndex: 40,
            background: 'rgba(1,3,8,0.45)',
            backdropFilter: 'blur(2px)',
            animation: 'fade-in 0.22s ease',
          }}
        />
      )}

      {/* ── Status drawer panel ─────────────────────────────────────── */}
      <div style={{
        position: 'fixed', top: 54, right: 0, bottom: 28,
        width: 270, zIndex: 50,
        transform: statusOpen ? 'translateX(0)' : 'translateX(285px)',
        transition: 'transform 0.32s cubic-bezier(0.4,0,0.2,1)',
        padding: '14px 14px 14px 14px',
        pointerEvents: statusOpen ? 'auto' : 'none',
      }}>
        <div
          onClick={e => e.stopPropagation()}
          style={{ height: '100%' }}
        >
          <StatusPanel tick={tick} onClose={() => setStatusOpen(false)} />
        </div>
      </div>

      {/* Footer ticker */}
      <footer style={{ position: 'relative', zIndex: 10, height: 28, overflow: 'hidden', background: 'rgba(1,3,8,0.82)', borderTop: '1px solid var(--border-subtle)', display: 'flex', alignItems: 'center', flexShrink: 0 }}>
        <div style={{ animation: 'ticker 30s linear infinite', whiteSpace: 'nowrap', display: 'flex', gap: 48 }}>
          {[0, 1, 2].map(i => <span key={i} className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.18em' }}>⚡ NOVA ONLINE · 🛡 FIREWALL ACTIVE · 🧠 NEURAL MESH SYNCED · 🌐 NETWORK STABLE · 🤖 AI CORE NOMINAL</span>)}
        </div>
      </footer>
    </div>
  );
}
