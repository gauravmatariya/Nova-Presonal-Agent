/**
 * NOVA Living Core — Canvas-Based Animated AI Heart
 * ═══════════════════════════════════════════════════
 * 
 * A GPU-accelerated, 60fps canvas animation that serves as the visual
 * representation of NOVA's consciousness. Reacts to AI state changes
 * with smooth transitions between idle, listening, thinking, and speaking.
 * 
 * Features:
 *   - Particle field with depth simulation
 *   - Reactive orbital rings with speed/color transitions
 *   - Core glow pulse synced to voice output
 *   - Energy tendrils during thinking state
 *   - Ripple waves during listening
 *   - Smooth color transitions between states
 *   - Audio-reactive amplitude visualization
 */

import React, { useRef, useEffect, useCallback } from 'react';

// ── State color palettes ────────────────────────────────────────
const PALETTES = {
  idle: {
    core:     [0, 229, 255],    // cyan
    glow:     [26, 108, 255],   // blue
    accent:   [139, 92, 246],   // purple
    particle: [0, 229, 255],
    ring:     [0, 229, 255],
  },
  listening: {
    core:     [16, 255, 170],   // green
    glow:     [0, 229, 255],    // cyan
    accent:   [16, 255, 170],   // green
    particle: [16, 255, 170],
    ring:     [16, 255, 170],
  },
  thinking: {
    core:     [168, 85, 247],   // violet
    glow:     [139, 92, 246],   // purple
    accent:   [99, 102, 241],   // indigo
    particle: [168, 85, 247],
    ring:     [139, 92, 246],
  },
  speaking: {
    core:     [0, 229, 255],    // cyan
    glow:     [26, 108, 255],   // blue
    accent:   [0, 229, 255],    // cyan
    particle: [0, 229, 255],
    ring:     [0, 229, 255],
  },
  live: {
    core:     [255, 100, 50],   // warm orange
    glow:     [255, 60, 100],   // rose
    accent:   [255, 140, 0],    // amber
    particle: [255, 120, 60],
    ring:     [255, 80, 80],
  },
};

// ── Easing & utilities ──────────────────────────────────────────
function lerp(a, b, t) { return a + (b - a) * t; }
function lerpColor(a, b, t) { return [lerp(a[0],b[0],t), lerp(a[1],b[1],t), lerp(a[2],b[2],t)]; }
function rgba(c, a) { return `rgba(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])},${a})`; }

// ── Particle class ──────────────────────────────────────────────
class Particle {
  constructor(cx, cy, radius) {
    this.reset(cx, cy, radius);
  }
  reset(cx, cy, radius) {
    this.cx = cx;
    this.cy = cy;
    this.angle = Math.random() * Math.PI * 2;
    this.radius = radius * (0.5 + Math.random() * 0.8);
    this.speed = 0.002 + Math.random() * 0.008;
    this.size = 1 + Math.random() * 2.5;
    this.opacity = 0.2 + Math.random() * 0.6;
    this.depth = 0.3 + Math.random() * 0.7; // parallax depth
    this.pulsePhase = Math.random() * Math.PI * 2;
    this.pulseSpeed = 0.02 + Math.random() * 0.03;
    this.drift = (Math.random() - 0.5) * 0.3;
  }
  update(state, time, amplitude) {
    const speedMult = state === 'thinking' ? 3 : state === 'speaking' ? 2 : state === 'listening' ? 1.5 : 1;
    this.angle += this.speed * speedMult;
    this.pulsePhase += this.pulseSpeed;

    // Voice reactive — expand on amplitude
    const ampBoost = state === 'speaking' ? amplitude * 20 : 0;
    const r = this.radius + ampBoost + Math.sin(this.pulsePhase) * 3;

    this.x = this.cx + Math.cos(this.angle) * r * this.depth;
    this.y = this.cy + Math.sin(this.angle) * r * this.depth;
    this.currentOpacity = this.opacity * (0.5 + 0.5 * Math.sin(this.pulsePhase));
  }
  draw(ctx, color) {
    const s = this.size * (0.7 + 0.3 * Math.sin(this.pulsePhase));
    ctx.beginPath();
    ctx.arc(this.x, this.y, s, 0, Math.PI * 2);
    ctx.fillStyle = rgba(color, this.currentOpacity);
    ctx.fill();
    // Glow
    if (s > 1.5) {
      ctx.beginPath();
      ctx.arc(this.x, this.y, s * 3, 0, Math.PI * 2);
      ctx.fillStyle = rgba(color, this.currentOpacity * 0.15);
      ctx.fill();
    }
  }
}

