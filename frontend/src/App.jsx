import React, { useState, useEffect, useRef, useCallback } from 'react';
import { getReply, QUICK_COMMANDS } from './data/replies.js';
import { executeAction } from './data/actions.js';
import { askBrain, clearMemory } from './services/brain.js';
import { useBackendStatus, STATUS } from './services/status.js';
import { createWakeWordEngine, WAKE_PHASE } from './services/wakeWord.js';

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


/* Background */
function Bg({ state }) {
  const isSpeaking = state === 'speaking';
  return (
    <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none', overflow: 'hidden' }}>
      <div style={{ position: 'absolute', inset: 0, background: 'radial-gradient(ellipse 80% 60% at 50% 0%,rgba(26,108,255,0.08),transparent 70%)', transition: 'all 2s ease', opacity: isSpeaking ? 0.8 : 0.5 }} />
      <div style={{ position: 'absolute', inset: 0, background: 'radial-gradient(ellipse 55% 45% at 15% 85%,rgba(139,92,246,0.07),transparent 70%)' }} />
      <div className="bg-grid-motion" style={{ position: 'absolute', inset: -200, backgroundImage: 'linear-gradient(rgba(0,229,255,0.025) 1px,transparent 1px),linear-gradient(90deg,rgba(0,229,255,0.025) 1px,transparent 1px)', backgroundSize: '72px 72px', transform: 'perspective(1000px) rotateX(60deg) translateY(-100px) translateZ(-200px)', opacity: 0.6 }} />
      {/* Subtle floating particles */}
      <div className="particles-container"></div>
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

/* Message bubble */
function Bubble({ m }) {
  const u = m.role === 'user';
  const [displayedText, setDisplayedText] = useState(u ? m.text : '');

  useEffect(() => {
    if (u) return;
    let i = 0;
    const t = setInterval(() => {
      setDisplayedText(prev => prev + m.text.charAt(i));
      i++;
      if (i >= m.text.length) clearInterval(t);
    }, 15);
    return () => clearInterval(t);
  }, [m.text, u]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: u ? 'flex-end' : 'flex-start', gap: 4, animation: 'card-in 0.5s cubic-bezier(0.34, 1.56, 0.64, 1) forwards' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 1 }}>
        {!u && <div style={{ width: 20, height: 20, borderRadius: '50%', background: 'linear-gradient(135deg,#00e5ff,#1a6cff)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 9, fontWeight: 800, color: 'white', flexShrink: 0 }}>J</div>}
        <span className="font-display" style={{ fontSize: 9, color: 'var(--text-muted)', letterSpacing: '0.08em' }}>{u ? 'YOU' : 'JARVIS'} · {m.time}</span>
      </div>
      <div style={{ maxWidth: '82%', padding: '11px 15px', borderRadius: u ? '18px 18px 4px 18px' : '18px 18px 18px 4px', background: u ? 'linear-gradient(135deg,rgba(0,229,255,0.15),rgba(26,108,255,0.22))' : 'rgba(8,18,45,0.75)', border: `1px solid ${u ? 'rgba(0,229,255,0.28)' : 'rgba(255,255,255,0.06)'}`, backdropFilter: 'blur(12px)', boxShadow: u ? '0 4px 20px rgba(0,229,255,0.12)' : 'none' }}>
        <p style={{ fontSize: 13, lineHeight: 1.65, color: u ? '#e8f4ff' : 'var(--text-secondary)', fontFamily: 'var(--font-body)', margin: 0, whiteSpace: 'pre-wrap' }}>{displayedText}{!u && displayedText.length < m.text.length && <span style={{display:'inline-block', width:4, height:12, background:'var(--cyan)', animation:'blink 1s infinite', verticalAlign:'middle', marginLeft:2}}/>}</p>
      </div>
    </div>
  );
}

/* Left panel */
function LogPanel({ log }) {
  const r = useRef(); useEffect(() => { if (r.current) r.current.scrollTop = r.current.scrollHeight; }, [log]);
  return (
    <div className="glass-panel scan-overlay" style={{ display: 'flex', flexDirection: 'column', height: '100%', borderRadius: 20, overflow: 'hidden', position: 'relative' }}>
      <div className="hud-tl" /><div className="hud-tr" /><div className="hud-bl" /><div className="hud-br" />
      <div style={{ padding: '15px 16px 12px', display: 'flex', alignItems: 'center', gap: 8 }}>
        <div style={{ width: 7, height: 7, borderRadius: '50%', background: 'var(--cyan)', boxShadow: '0 0 6px 2px var(--cyan-dim)', animation: 'blink 2.2s ease-in-out infinite' }} />
        <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.22em' }}>COMMAND LOG</span>
        <span className="pill pill-cyan" style={{ marginLeft: 'auto' }}>{log.length}</span>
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

function StatusPanel({ tick }) {
  const [now, setNow] = useState(new Date());
  const [metricsData, setMetricsData] = useState(null);

  useEffect(() => { const id = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(id); }, []);

  useEffect(() => {
    const fetchMetrics = async () => {
      try {
        const res = await fetch('http://localhost:8000/api/metrics');
        if (res.ok) {
          const data = await res.json();
          setMetricsData(data);
        }
      } catch {
        console.warn("Backend metrics unavailable, using mock data.");
      }
    };
    fetchMetrics();
    const id = setInterval(fetchMetrics, 2000);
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
    <div className="glass-panel" style={{ display: 'flex', flexDirection: 'column', height: '100%', borderRadius: 20, overflow: 'hidden', position: 'relative' }}>
      <div className="hud-tl" /><div className="hud-tr" /><div className="hud-bl" /><div className="hud-br" />
      <div style={{ padding: '15px 16px 12px', display: 'flex', alignItems: 'center', gap: 8 }}>
        <div style={{ width: 7, height: 7, borderRadius: '50%', background: '#10ffaa', boxShadow: '0 0 6px 2px #0acc88', animation: 'blink 2.2s ease-in-out infinite' }} />
        <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.22em' }}>SYSTEM STATUS</span>
        <span className="pill pill-green" style={{ marginLeft: 'auto' }}>LIVE</span>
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
    : isChecking ? 'CONNECTING…' : 'OFFLINE';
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
        title={isOnline ? `Brain: ${brainInfo?.message || 'online'}` : 'Backend offline — app launch requires backend'}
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

export default function App() {
  const [log, setLog] = useState(INIT_LOG);
  const [msgs, setMsgs] = useState(() => {
    try { const s = localStorage.getItem('jarvis-chat'); return s ? JSON.parse(s) : []; } catch { return []; }
  });
  const [typing, setTyping] = useState(false);
  const [tick, setTick] = useState(0);
  const [val, setVal] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [wakePhase, setWakePhase] = useState(WAKE_PHASE.OFF);
  const { status: backendStatus, brainInfo, recheck } = useBackendStatus();
  const chatRef      = useRef();
  const engineRef    = useRef(null);   // wake word engine
  const sendRef      = useRef(null);   // always-current send fn
  const cmdQueueRef  = useRef([]);     // command queue
  const processingRef= useRef(false);  // one command at a time
  const stuckTimer   = useRef(null);   // processing-stuck watchdog

  const h = new Date().getHours();
  const greeting = h < 12 ? 'Good morning — systems ready.' : h < 17 ? 'Good afternoon. Standing by.' : 'Good evening. How can I help?';

  // ── speak ─────────────────────────────────────────────────────
  // Keeps TTS short: for action confirmations, strip first emoji+text
  // so JARVIS doesn't read out the whole formatted status block.
  function speak(text) {
    if (!text) return;
    window.speechSynthesis.cancel();
    // Strip lines that are just emoji+URL or debug info for TTS
    const ttsText = text
      .split('\n')
      .filter(l => {
        const t = l.trim();
        return t && !t.startsWith('http') && !t.startsWith('📋') && !t.startsWith('💡') && !t.startsWith('🔗');
      })
      .join(' ')
      .replace(/✅\s*/g, '')
      .replace(/⚠️\s*/g, '')
      .replace(/📤\s*/g, '')
      .replace(/⌨️\s*/g, '')
      .trim()
      .slice(0, 160); // cap TTS length

    if (!ttsText) return;
    const utterance = new SpeechSynthesisUtterance(ttsText);
    const voices = window.speechSynthesis.getVoices();
    const voice = voices.find(v => v.name.includes('Samantha') || v.name.includes('Google UK English Female') || v.lang === 'en-GB' || v.lang === 'en-US');
    if (voice) utterance.voice = voice;
    utterance.rate  = 1.05;
    utterance.onstart = () => setIsSpeaking(true);
    utterance.onend   = () => setIsSpeaking(false);
    utterance.onerror = () => setIsSpeaking(false);
    window.speechSynthesis.speak(utterance);
  }

  // ── processCommand — non-blocking core ───────────────────────
  // Runs one command asynchronously. Voice engine is already back in
  // STANDBY before this runs (wakeWord.js v2 sets phase on onend).
  async function processCommand(rawText) {
    const t = rawText.trim();
    if (!t) return;

    window.speechSynthesis.cancel();
    setIsSpeaking(false);

    const msgId = Date.now();
    setMsgs(p => [...p, { id: msgId, role: 'user', text: t, time: ts() }]);
    setLog(p  => [...p, { id: msgId + 1, icon: '💬', text: t, time: ts(), type: 'active' }]);
    setVal('');
    setTyping(true);

    // Arm stuck watchdog — if processCommand hangs >15s, clear typing
    clearTimeout(stuckTimer.current);
    stuckTimer.current = setTimeout(() => {
      setTyping(false);
      processingRef.current = false;
      runQueue();
    }, 15_000);

    try {
      // ── Action path ────────────────────────────────────────────
      const action = await executeAction(t);
      clearTimeout(stuckTimer.current);

      if (action.isAction) {
        const displayText = action.text
          .split('\n')
          .filter(l => {
            const s = l.trim();
            return s && !s.startsWith('Auto-send') && !s.startsWith('💡 Press') && !s.startsWith('👆');
          })
          .join('\n')
          .trim();

        setTimeout(() => {
          setTyping(false);
          setMsgs(p => [...p, { id: msgId + 2, role: 'jarvis', text: displayText, time: ts() }]);
          setLog(p  => [...p, { id: msgId + 3, icon: action.success ? '✅' : '⚠️', text: action.success ? 'Done' : 'Failed', time: ts(), type: action.success ? 'ok' : 'active' }]);
          speak(displayText);
          // Release queue slot after a short gap
          setTimeout(() => {
            processingRef.current = false;
            runQueue();
          }, 600);
        }, 300);
        return;
      }
    } catch (e) {
      console.warn('Action error:', e);
    }

    // ── Chat path ──────────────────────────────────────────────
    clearTimeout(stuckTimer.current);
    try {
      const brainReply = await askBrain(t);
      const replyText  = brainReply ?? getReply(t);
      setTimeout(() => {
        setTyping(false);
        setMsgs(p => [...p, { id: msgId + 2, role: 'jarvis', text: replyText, time: ts() }]);
        setLog(p  => [...p, { id: msgId + 3, icon: '🤖', text: 'Reply', time: ts(), type: 'ok' }]);
        speak(replyText);
        setTimeout(() => { processingRef.current = false; runQueue(); }, 600);
      }, 300);
    } catch {
      const reply = getReply(t);
      setTimeout(() => {
        setTyping(false);
        setMsgs(p => [...p, { id: msgId + 2, role: 'jarvis', text: reply, time: ts() }]);
        setLog(p  => [...p, { id: msgId + 3, icon: '🤖', text: 'Reply', time: ts(), type: 'ok' }]);
        speak(reply);
        setTimeout(() => { processingRef.current = false; runQueue(); }, 600);
      }, 300);
    }
  }

  // ── Command Queue runner ──────────────────────────────────────
  function runQueue() {
    if (processingRef.current) return;   // busy
    if (cmdQueueRef.current.length === 0) return;
    const next = cmdQueueRef.current.shift();
    processingRef.current = true;
    processCommand(next);
  }

  // ── Public send — pushes to queue ────────────────────────────
  // Called by: text input Enter, quick chips, wake word engine
  const send = (text) => {
    const t = (text || val).trim();
    if (!t) return;
    setVal('');
    // Sequential commands: "open Chrome, then open YouTube"
    // Split on ", then" or " then " boundaries
    const parts = t
      .split(/,?\s+then\s+/i)
      .map(p => p.trim())
      .filter(Boolean);
    cmdQueueRef.current.push(...parts);
    runQueue();
  };

  // Always keep sendRef current (read by async wake word callbacks)
  useEffect(() => { sendRef.current = send; });

  // ── Wake Word Engine Setup ────────────────────────────────────
  useEffect(() => {
    const engine = createWakeWordEngine({
      onPhaseChange: (p) => {
        setWakePhase(p);
        setIsListening(p === WAKE_PHASE.LISTENING || p === WAKE_PHASE.WAKING);
      },
      onWake: () => setVal(''),
      onCommand: (transcript) => {
        // Engine is already back in STANDBY (v2 behaviour)
        // Just push to queue — non-blocking
        setVal(transcript);
        sendRef.current?.(transcript);
      },
      onInterim: (partial) => setVal(partial),
      onError: (errCode) => {
        if (errCode === 'not-allowed') console.warn('[JARVIS] Mic denied — voice disabled');
      },
    });
    engineRef.current = engine;

    const t = setTimeout(() => engine.start(), 1000);
    return () => { clearTimeout(t); engine.stop(); };
  }, []);

  // ── Manual mic button ─────────────────────────────────────────
  const toggleListen = useCallback(() => {
    const engine = engineRef.current;
    if (!engine) return;
    if (isListening) {
      engine.forceStandby();
    } else {
      setVal('');
      engine.triggerManualListen();
    }
  }, [isListening]);

  useEffect(() => { const id = setInterval(() => setTick(t => t + 1), 2000); return () => clearInterval(id); }, []);
  useEffect(() => { if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight; }, [msgs, typing]);
  useEffect(() => { try { localStorage.setItem('jarvis-chat', JSON.stringify(msgs.slice(-50))); } catch { /* storage full or private mode */ } }, [msgs]);

  const clearChat = () => {
    setMsgs([]);
    localStorage.removeItem('jarvis-chat');
    window.speechSynthesis.cancel();
    setIsSpeaking(false);
    clearMemory('default'); // also reset server-side memory
  };

  // Calculate Orb state
  let orbState = 'idle';
  if (isSpeaking) orbState = 'speaking';
  else if (isListening) orbState = 'listening';
  else if (typing) orbState = 'thinking';

  return (
    <div style={{ position: 'relative', height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg-void)', overflow: 'hidden' }}>
      <Bg state={orbState} />

      {/* Top bar */}
      <header style={{ position: 'relative', zIndex: 10, display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 28px', height: 54, background: 'rgba(1,3,8,0.82)', backdropFilter: 'blur(24px)', borderBottom: '1px solid var(--border-subtle)', flexShrink: 0, transition: 'all 1s ease', boxShadow: isSpeaking ? '0 0 30px rgba(0,229,255,0.1)' : 'none' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={{ width: 8, height: 8, borderRadius: '50%', background: '#10ffaa', boxShadow: '0 0 8px 2px #0acc88', animation: 'blink 2.2s ease-in-out infinite' }} />
          <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.28em' }}>JARVIS OS v2.0</span>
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
          <span className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9 }}>{new Date().toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })}</span>
          <div style={{ width: 32, height: 32, borderRadius: '50%', background: 'linear-gradient(135deg,#00e5ff,#1a6cff)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 13, color: 'white', boxShadow: '0 0 14px rgba(0,229,255,0.3)' }}>J</div>
        </div>
      </header>

      {/* Main 3-column */}
      <main className="main-content" style={{ position: 'relative', zIndex: 10, flex: 1, display: 'flex', gap: 16, padding: '18px 22px', overflow: 'hidden', minHeight: 0 }}>

        {/* Left panel */}
        <aside className="side-panel" style={{ width: 260, flexShrink: 0, display: 'flex', flexDirection: 'column' }}>
          <LogPanel log={log} />
        </aside>

        {/* Center column */}
        <section style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', minWidth: 0, gap: 0 }}>

          {/* Title */}
          <div className="anim-fade-up" style={{ textAlign: 'center', paddingTop: 4, paddingBottom: 20, flexShrink: 0 }}>
            <p className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.35em', marginBottom: 8 }}>ADVANCED INTELLIGENCE SYSTEM</p>
            <h1 className="font-display title-pulse gradient-cyan" style={{ fontSize: 'clamp(3rem,6vw,5rem)', fontWeight: 900, letterSpacing: '0.18em', lineHeight: 1, marginBottom: 8 }}>JARVIS</h1>
            <p style={{ color: 'var(--text-secondary)', fontSize: 13, fontWeight: 400 }}>{greeting}</p>
          </div>

          {/* Orb */}
          <div className="anim-fade-up" style={{ animationDelay: '0.2s', opacity: 0, flexShrink: 0, marginBottom: 35 }}>
            <Orb state={orbState} />
          </div>

          {/* Chat panel */}
          <div className={`glass-panel panel-glow-${orbState}`} style={{ width: '100%', flex: 1, display: 'flex', flexDirection: 'column', borderRadius: 20, overflow: 'hidden', position: 'relative', minHeight: 0, transition: 'box-shadow 0.8s ease, border-color 0.8s ease' }}>
            <div className="hud-tl" /><div className="hud-tr" /><div className="hud-bl" /><div className="hud-br" />
            <div style={{ padding: '13px 16px 11px', display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
              <div style={{ width: 7, height: 7, borderRadius: '50%', background: 'var(--cyan)', boxShadow: '0 0 6px 2px var(--cyan-dim)', animation: 'blink 2.2s ease-in-out infinite' }} />
              <span className="font-display" style={{ color: 'var(--cyan)', fontSize: 9, letterSpacing: '0.22em' }}>CONVERSATION</span>
              {msgs.length > 0 && <button onClick={clearChat} style={{ marginLeft: 'auto', background: 'rgba(255,51,102,0.10)', border: '1px solid rgba(255,51,102,0.25)', borderRadius: 99, padding: '3px 10px', cursor: 'pointer', fontFamily: 'var(--font-display)', fontSize: 8, color: '#ff3366', letterSpacing: '0.1em', transition: 'all 0.2s' }}>CLEAR</button>}
              <span className="pill pill-cyan" style={{ marginLeft: msgs.length > 0 ? 6 : 'auto' }}>{msgs.length} MSG</span>
            </div>
            <div className="panel-divider" />

            {/* Messages */}
            <div ref={chatRef} style={{ flex: 1, overflowY: 'auto', padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 14, minHeight: 0 }}>
              {msgs.length === 0
                ? <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <p style={{ color: 'var(--text-muted)', fontSize: 13, fontFamily: 'var(--font-body)' }}>Ask JARVIS anything to begin a conversation</p>
                </div>
                : msgs.map(m => <Bubble key={m.id} m={m} />)
              }
              {typing && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <div style={{ width: 20, height: 20, borderRadius: '50%', background: 'linear-gradient(135deg,#00e5ff,#1a6cff)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 9, fontWeight: 800, color: 'white', flexShrink: 0 }}>J</div>
                  <div className="glass-card" style={{ borderRadius: '16px 16px 16px 4px' }}><Dots /></div>
                </div>
              )}
            </div>

            <div className="panel-divider" />
            {/* Input */}
            <div style={{ padding: '12px 14px', flexShrink: 0 }}>
              <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexWrap: 'wrap' }}>
                {QUICK_COMMANDS.map(c => <button key={c.cmd} className="chip" onClick={() => send(c.cmd)} disabled={typing}>{c.label}</button>)}
              </div>
              <div className="glass-input" style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px' }}>
                {/* Wake word indicator + mic button */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                  {/* Wake word status indicator — subtle pill above mic */}
                  {wakePhase !== WAKE_PHASE.OFF && (
                    <div
                      title={wakePhase === WAKE_PHASE.STANDBY ? 'Say "Jarvis" to activate' : wakePhase === WAKE_PHASE.LISTENING ? 'Listening for command...' : 'Waking up...'}
                      style={{
                        display: 'flex', alignItems: 'center', gap: 4,
                        padding: '2px 7px', borderRadius: 99, marginRight: 2,
                        background: wakePhase === WAKE_PHASE.LISTENING || wakePhase === WAKE_PHASE.WAKING
                          ? 'rgba(0,229,255,0.12)' : 'rgba(16,255,170,0.07)',
                        border: `1px solid ${
                          wakePhase === WAKE_PHASE.LISTENING || wakePhase === WAKE_PHASE.WAKING
                            ? 'rgba(0,229,255,0.3)' : 'rgba(16,255,170,0.18)'}`,
                        transition: 'all 0.4s ease',
                      }}
                    >
                      <div style={{
                        width: 4, height: 4, borderRadius: '50%',
                        background: wakePhase === WAKE_PHASE.LISTENING || wakePhase === WAKE_PHASE.WAKING
                          ? 'var(--cyan)' : '#10ffaa',
                        boxShadow: wakePhase === WAKE_PHASE.LISTENING || wakePhase === WAKE_PHASE.WAKING
                          ? '0 0 6px 2px rgba(0,229,255,0.6)' : '0 0 4px 1px rgba(16,255,170,0.5)',
                        animation: wakePhase === WAKE_PHASE.STANDBY ? 'blink 2.5s ease-in-out infinite' : 'blink 0.8s ease-in-out infinite',
                      }} />
                      <span className="font-display" style={{
                        fontSize: 7, letterSpacing: '0.12em',
                        color: wakePhase === WAKE_PHASE.LISTENING || wakePhase === WAKE_PHASE.WAKING
                          ? 'var(--cyan)' : '#10ffaa',
                      }}>
                        {wakePhase === WAKE_PHASE.STANDBY ? 'STANDBY' : wakePhase === WAKE_PHASE.WAKING ? 'WAKING' : 'ACTIVE'}
                      </span>
                    </div>
                  )}
                  <button className={`mic-btn ${isListening ? 'active' : ''}`} onClick={toggleListen} disabled={typing} style={{ position: 'relative', overflow: 'hidden' }}>
                    {isListening && (
                      <div style={{ position: 'absolute', inset: 0, borderRadius: '50%', background: 'rgba(0, 229, 255, 0.2)', animation: 'ping-slow 1.5s cubic-bezier(0, 0, 0.2, 1) infinite' }} />
                    )}
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke={isListening ? "var(--cyan)" : "currentColor"} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ zIndex: 1, transition: 'all 0.2s ease', transform: isListening ? 'scale(1.1)' : 'scale(1)' }}>
                      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
                      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                      <line x1="12" y1="19" x2="12" y2="23" /><line x1="8" y1="23" x2="16" y2="23" />
                    </svg>
                  </button>
                </div>
                <input id="jarvis-input" autoComplete="off" style={{ flex: 1, background: 'transparent', border: 'none', outline: 'none', color: 'var(--text-primary)', fontSize: 14, fontFamily: 'var(--font-body)', opacity: (typing || isListening) ? 0.5 : 1 }} placeholder={isListening ? "Listening..." : typing ? "Thinking..." : "Ask JARVIS anything…"} value={val} onChange={e => setVal(e.target.value)} onKeyDown={e => e.key === 'Enter' && send()} disabled={typing || isListening} />
                <button id="jarvis-send" className="send-btn" onClick={() => send()} disabled={typing || val.trim() === ''} style={{ opacity: (typing || val.trim() === '') ? 0.5 : 1 }}>
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" />
                  </svg>
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* Right panel */}
        <aside className="side-panel" style={{ width: 260, flexShrink: 0, display: 'flex', flexDirection: 'column' }}>
          <StatusPanel tick={tick} />
        </aside>
      </main>

      {/* Footer ticker */}
      <footer style={{ position: 'relative', zIndex: 10, height: 28, overflow: 'hidden', background: 'rgba(1,3,8,0.82)', borderTop: '1px solid var(--border-subtle)', display: 'flex', alignItems: 'center', flexShrink: 0 }}>
        <div style={{ animation: 'ticker 30s linear infinite', whiteSpace: 'nowrap', display: 'flex', gap: 48 }}>
          {[0, 1, 2].map(i => <span key={i} className="font-display" style={{ color: 'var(--text-muted)', fontSize: 9, letterSpacing: '0.18em' }}>⚡ JARVIS ONLINE · 🛡 FIREWALL ACTIVE · 🧠 NEURAL MESH SYNCED · 🌐 NETWORK STABLE · 🤖 AI CORE NOMINAL</span>)}
        </div>
      </footer>
    </div>
  );
}
