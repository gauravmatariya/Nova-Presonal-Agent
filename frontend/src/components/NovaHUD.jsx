/**
 * NovaHUD.jsx — Flawless 2D Circular J.A.R.V.I.S. Glowing Core
 * ═════════════════════════════════════════════════════════════════════
 * 100% PERFECT CIRCLES ONLY — NO 3D TILT — NO OVALS — NO RECTANGLES
 *
 * Front-facing, pure circular cybernetic core with spinning mechanical rings,
 * layered cyan glows, audio-reactive bounce scaling, and state transitions.
 */

import React, { useState, useEffect, useRef, useMemo } from 'react';

const THEMES = {
  idle: {
    primary: '#00ffff',
    secondary: '#0077ff',
    coreGlow: 'rgba(0, 255, 255, 0.7)',
    outerGlow: 'rgba(0, 255, 255, 0.25)',
    status: 'STANDBY',
  },
  listening: {
    primary: '#10ffaa',
    secondary: '#00e5ff',
    coreGlow: 'rgba(16, 255, 170, 0.8)',
    outerGlow: 'rgba(16, 255, 170, 0.3)',
    status: 'LISTENING',
  },
  thinking: {
    primary: '#c084fc',
    secondary: '#818cf8',
    coreGlow: 'rgba(192, 132, 252, 0.8)',
    outerGlow: 'rgba(192, 132, 252, 0.3)',
    status: 'PROCESSING',
  },
  speaking: {
    primary: '#00ffff',
    secondary: '#38bdf8',
    coreGlow: 'rgba(0, 255, 255, 0.9)',
    outerGlow: 'rgba(0, 255, 255, 0.4)',
    status: 'SPEAKING',
  },
  live: {
    primary: '#10ffaa',
    secondary: '#00ffff',
    coreGlow: 'rgba(16, 255, 170, 0.75)',
    outerGlow: 'rgba(16, 255, 170, 0.3)',
    status: 'LIVE',
  },
  waking: {
    primary: '#fbbf24',
    secondary: '#f59e0b',
    coreGlow: 'rgba(251, 191, 36, 0.8)',
    outerGlow: 'rgba(251, 191, 36, 0.3)',
    status: 'WAKING',
  },
  error: {
    primary: '#ff3366',
    secondary: '#ef4444',
    coreGlow: 'rgba(255, 51, 102, 0.8)',
    outerGlow: 'rgba(255, 51, 102, 0.3)',
    status: 'ALERT',
  },
};