// ── Energy Tendril (thinking state) ─────────────────────────────
class Tendril {
  constructor(cx, cy, coreRadius) {
    this.cx = cx;
    this.cy = cy;
    this.coreRadius = coreRadius;
    this.angle = Math.random() * Math.PI * 2;
    this.length = coreRadius * (0.5 + Math.random() * 0.8);
    this.speed = 0.01 + Math.random() * 0.02;
    this.phase = Math.random() * Math.PI * 2;
    this.width = 1 + Math.random() * 1.5;
    this.segments = 12 + Math.floor(Math.random() * 8);
  }
  update() {
    this.angle += this.speed;
    this.phase += 0.05;
  }
  draw(ctx, color) {
    ctx.beginPath();
    ctx.strokeStyle = rgba(color, 0.4);
    ctx.lineWidth = this.width;
    ctx.lineCap = 'round';
    const startX = this.cx + Math.cos(this.angle) * this.coreRadius * 0.5;
    const startY = this.cy + Math.sin(this.angle) * this.coreRadius * 0.5;
    ctx.moveTo(startX, startY);
    for (let i = 1; i <= this.segments; i++) {
      const t = i / this.segments;
      const r = this.coreRadius * 0.5 + this.length * t;
      const wobble = Math.sin(this.phase + t * 6) * 8 * t;
      const x = this.cx + Math.cos(this.angle + wobble * 0.02) * r + wobble;
      const y = this.cy + Math.sin(this.angle + wobble * 0.02) * r;
      ctx.lineTo(x, y);
    }
    ctx.globalAlpha = 0.6;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }
}

