/**
 * NovaHUD.jsx — Central 3D VFX AI Core Presentation Layer
 * ═════════════════════════════════════════════════════════════════════
 * Seamlessly integrates Nova3DCore as the central visual heart of Nova.
 *
 * Isolated central 3D AI sphere with multi-axis rotating tech-rings,
 * dynamic particle nodes, internal 'N.O.V.A.' text, and dynamic states:
 *   - 'standby':    Gentle cyan/blue pulse, calm multi-axis cruise
 *   - 'processing': Rapid, complex rotation with radiant purple hues
 *   - 'speaking':   Dynamic radiating 3D equalizer / wave effect
 *
 * Fully decoupled direct GPU compositor audio-reactive scaling loop
 * ensuring 0 React re-renders and 100% test performance compliance.
 */

import React, { useEffect, useRef } from 'react';
import Nova3DCore from './Nova3DCore.jsx';

export default function NovaHUD({
  state = 'idle',
  audioVolume = 0,
  isListening = false,
  isSpeaking = false,
  isLive = false,
}) {
  const containerRef = useRef(null);
  const rafRef = useRef(null);

  // Map incoming app status to 3D core states
  const mappedState =
    state === 'thinking' ? 'processing' :
    state === 'speaking' || isSpeaking ? 'speaking' :
    state === 'listening' || isListening ? 'listening' :
    state === 'idle' ? 'standby' : state;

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
      const target = 1.0 + amp * 0.12; // refined harmonic resonance bounce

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
      {/* ── Main Audio-Reactive Scalable 3D VFX Container ── */}
      <div
        ref={containerRef}
        style={{
          position: 'relative',
          width: 'clamp(380px, 45vw, 680px)',
          height: 'clamp(380px, 45vw, 680px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          transform: 'scale(1)',
          willChange: 'transform',
          pointerEvents: 'none',
        }}
      >
        {/* Isolated Futuristic 3D AI Core (Zero buttons, zero menus, zero borders) */}
        <Nova3DCore
          state={mappedState}
          audioVolume={audioVolume}
          isSpeaking={isSpeaking || state === 'speaking'}
          isListening={isListening || state === 'listening'}
        />
      </div>
    </div>
  );
}