export default function NovaHUD({
  state = 'idle',
  audioVolume = 0,
  isListening = false,
  isSpeaking = false,
  isLive = false,
}) {
  const containerRef = useRef(null);
  const rafRef = useRef(null);

  // Determine current active theme
  const currentTheme = useMemo(() => {
    if (state === 'error') return THEMES.error;
    if (state === 'waking') return THEMES.waking;
    if (isSpeaking || state === 'speaking') return THEMES.speaking;
    if (isListening || state === 'listening') return THEMES.listening;
    if (state === 'thinking') return THEMES.thinking;
    if (isLive || state === 'live') return THEMES.live;
    return THEMES.idle;
  }, [state, isSpeaking, isListening, isLive]);

  // Audio Reactive Bounce Scaling (Direct GPU Compositor update — 0 React re-renders)
  useEffect(() => {
    let currentScaleVal = 1.0;

    const updateAudio = () => {
      let rawAmp = 0;
      if (typeof window !== 'undefined' && typeof window.__novaMouth === 'number') {
        rawAmp = window.__novaMouth;
      } else if (typeof audioVolume === 'number') {
        rawAmp = audioVolume;
      }

      // Smooth audio normalization (0 to 1)
      const amp = Math.max(0, Math.min(1, rawAmp));
      const target = 1.0 + amp * 0.18; // gentle, refined beat

      // Smooth lerp
      currentScaleVal += (target - currentScaleVal) * 0.25;
      if (containerRef.current) {
        containerRef.current.style.transform = `scale(${currentScaleVal.toFixed(3)})`;
      }

      rafRef.current = requestAnimationFrame(updateAudio);
    };

    rafRef.current = requestAnimationFrame(updateAudio);

    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [audioVolume]);

  const { primary, secondary, coreGlow, outerGlow, status } = currentTheme;

  return (
    <div
      id="nova-cinematic-hud-root"
      style={{
        position: 'absolute',
        inset: 0,
        zIndex: 0,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        pointerEvents: 'none',
        overflow: 'hidden',
        background: 'transparent',
      }}
    >
      {/* ── Main Audio-Reactive Scalable Circle Container ── */}
      <div
        ref={containerRef}
        style={{
          position: 'relative',
          width: 330,
          height: 330,
          borderRadius: '50%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          transform: 'scale(1)',
          transition: 'transform 0.1s ease-out',
          willChange: 'transform',
        }}
      >
        {/* Ambient Radial Aura Glow */}
        <div
          style={{
            position: 'absolute',
            width: 320,
            height: 320,
            borderRadius: '50%',
            background: `radial-gradient(circle, ${outerGlow} 0%, rgba(0,0,0,0) 70%)`,
            pointerEvents: 'none',
            transition: 'background 0.4s ease',
          }}
        />

        {/* ── Ring 4 (Outermost Ambient Orbit) ── */}
        <div
          className="nova-spin-ccw-slow"
          style={{
            position: 'absolute',
            width: 290,
            height: 290,
            borderRadius: '50%',
            border: `1.5px dashed ${primary}33`,
            boxShadow: `0 0 20px ${primary}15`,
            transition: 'border-color 0.4s ease',
          }}
        />

        {/* ── Ring 3 (Outer High-Tech Segmented Ring) ── */}
        <div
          className="nova-spin-cw-slow"
          style={{
            position: 'absolute',
            width: 240,
            height: 240,
            borderRadius: '50%',
            border: '2px solid transparent',
            borderTop: `2.5px solid ${primary}`,
            borderBottom: `2.5px solid ${primary}`,
            borderLeft: `1.5px dotted ${primary}66`,
            borderRight: `1.5px dotted ${primary}66`,
            boxShadow: `0 0 16px ${outerGlow}`,
            transition: 'all 0.4s ease',
          }}
        />

        {/* ── Ring 2 (Middle Mechanical Dashed Ring) ── */}
        <div
          className="nova-spin-ccw-med"
          style={{
            position: 'absolute',
            width: 185,
            height: 185,
            borderRadius: '50%',
            border: `1.5px dashed ${primary}88`,
            borderTop: `2px solid ${primary}`,
            borderBottom: `2px solid ${primary}`,
            boxShadow: `0 0 14px ${outerGlow}`,
            transition: 'all 0.4s ease',
          }}
        />

        {/* ── Ring 1 (Inner Fast High-Tech Track with Node Points) ── */}
        <div
          className="nova-spin-cw-fast"
          style={{
            position: 'absolute',
            width: 132,
            height: 132,
            borderRadius: '50%',
            border: `1.5px solid transparent`,
            borderTop: `2px solid ${primary}`,
            borderBottom: `2px solid ${primary}`,
            boxShadow: `0 0 12px ${coreGlow}`,
            transition: 'all 0.4s ease',
          }}
        >
          {/* Orbiting Tech Pip Nodes at 0, 90, 180, 270 deg */}
          {[0, 90, 180, 270].map((deg) => (
            <div
              key={deg}
              style={{
                position: 'absolute',
                top: '50%',
                left: '50%',
                width: 5,
                height: 5,
                marginLeft: -2.5,
                marginTop: -2.5,
                borderRadius: '50%',
                background: '#ffffff',
                boxShadow: `0 0 6px ${primary}, 0 0 12px ${primary}`,
                transform: `rotate(${deg}deg) translate(66px)`,
              }}
            />
          ))}
        </div>

        {/* ── Innermost Precision Ring ── */}
        <div
          className="nova-spin-ccw-fast"
          style={{
            position: 'absolute',
            width: 96,
            height: 96,
            borderRadius: '50%',
            border: `1px dashed ${primary}aa`,
            boxShadow: `0 0 8px ${coreGlow}`,
            transition: 'all 0.4s ease',
          }}
        />

        {/* ── THE CENTER CORE: Perfectly Round J.A.R.V.I.S. Core ── */}
        <div
          style={{
            position: 'absolute',
            width: 76,
            height: 76,
            borderRadius: '50%',
            background: `radial-gradient(circle, #ffffff 0%, ${primary} 35%, ${secondary} 75%, #020814 100%)`,
            boxShadow: `0 0 28px ${coreGlow}, 0 0 50px ${outerGlow}, inset 0 0 16px rgba(255,255,255,0.8)`,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            userSelect: 'none',
            animation: 'novaCorePulse 2.8s ease-in-out infinite',
            transition: 'box-shadow 0.4s ease, background 0.4s ease',
            zIndex: 10,
          }}
        >
          {/* N.O.V.A. Wordmark */}
          <span
            style={{
              fontFamily: "'Orbitron', sans-serif",
              fontSize: '0.62rem',
              fontWeight: 900,
              letterSpacing: '0.2em',
              marginRight: '-0.2em',
              color: '#ffffff',
              textShadow: `0 0 6px #000000, 0 0 12px ${primary}`,
            }}
          >
            N.O.V.A.
          </span>
        </div>

        {/* Telemetry Status Sub-Pill directly below the Core */}
        <div
          style={{
            position: 'absolute',
            bottom: 35,
            display: 'flex',
            alignItems: 'center',
            gap: 5,
            padding: '2px 10px',
            borderRadius: 10,
            background: 'rgba(2, 8, 20, 0.75)',
            border: `1px solid ${primary}44`,
            backdropFilter: 'blur(8px)',
            boxShadow: `0 0 10px ${outerGlow}`,
            transition: 'all 0.4s ease',
            zIndex: 11,
          }}
        >
          <span
            style={{
              width: 4,
              height: 4,
              borderRadius: '50%',
              background: primary,
              boxShadow: `0 0 6px ${primary}`,
              animation: 'novaDotGlow 1.2s ease-in-out infinite',
            }}
          />
          <span
            style={{
              fontFamily: "'Orbitron', sans-serif",
              fontSize: '0.45rem',
              fontWeight: 700,
              letterSpacing: '0.15em',
              color: primary,
              textTransform: 'uppercase',
            }}
          >
            {status}
          </span>
        </div>
      </div>

      {/* ── Keyframe Animations (Pure Flat 2D Spin & Pulse) ── */}
      <style>{`
        @keyframes spinCW {
          from { transform: rotate(0deg); }
          to   { transform: rotate(360deg); }
        }

        @keyframes spinCCW {
          from { transform: rotate(360deg); }
          to   { transform: rotate(0deg); }
        }

        @keyframes novaCorePulse {
          0%, 100% {
            transform: scale(1);
            filter: drop-shadow(0 0 15px ${coreGlow});
          }
          50% {
            transform: scale(1.04);
            filter: drop-shadow(0 0 28px ${coreGlow});
          }
        }

        @keyframes novaDotGlow {
          0%, 100% { opacity: 0.4; }
          50%      { opacity: 1; }
        }

        .nova-spin-cw-fast {
          animation: spinCW 9s linear infinite;
        }

        .nova-spin-ccw-fast {
          animation: spinCCW 11s linear infinite;
        }

        .nova-spin-ccw-med {
          animation: spinCCW 16s linear infinite;
        }

        .nova-spin-cw-slow {
          animation: spinCW 26s linear infinite;
        }

        .nova-spin-ccw-slow {
          animation: spinCCW 44s linear infinite;
        }

        @media (prefers-reduced-motion: reduce) {
          .nova-spin-cw-fast,
          .nova-spin-ccw-fast,
          .nova-spin-ccw-med,
          .nova-spin-cw-slow,
          .nova-spin-ccw-slow {
            animation-duration: 180s !important;
          }
        }
      `}</style>
    </div>
  );
}