// ── Main Component ──────────────────────────────────────────────
export default function NovaCore({ state = 'idle', audioAmplitude = 0, size = 280, liveMode = false, onClick }) {
  const canvasRef = useRef(null);
  const stateRef = useRef(state);
  const ampRef = useRef(audioAmplitude);
  const animRef = useRef(null);
  const dataRef = useRef(null);

  // Keep refs in sync
  useEffect(() => { stateRef.current = state; }, [state]);
  useEffect(() => { ampRef.current = audioAmplitude; }, [audioAmplitude]);

  const initData = useCallback((canvas) => {
    const dpr = window.devicePixelRatio || 1;
    const w = size;
    const h = size;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = `${w}px`;
    canvas.style.height = `${h}px`;
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);

    const cx = w / 2;
    const cy = h / 2;
    const coreRadius = w * 0.14;
    const maxOrbit = w * 0.42;

    // Create particles
    const particles = [];
    for (let i = 0; i < 80; i++) {
      particles.push(new Particle(cx, cy, maxOrbit));
    }

    // Create tendrils (for thinking)
    const tendrils = [];
    for (let i = 0; i < 8; i++) {
      tendrils.push(new Tendril(cx, cy, coreRadius));
    }

    // Orbital rings
    const rings = [
      { radius: coreRadius * 1.6, width: 1.2, speed: 0.008, dashLen: 4, gapLen: 8, rotation: 0, direction: 1 },
      { radius: coreRadius * 2.2, width: 0.8, speed: 0.005, dashLen: 0, gapLen: 0, rotation: 0, direction: -1 },
      { radius: coreRadius * 2.9, width: 0.6, speed: 0.003, dashLen: 6, gapLen: 12, rotation: 0, direction: 1 },
    ];

    // Ring dots — small orbs orbiting on the rings
    const ringDots = [
      { ringIdx: 0, angle: 0, speed: 0.015, size: 4, phase: 0 },
      { ringIdx: 0, angle: Math.PI, speed: 0.015, size: 3, phase: Math.PI },
      { ringIdx: 1, angle: Math.PI * 0.5, speed: 0.01, size: 5, phase: 0 },
      { ringIdx: 1, angle: Math.PI * 1.2, speed: 0.01, size: 3, phase: 2 },
      { ringIdx: 2, angle: Math.PI * 0.3, speed: 0.006, size: 3, phase: 1 },
      { ringIdx: 2, angle: Math.PI * 1.7, speed: 0.006, size: 4, phase: 3 },
    ];

    // Ripple rings (for listening state)
    const ripples = [];

    return {
      ctx, w, h, cx, cy, coreRadius, maxOrbit,
      particles, tendrils, rings, ringDots, ripples,
      transitionProgress: 0,
      currentPalette: { ...PALETTES.idle },
      targetPalette: { ...PALETTES.idle },
      prevState: 'idle',
      time: 0,
      coreScale: 1,
      coreTargetScale: 1,
    };
  }, [size]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const data = initData(canvas);
    dataRef.current = data;

    function animate() {
      const d = data;
      const { ctx, w, h, cx, cy, coreRadius } = d;
      const currentState = stateRef.current;
      const amplitude = ampRef.current;
      d.time += 1;

      // ── State transition smoothing ──────────────────────────
      if (currentState !== d.prevState) {
        d.prevState = currentState;
        d.targetPalette = { ...PALETTES[currentState] || PALETTES.idle };
        d.transitionProgress = 0;

        // Scale targets per state
        d.coreTargetScale = currentState === 'speaking' ? 1.12 :
                            currentState === 'listening' ? 1.08 :
                            currentState === 'thinking' ? 1.0 : 1.0;
      }

      // Smooth palette transition
      d.transitionProgress = Math.min(1, d.transitionProgress + 0.025);
      const t = d.transitionProgress;
      const cp = {}; // current palette (interpolated)
      for (const key of Object.keys(d.targetPalette)) {
        cp[key] = lerpColor(
          d.currentPalette[key] || d.targetPalette[key],
          d.targetPalette[key],
          t
        );
      }
      if (t >= 1) {
        d.currentPalette = { ...d.targetPalette };
      }

      // Core scale lerp
      const breathe = currentState === 'idle' ? Math.sin(d.time * 0.02) * 0.03 : 0;
      const speakPulse = currentState === 'speaking' ? Math.sin(d.time * 0.15) * 0.06 * (0.5 + amplitude) : 0;
      const listenPulse = currentState === 'listening' ? Math.sin(d.time * 0.08) * 0.04 : 0;
      const thinkPulse = currentState === 'thinking' ? Math.sin(d.time * 0.06) * 0.025 : 0;
      d.coreScale = lerp(d.coreScale, d.coreTargetScale + breathe + speakPulse + listenPulse + thinkPulse, 0.08);

      // ── Clear ──────────────────────────────────────────────
      ctx.clearRect(0, 0, w, h);

      // ── Background radial gradient ─────────────────────────
      const bgGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, w * 0.48);
      bgGrad.addColorStop(0, rgba(cp.glow, 0.06));
      bgGrad.addColorStop(0.5, rgba(cp.glow, 0.02));
      bgGrad.addColorStop(1, 'transparent');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, w, h);

      // ── Ripples (listening) ────────────────────────────────
      if (currentState === 'listening' && d.time % 30 === 0) {
        d.ripples.push({ radius: coreRadius, opacity: 0.6, speed: 1.5 });
      }
      for (let i = d.ripples.length - 1; i >= 0; i--) {
        const rp = d.ripples[i];
        rp.radius += rp.speed;
        rp.opacity -= 0.008;
        if (rp.opacity <= 0) { d.ripples.splice(i, 1); continue; }
        ctx.beginPath();
        ctx.arc(cx, cy, rp.radius, 0, Math.PI * 2);
        ctx.strokeStyle = rgba(cp.core, rp.opacity * 0.5);
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }

      // ── Particles ──────────────────────────────────────────
      for (const p of d.particles) {
        p.update(currentState, d.time, amplitude);
        p.draw(ctx, cp.particle);
      }

      // ── Energy tendrils (thinking only) ────────────────────
      if (currentState === 'thinking') {
        for (const tendril of d.tendrils) {
          tendril.update();
          tendril.draw(ctx, cp.accent);
        }
      }

      // ── Orbital rings ──────────────────────────────────────
      const ringSpeedMult = currentState === 'speaking' ? 3 :
                            currentState === 'thinking' ? 2.5 :
                            currentState === 'listening' ? 1.8 : 1;

      for (const ring of d.rings) {
        ring.rotation += ring.speed * ring.direction * ringSpeedMult;
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(ring.rotation);

        ctx.beginPath();
        ctx.arc(0, 0, ring.radius, 0, Math.PI * 2);
        ctx.strokeStyle = rgba(cp.ring, 0.18);
        ctx.lineWidth = ring.width;
        if (ring.dashLen > 0) {
          ctx.setLineDash([ring.dashLen, ring.gapLen]);
        }
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }

      // ── Ring dots ──────────────────────────────────────────
      for (const dot of d.ringDots) {
        const ring = d.rings[dot.ringIdx];
        dot.angle += dot.speed * ring.direction * ringSpeedMult;
        dot.phase += 0.03;
        const dotX = cx + Math.cos(dot.angle + ring.rotation) * ring.radius;
        const dotY = cy + Math.sin(dot.angle + ring.rotation) * ring.radius;
        const dotOpacity = 0.5 + 0.5 * Math.sin(dot.phase);
        const dotSize = dot.size * (0.8 + 0.2 * Math.sin(dot.phase));

        // Outer glow
        ctx.beginPath();
        ctx.arc(dotX, dotY, dotSize * 3, 0, Math.PI * 2);
        ctx.fillStyle = rgba(cp.ring, dotOpacity * 0.15);
        ctx.fill();

        // Dot itself
        ctx.beginPath();
        ctx.arc(dotX, dotY, dotSize, 0, Math.PI * 2);
        ctx.fillStyle = rgba(cp.ring, dotOpacity * 0.9);
        ctx.fill();
      }

      // ── Core outer glow ────────────────────────────────────
      const glowIntensity = currentState === 'speaking' ? 0.35 + amplitude * 0.3 :
                            currentState === 'thinking' ? 0.25 + Math.sin(d.time * 0.05) * 0.1 :
                            currentState === 'listening' ? 0.3 :
                            0.15 + Math.sin(d.time * 0.02) * 0.05;

      // Large diffuse glow
      const outerGlow = ctx.createRadialGradient(cx, cy, coreRadius * d.coreScale * 0.5, cx, cy, coreRadius * d.coreScale * 2.5);
      outerGlow.addColorStop(0, rgba(cp.core, glowIntensity));
      outerGlow.addColorStop(0.4, rgba(cp.glow, glowIntensity * 0.5));
      outerGlow.addColorStop(1, 'transparent');
      ctx.fillStyle = outerGlow;
      ctx.beginPath();
      ctx.arc(cx, cy, coreRadius * d.coreScale * 2.5, 0, Math.PI * 2);
      ctx.fill();

      // ── Core sphere ────────────────────────────────────────
      const r = coreRadius * d.coreScale;

      // Main gradient
      const coreGrad = ctx.createRadialGradient(
        cx - r * 0.2, cy - r * 0.25, r * 0.05,
        cx, cy, r
      );
      coreGrad.addColorStop(0, rgba([255, 255, 255], 0.35));
      coreGrad.addColorStop(0.2, rgba(cp.core, 0.85));
      coreGrad.addColorStop(0.5, rgba(cp.glow, 0.7));
      coreGrad.addColorStop(0.8, rgba(cp.accent, 0.6));
      coreGrad.addColorStop(1, rgba(cp.accent, 0.3));

      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = coreGrad;
      ctx.fill();

      // Inner highlight (glass effect)
      const highlight = ctx.createRadialGradient(
        cx - r * 0.3, cy - r * 0.3, 0,
        cx - r * 0.1, cy - r * 0.1, r * 0.6
      );
      highlight.addColorStop(0, 'rgba(255,255,255,0.3)');
      highlight.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = highlight;
      ctx.fill();

      // Core border ring
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(cp.core, 0.5);
      ctx.lineWidth = 1.5;
      ctx.stroke();

      // ── Central icon (hexagon + circle) ────────────────────
      const iconSize = r * 0.45;
      ctx.save();
      ctx.translate(cx, cy);

      // Hexagon
      ctx.beginPath();
      for (let i = 0; i < 6; i++) {
        const a = (Math.PI / 3) * i - Math.PI / 6;
        const hx = Math.cos(a) * iconSize;
        const hy = Math.sin(a) * iconSize;
        if (i === 0) ctx.moveTo(hx, hy);
        else ctx.lineTo(hx, hy);
      }
      ctx.closePath();
      ctx.strokeStyle = 'rgba(255,255,255,0.85)';
      ctx.lineWidth = 1.2;
      ctx.fillStyle = rgba(cp.core, 0.12);
      ctx.fill();
      ctx.stroke();

      // Center dot
      ctx.beginPath();
      ctx.arc(0, 0, iconSize * 0.25, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(255,255,255,0.95)';
      ctx.fill();

      // Radial lines from center
      for (let i = 0; i < 6; i++) {
        const a = (Math.PI / 3) * i;
        ctx.beginPath();
        ctx.moveTo(Math.cos(a) * iconSize * 0.35, Math.sin(a) * iconSize * 0.35);
        ctx.lineTo(Math.cos(a) * iconSize * 0.65, Math.sin(a) * iconSize * 0.65);
        ctx.strokeStyle = 'rgba(255,255,255,0.5)';
        ctx.lineWidth = 0.8;
        ctx.stroke();
      }
      ctx.restore();

      // ── Voice amplitude bars (speaking state) ──────────────
      if (currentState === 'speaking' && amplitude > 0.01) {
        const barCount = 16;
        for (let i = 0; i < barCount; i++) {
          const a = (Math.PI * 2 / barCount) * i;
          const barLen = 4 + amplitude * 20 * (0.5 + 0.5 * Math.sin(d.time * 0.2 + i));
          const startR = r + 4;
          const endR = startR + barLen;
          ctx.beginPath();
          ctx.moveTo(cx + Math.cos(a) * startR, cy + Math.sin(a) * startR);
          ctx.lineTo(cx + Math.cos(a) * endR, cy + Math.sin(a) * endR);
          ctx.strokeStyle = rgba(cp.core, 0.5 + amplitude * 0.3);
          ctx.lineWidth = 2;
          ctx.lineCap = 'round';
          ctx.stroke();
        }
      }

      // ── Live mode outer glow ring ────────────────────────
      if (stateRef.current === 'live' || (liveMode && currentState === 'idle')) {
        const pulseR = r + 12 + Math.sin(d.time * 0.06) * 6;
        const pulseOp = 0.25 + Math.sin(d.time * 0.04) * 0.15;
        ctx.beginPath();
        ctx.arc(cx, cy, pulseR, 0, Math.PI * 2);
        ctx.strokeStyle = rgba(cp.core, pulseOp);
        ctx.lineWidth = 2.5;
        ctx.stroke();

        const pulseR2 = r + 22 + Math.sin(d.time * 0.03 + 1) * 8;
        ctx.beginPath();
        ctx.arc(cx, cy, pulseR2, 0, Math.PI * 2);
        ctx.strokeStyle = rgba(cp.glow, pulseOp * 0.5);
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }

      // ── Wave rings (outward pulses) ────────────────────────
      const waveInterval = currentState === 'speaking' ? 40 :
                           currentState === 'listening' ? 60 :
                           currentState === 'thinking' ? 50 : 90;
      if (d.time % waveInterval === 0) {
        d.ripples.push({ radius: r + 2, opacity: 0.4, speed: currentState === 'speaking' ? 2 : 1 });
      }

      animRef.current = requestAnimationFrame(animate);
    }

    animRef.current = requestAnimationFrame(animate);

    return () => {
      if (animRef.current) cancelAnimationFrame(animRef.current);
    };
  }, [initData]);

  // ── State label ────────────────────────────────────────────────
  const effectiveState = liveMode && state === 'idle' ? 'live' : state;
  const palette = PALETTES[effectiveState] || PALETTES.idle;
  const labelColor = rgba(palette.core, 1);
  const dotGlow = rgba(palette.core, 0.8);

  // Override palette target in ref when liveMode changes
  useEffect(() => {
    if (dataRef.current && liveMode && stateRef.current === 'idle') {
      dataRef.current.targetPalette = { ...PALETTES.live };
      dataRef.current.transitionProgress = 0;
    }
  }, [liveMode]);

  const displayLabel = liveMode
    ? (state === 'idle' ? 'LIVE MODE' : state === 'listening' ? 'LISTENING' : state === 'thinking' ? 'THINKING' : state === 'speaking' ? 'SPEAKING' : state.toUpperCase())
    : state.toUpperCase();

  return (
    <div
      onClick={onClick}
      title={liveMode ? 'Click to exit Live Mode' : 'Click to enter Live Conversation Mode'}
      style={{
        position: 'relative', width: size, height: size + 40,
        display: 'flex', flexDirection: 'column', alignItems: 'center',
        justifyContent: 'flex-start', flexShrink: 0,
        cursor: 'pointer',
        userSelect: 'none',
      }}
    >
      <canvas
        ref={canvasRef}
        style={{ width: size, height: size, display: 'block' }}
      />
      {/* Status label below */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 6 }}>
        <div style={{
          width: 7, height: 7, borderRadius: '50%',
          background: labelColor,
          boxShadow: `0 0 8px 2px ${dotGlow}`,
          animation: liveMode ? 'blink 1.2s ease-in-out infinite' : 'blink 2.2s ease-in-out infinite',
          transition: 'all 0.5s ease',
        }} />
        <span className="font-display" style={{
          color: labelColor,
          fontSize: 9,
          letterSpacing: '0.25em',
          transition: 'color 0.5s ease',
        }}>
          {displayLabel}
        </span>
      </div>
      {!liveMode && (
        <span className="font-display" style={{
          color: 'rgba(255,255,255,0.25)',
          fontSize: 8,
          letterSpacing: '0.15em',
          marginTop: 2,
        }}>
          CLICK FOR LIVE MODE
        </span>
      )}
    </div>
  );
}
