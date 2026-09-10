/**
 * NovaHUD.jsx — Nova Core Orb Animation (Canvas 2D v5.0)
 * =========================================================
 * Pure Canvas 2D — no WebGL / Three.js blob issues.
 * Matches reference video: rings, particles, glowing nucleus.
 */

import React, { useRef, useEffect, useMemo } from 'react';

const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

const STATE_COLORS = {
  idle:       { r: 0,   g: 220, b: 255, rim: [0, 100, 255] },
  listening:  { r: 20,  g: 255, b: 220, rim: [0, 160, 255] },
  thinking:   { r: 160, g: 60,  b: 255, rim: [100, 20, 255] },
  processing: { r: 170, g: 55,  b: 255, rim: [110, 20, 255] },
  searching:  { r: 100, g: 90,  b: 255, rim: [50, 50, 220] },
  acting:     { r: 220, g: 50,  b: 240, rim: [140, 20, 210] },
  speaking:   { r: 0,   g: 230, b: 255, rim: [30, 120, 255] },
  live:       { r: 20,  g: 255, b: 200, rim: [0, 180, 240] },
  waking:     { r: 255, g: 190, b: 30,  rim: [255, 120, 0] },
  success:    { r: 25,  g: 255, b: 160, rim: [0, 200, 180] },
  error:      { r: 255, g: 45,  b: 85,  rim: [255, 10, 60] },
};

const STATE_PARAMS = {
  idle:       { energy: 0.55, ringSpd: 1.0,  ptclSpd: 0.7,  waveAmp: 0.03, spikeInt: 0.0, breathe: 1 },
  listening:  { energy: 0.75, ringSpd: 1.5,  ptclSpd: 1.1,  waveAmp: 0.10, spikeInt: 0.1, breathe: 1 },
  thinking:   { energy: 1.0,  ringSpd: 3.0,  ptclSpd: 2.5,  waveAmp: 0.20, spikeInt: 0.9, breathe: 0 },
  processing: { energy: 1.0,  ringSpd: 3.0,  ptclSpd: 2.5,  waveAmp: 0.20, spikeInt: 0.9, breathe: 0 },
  searching:  { energy: 0.90, ringSpd: 3.2,  ptclSpd: 2.2,  waveAmp: 0.15, spikeInt: 0.6, breathe: 0 },
  acting:     { energy: 0.95, ringSpd: 2.8,  ptclSpd: 2.4,  waveAmp: 0.18, spikeInt: 0.8, breathe: 0 },
  speaking:   { energy: 0.85, ringSpd: 2.0,  ptclSpd: 1.8,  waveAmp: 0.35, spikeInt: 0.4, breathe: 0 },
  live:       { energy: 0.78, ringSpd: 1.8,  ptclSpd: 1.5,  waveAmp: 0.12, spikeInt: 0.2, breathe: 1 },
  waking:     { energy: 0.92, ringSpd: 3.2,  ptclSpd: 2.6,  waveAmp: 0.14, spikeInt: 0.5, breathe: 0 },
  success:    { energy: 0.82, ringSpd: 1.8,  ptclSpd: 1.4,  waveAmp: 0.10, spikeInt: 0.3, breathe: 1 },
  error:      { energy: 0.60, ringSpd: 0.4,  ptclSpd: 0.6,  waveAmp: 0.05, spikeInt: 0.9, breathe: 0 },
};

const STATUS_LABELS = {
  idle: 'STANDBY', listening: 'LISTENING', thinking: 'PROCESSING',
  processing: 'PROCESSING', searching: 'SEARCHING', acting: 'EXECUTING',
  speaking: 'SPEAKING', live: 'LIVE', waking: 'WAKING',
  success: 'CONFIRMED', error: 'ALERT',
};

export default function NovaHUD({
  state        = 'idle',
  novaState,          // alias for state — used by WakeOverlay
  audioVolume  = 0,
  mouthValue,         // alias for audioVolume — used by WakeOverlay
  isListening  = false,
  isSpeaking   = false,
  isLive       = false,
  buildStage   = 8,   // 0-8: staged build-up for wake overlay. 8 = fully visible (default)
  compactMode  = false, // true: hide N.O.V.A. text + status label (overlay has own voice layer)
}) {
  // Support both state/novaState and audioVolume/mouthValue aliases
  const resolvedState      = novaState || state;
  const resolvedAudioVol   = (typeof mouthValue === 'number') ? mouthValue : audioVolume;
  const canvasRef = useRef(null);
  const containerRef = useRef(null);
  const stateRef = useRef(state);

  useEffect(() => { stateRef.current = resolvedState; }, [resolvedState]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const SIZE = 560;
    const CX = SIZE / 2;
    const CY = SIZE / 2;
    const DPR = Math.min(window.devicePixelRatio || 1, 2);

    canvas.width  = SIZE * DPR;
    canvas.height = SIZE * DPR;
    canvas.style.width  = SIZE + 'px';
    canvas.style.height = SIZE + 'px';

    const ctx = canvas.getContext('2d');
    ctx.scale(DPR, DPR);

    // Ring definitions
    // r=radius, ty=tilt(0=flat,1=vertical), rotY=plane angle, spd, dir, op, dashed, nodes
    const RINGS = [
      { r: 185, ty: 0.22, rotY: 0.00, spd: 0.36, dir:  1, op: 0.85, dashed: false, nodes: 8 },
      { r: 215, ty: 0.22, rotY: 0.30, spd: 0.18, dir: -1, op: 0.50, dashed: true,  nodes: 0 },
      { r: 175, ty: 0.72, rotY: 0.52, spd: 0.44, dir: -1, op: 0.70, dashed: false, nodes: 6 },
      { r: 180, ty: 0.68, rotY: 2.10, spd: 0.32, dir:  1, op: 0.65, dashed: false, nodes: 6 },
      { r: 162, ty: 0.95, rotY: 1.57, spd: 0.24, dir: -1, op: 0.45, dashed: true,  nodes: 0 },
      { r: 245, ty: 0.12, rotY: 0.00, spd: 0.08, dir:  1, op: 0.35, dashed: true,  nodes: 0 },
    ];

    const ringNodes = RINGS.map(ring => {
      if (!ring.nodes) return [];
      return Array.from({ length: ring.nodes }, (_, i) => ({
        angle: (i / ring.nodes) * Math.PI * 2,
        speed: ring.spd * 1.2 * ring.dir,
        phase: Math.random() * Math.PI * 2,
      }));
    });

    const PARTICLES = Array.from({ length: 160 }, () => ({
      angle:    Math.random() * Math.PI * 2,
      r:        130 + Math.random() * 160,
      speed:    (0.15 + Math.random() * 0.35) * (Math.random() > 0.5 ? 1 : -1),
      phase:    Math.random() * Math.PI * 2,
      phaseSpd: 0.01 + Math.random() * 0.02,
      size:     0.8 + Math.random() * 2.2,
      opacity:  0.15 + Math.random() * 0.5,
      elev:     (Math.random() - 0.5) * 0.6,
    }));

    const SPIKES = Array.from({ length: 24 }, (_, i) => ({
      angle:   (i / 24) * Math.PI * 2,
      speed:   1.5 + Math.random() * 2.0,
      baseLen: 15 + Math.random() * 20,
      phase:   Math.random() * Math.PI * 2,
    }));

    let time = 0;
    let smoothAudio = 0;
    let curEnergy = 0.55,  tgtEnergy = 0.55;
    let curRingSpd = 1.0,  tgtRingSpd = 1.0;
    let curPtclSpd = 0.7,  tgtPtclSpd = 0.7;
    let curWaveAmp = 0.03, tgtWaveAmp = 0.03;
    let curSpikeInt = 0.0, tgtSpikeInt = 0.0;
    let curR = 0,    curG = 220, curB = 255;
    let tgtR = 0,    tgtG = 220, tgtB = 255;
    let curRimR = 0, curRimG = 100, curRimB = 255;
    let tgtRimR = 0, tgtRimG = 100, tgtRimB = 255;
    const TL = 0.04;

    const ringAngles = RINGS.map(() => Math.random() * Math.PI * 2);

    let animId = null;
    let isAlive = true;

    function tick() {
      if (!isAlive) return;
      time += 1 / 60;

      const nova   = stateRef.current || 'idle';
      const params = STATE_PARAMS[nova] || STATE_PARAMS.idle;
      const colors = STATE_COLORS[nova] || STATE_COLORS.idle;

      tgtEnergy   = params.energy;
      tgtRingSpd  = params.ringSpd;
      tgtPtclSpd  = params.ptclSpd;
      tgtWaveAmp  = params.waveAmp;
      tgtSpikeInt = params.spikeInt;
      tgtR = colors.r; tgtG = colors.g; tgtB = colors.b;
      tgtRimR = colors.rim[0]; tgtRimG = colors.rim[1]; tgtRimB = colors.rim[2];

      curEnergy   = lerp(curEnergy,   tgtEnergy,   TL);
      curRingSpd  = lerp(curRingSpd,  tgtRingSpd,  TL * 0.6);
      curPtclSpd  = lerp(curPtclSpd,  tgtPtclSpd,  TL * 0.6);
      curWaveAmp  = lerp(curWaveAmp,  tgtWaveAmp,  TL);
      curSpikeInt = lerp(curSpikeInt, tgtSpikeInt, TL * 1.8);
      curR   = lerp(curR,   tgtR,   TL);
      curG   = lerp(curG,   tgtG,   TL);
      curB   = lerp(curB,   tgtB,   TL);
      curRimR = lerp(curRimR, tgtRimR, TL);
      curRimG = lerp(curRimG, tgtRimG, TL);
      curRimB = lerp(curRimB, tgtRimB, TL);

      const rawAud = typeof window.__novaMouth === 'number' ? window.__novaMouth : 0;
      smoothAudio = lerp(smoothAudio, clamp(rawAud, 0, 1), 0.18);
      const audioBoost = 1.0 + smoothAudio * 0.5;

      const breathe = params.breathe
        ? Math.sin(time * 1.9) * 0.018 + Math.sin(time * 3.2) * 0.007
        : 0;
      const energy = clamp(curEnergy * audioBoost + breathe, 0, 1.3);

      RINGS.forEach((ring, i) => {
        ringAngles[i] += (ring.spd * ring.dir * curRingSpd) / 60;
      });

      const cR = Math.round(curR), cG = Math.round(curG), cB = Math.round(curB);
      const rR = Math.round(curRimR), rG = Math.round(curRimG), rB = Math.round(curRimB);
      const coreColor = 'rgb(' + cR + ',' + cG + ',' + cB + ')';

      if (containerRef.current) {
        const sc = 1.0 + smoothAudio * 0.04 + (params.breathe ? Math.sin(time * 2.1) * 0.008 : 0);
        containerRef.current.style.transform = 'scale(' + sc + ')';
      }

      ctx.clearRect(0, 0, SIZE, SIZE);

      // L1: Background ambient glow
      const bgGrad = ctx.createRadialGradient(CX, CY, 0, CX, CY, 260);
      bgGrad.addColorStop(0,   'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.04 * energy) + ')');
      bgGrad.addColorStop(0.5, 'rgba(' + rR + ',' + rG + ',' + rB + ',' + (0.02 * energy) + ')');
      bgGrad.addColorStop(1,   'rgba(0,0,0,0)');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, SIZE, SIZE);

      // L2: Ambient particles
      PARTICLES.forEach(p => {
        p.angle += (p.speed * curPtclSpd) / 60;
        p.phase += p.phaseSpd;
        const pr = p.r + Math.sin(p.phase) * 12 + curSpikeInt * 20;
        const cosEl = Math.cos(p.elev);
        const sinEl = Math.sin(p.elev);
        const px = CX + Math.cos(p.angle) * pr * cosEl;
        const py = CY + Math.sin(p.angle) * pr * cosEl * 0.65 + sinEl * pr * 0.3;
        const pOp = p.opacity * energy * (0.5 + 0.5 * Math.abs(Math.sin(p.phase)));
        if (pOp < 0.01) return;
        ctx.save();
        ctx.globalAlpha = pOp;
        ctx.fillStyle = coreColor;
        ctx.shadowBlur = p.size * 4;
        ctx.shadowColor = coreColor;
        ctx.beginPath();
        ctx.arc(px, py, p.size, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      });

      // L3-L7: Orbital Rings with perspective tilt
      RINGS.forEach((ring, ri) => {
        const baseOp = ring.op * energy;
        if (baseOp < 0.02) return;
        const ringAlpha = clamp(baseOp * (0.6 + 0.4 * Math.sin(time * 0.7 + ri * 0.8)), 0, 1);
        const lineW = ri === 0 ? 1.5 : ri === 5 ? 1.0 : 1.2;
        const rx = ring.r;
        const ry = ring.r * (1 - ring.ty * 0.90);

        ctx.save();
        ctx.translate(CX, CY);
        ctx.rotate(ringAngles[ri] * 0.3);

        const col = 'rgba(' + cR + ',' + cG + ',' + cB + ',' + ringAlpha + ')';

        if (ring.dashed) {
          const segs = ri === 5 ? 24 : 16;
          const segAng = (Math.PI * 2) / segs;
          const drawAng = segAng * 0.55;
          ctx.strokeStyle = col;
          ctx.lineWidth = lineW;
          ctx.shadowBlur = lineW * 4;
          ctx.shadowColor = 'rgba(' + cR + ',' + cG + ',' + cB + ',0.8)';
          for (let s = 0; s < segs; s++) {
            const sa = s * segAng;
            ctx.beginPath();
            ctx.ellipse(0, 0, rx, ry, 0, sa, sa + drawAng);
            ctx.stroke();
          }
        } else {
          ctx.strokeStyle = col;
          ctx.lineWidth = lineW;
          ctx.shadowBlur = lineW * 5;
          ctx.shadowColor = 'rgba(' + cR + ',' + cG + ',' + cB + ',0.9)';
          ctx.beginPath();
          ctx.ellipse(0, 0, rx, ry, 0, 0, Math.PI * 2);
          ctx.stroke();
        }

        // Orbiting nodes
        ringNodes[ri].forEach(nd => {
          nd.angle += (nd.speed * curRingSpd) / 60;
          const nx = Math.cos(nd.angle) * rx;
          const ny = Math.sin(nd.angle) * ry;
          const nOp = clamp((0.6 + 0.4 * Math.sin(time * 2.8 + nd.phase)) * energy, 0, 1);
          ctx.save();
          ctx.globalAlpha = nOp;
          ctx.fillStyle = coreColor;
          ctx.shadowBlur = 12;
          ctx.shadowColor = coreColor;
          ctx.beginPath();
          ctx.arc(nx, ny, 3.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = '#ffffff';
          ctx.shadowBlur = 4;
          ctx.beginPath();
          ctx.arc(nx, ny, 1.2, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        });

        ctx.restore();
      });

      // L8: Audio waveform oscilloscope ring
      const WAVE_PTS = 180;
      const waveR = 190;
      const totalAmp = curWaveAmp + smoothAudio * 0.25;
      ctx.save();
      ctx.strokeStyle = 'rgba(' + cR + ',' + cG + ',' + cB + ',' + clamp(0.45 + totalAmp * 1.5, 0.25, 0.90) + ')';
      ctx.lineWidth = 1.2;
      ctx.shadowBlur = 6;
      ctx.shadowColor = coreColor;
      ctx.beginPath();
      for (let w = 0; w <= WAVE_PTS; w++) {
        const theta = (w / WAVE_PTS) * Math.PI * 2;
        const h1 = Math.sin(theta * 6  + time * 5.0) * 0.040;
        const h2 = Math.sin(theta * 14 - time * 8.0) * 0.022;
        const h3 = Math.sin(theta * 26 + time * 12)  * 0.012;
        const wr = waveR + (h1 + h2 + h3) * totalAmp * waveR;
        const wx = CX + Math.cos(theta) * wr;
        const wy = CY + Math.sin(theta) * wr * 0.92;
        w === 0 ? ctx.moveTo(wx, wy) : ctx.lineTo(wx, wy);
      }
      ctx.closePath();
      ctx.stroke();
      ctx.restore();

      // L9: Energy burst rays (thinking/processing states)
      if (curSpikeInt > 0.02) {
        const spikeOp = clamp(curSpikeInt * 0.85 + smoothAudio * 0.4, 0, 1);
        ctx.save();
        ctx.strokeStyle = 'rgba(' + cR + ',' + cG + ',' + cB + ',' + (spikeOp * 0.7) + ')';
        ctx.lineWidth = 0.9;
        ctx.shadowBlur = 8;
        ctx.shadowColor = coreColor;
        SPIKES.forEach(sp => {
          const phOff = time * sp.speed;
          const sLen = sp.baseLen
            + 60 * Math.pow(Math.abs(Math.sin(phOff + sp.phase)), 2.5) * curSpikeInt
            + smoothAudio * 40;
          const inR = 138;
          const ang = sp.angle + time * 0.12;
          ctx.beginPath();
          ctx.moveTo(CX + Math.cos(ang) * inR, CY + Math.sin(ang) * inR * 0.90);
          ctx.lineTo(CX + Math.cos(ang) * (inR + sLen), CY + Math.sin(ang) * (inR + sLen) * 0.90);
          ctx.stroke();
        });
        ctx.restore();
      }

      // L10: Plasma sphere (rim glow only — NO blob fill)
      const sphereR = 140;
      for (let pass = 0; pass < 3; pass++) {
        const passR = sphereR + pass * 14;
        const passOp = (0.08 - pass * 0.025) * energy;
        if (passOp <= 0) continue;
        const rimGrad = ctx.createRadialGradient(CX, CY, passR * 0.75, CX, CY, passR + 8);
        rimGrad.addColorStop(0,    'rgba(' + cR + ',' + cG + ',' + cB + ',0)');
        rimGrad.addColorStop(0.75, 'rgba(' + cR + ',' + cG + ',' + cB + ',' + passOp + ')');
        rimGrad.addColorStop(1,    'rgba(' + cR + ',' + cG + ',' + cB + ',0)');
        ctx.save();
        ctx.fillStyle = rimGrad;
        ctx.beginPath();
        ctx.arc(CX, CY, passR + 8, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
      ctx.save();
      ctx.strokeStyle = 'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.55 * energy) + ')';
      ctx.lineWidth = 1.5;
      ctx.shadowBlur = 20;
      ctx.shadowColor = coreColor;
      ctx.beginPath();
      ctx.arc(CX, CY, sphereR, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      // L11: Latitude/longitude grid on sphere
      ctx.save();
      ctx.strokeStyle = 'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.28 * energy) + ')';
      ctx.lineWidth = 0.6;
      ctx.shadowBlur = 4;
      ctx.shadowColor = coreColor;
      for (let l = 1; l <= 4; l++) {
        const phi = (l / 5) * Math.PI - Math.PI / 2;
        const rAtPhi = sphereR * Math.cos(phi);
        const yAtPhi = CY + sphereR * Math.sin(phi) * 0.25;
        ctx.beginPath();
        ctx.ellipse(CX, yAtPhi, rAtPhi, rAtPhi * 0.22, 0, 0, Math.PI * 2);
        ctx.stroke();
      }
      for (let m = 0; m < 6; m++) {
        const lonA = (m / 6) * Math.PI;
        ctx.beginPath();
        ctx.ellipse(CX, CY, sphereR, sphereR * 0.25, lonA, 0, Math.PI);
        ctx.stroke();
      }
      ctx.restore();

      // L12: Inner energy shell
      const shellR = 75;
      const shellGrad = ctx.createRadialGradient(CX, CY, 0, CX, CY, shellR);
      shellGrad.addColorStop(0,   'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.04 * energy) + ')');
      shellGrad.addColorStop(0.6, 'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.07 * energy) + ')');
      shellGrad.addColorStop(1,   'rgba(' + cR + ',' + cG + ',' + cB + ',0)');
      ctx.fillStyle = shellGrad;
      ctx.beginPath();
      ctx.arc(CX, CY, shellR, 0, Math.PI * 2);
      ctx.fill();
      ctx.save();
      ctx.strokeStyle = 'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.30 * energy) + ')';
      ctx.lineWidth = 1.0;
      ctx.shadowBlur = 10;
      ctx.shadowColor = coreColor;
      ctx.beginPath();
      ctx.arc(CX, CY, shellR, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      // L13: Central nucleus — white-hot core with starburst
      const nPulse = 1.0
        + Math.sin(time * 4.8) * 0.04
        + Math.sin(time * 11.3) * 0.015
        + smoothAudio * 0.3;
      const nucleusR = 28 * nPulse * (0.85 + energy * 0.15);

      // 16-point diffraction rays
      for (let ray = 0; ray < 16; ray++) {
        const rayAngle = (ray / 16) * Math.PI * 2 + time * 0.2;
        const isMinor = ray % 2 !== 0;
        const rayLen = isMinor
          ? nucleusR * (1.5 + curSpikeInt * 0.8 + smoothAudio * 0.5)
          : nucleusR * (2.5 + curSpikeInt * 1.2 + smoothAudio * 0.8);
        const rayOp = (isMinor ? 0.20 : 0.40) * energy * (0.8 + 0.2 * Math.sin(time * 3 + ray));
        const tx = CX + Math.cos(rayAngle) * rayLen;
        const ty = CY + Math.sin(rayAngle) * rayLen;
        const rGrad = ctx.createLinearGradient(CX, CY, tx, ty);
        rGrad.addColorStop(0,   'rgba(255,255,255,' + rayOp + ')');
        rGrad.addColorStop(0.3, 'rgba(' + cR + ',' + cG + ',' + cB + ',' + (rayOp * 0.5) + ')');
        rGrad.addColorStop(1,   'rgba(' + cR + ',' + cG + ',' + cB + ',0)');
        ctx.save();
        ctx.strokeStyle = rGrad;
        ctx.lineWidth = isMinor ? 0.6 : 1.0;
        ctx.beginPath();
        ctx.moveTo(CX, CY);
        ctx.lineTo(tx, ty);
        ctx.stroke();
        ctx.restore();
      }

      // Halo glow around nucleus
      const haloGrad = ctx.createRadialGradient(CX, CY, 0, CX, CY, nucleusR * 3);
      haloGrad.addColorStop(0,   'rgba(' + cR + ',' + cG + ',' + cB + ',' + (0.25 * energy) + ')');
      haloGrad.addColorStop(0.3, 'rgba(' + rR + ',' + rG + ',' + rB + ',' + (0.12 * energy) + ')');
      haloGrad.addColorStop(1,   'rgba(0,0,0,0)');
      ctx.fillStyle = haloGrad;
      ctx.beginPath();
      ctx.arc(CX, CY, nucleusR * 3, 0, Math.PI * 2);
      ctx.fill();

      // Core sphere gradient
      const nucGrad = ctx.createRadialGradient(
        CX - nucleusR * 0.25, CY - nucleusR * 0.25, 0,
        CX, CY, nucleusR
      );
      nucGrad.addColorStop(0,   '#ffffff');
      nucGrad.addColorStop(0.3, 'rgba(' + cR + ',' + cG + ',' + cB + ',1)');
      nucGrad.addColorStop(0.7, 'rgba(' + rR + ',' + rG + ',' + rB + ',0.8)');
      nucGrad.addColorStop(1,   'rgba(0,0,0,0)');
      ctx.save();
      ctx.shadowBlur = 30;
      ctx.shadowColor = coreColor;
      ctx.fillStyle = nucGrad;
      ctx.beginPath();
      ctx.arc(CX, CY, nucleusR, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // Super-hot white pinpoint center
      const pinGrad = ctx.createRadialGradient(CX, CY, 0, CX, CY, nucleusR * 0.45);
      pinGrad.addColorStop(0,   'rgba(255,255,255,1)');
      pinGrad.addColorStop(0.5, 'rgba(255,255,255,0.8)');
      pinGrad.addColorStop(1,   'rgba(255,255,255,0)');
      ctx.save();
      ctx.shadowBlur = 20;
      ctx.shadowColor = '#ffffff';
      ctx.fillStyle = pinGrad;
      ctx.beginPath();
      ctx.arc(CX, CY, nucleusR * 0.45, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      animId = requestAnimationFrame(tick);
    }

    animId = requestAnimationFrame(tick);
    return () => {
      isAlive = false;
      if (animId) cancelAnimationFrame(animId);
    };
  }, []);

  const primaryColor = useMemo(() => {
    const c = STATE_COLORS[resolvedState] || STATE_COLORS.idle;
    return 'rgb(' + c.r + ',' + c.g + ',' + c.b + ')';
  }, [resolvedState]);

  const statusLabel = STATUS_LABELS[resolvedState] || 'STANDBY';

  // buildStage-based opacity/scale for staged build-up
  // When buildStage < 8, the whole HUD is scaled/faded proportionally
  const stageScale   = buildStage <= 0 ? 0 : Math.min(1, buildStage / 8);
  const stageOpacity = buildStage <= 0 ? 0 : Math.min(1, buildStage / 4);
  // Ring count visible at each stage (0 rings at stage 0-3, add rings as stage grows)
  const visibleRings = buildStage <= 3 ? 0 : Math.min(RINGS.length, buildStage - 3);

  return (
    <div
      id="nova-cinematic-hud-root"
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        pointerEvents: 'none',
        overflow: 'hidden',
        background: 'transparent',
      }}
    >
      <div
        ref={containerRef}
        style={{
          position: 'relative',
          width: 560,
          height: 600,
          transformOrigin: 'center center',
        }}
      >
        <canvas
          ref={canvasRef}
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width: 560,
            height: 560,
            background: 'transparent',
            display: 'block',
          }}
        />
        {/* N.O.V.A. center label — hidden in compactMode */}
        {!compactMode && (
        <div
          style={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            zIndex: 20,
            pointerEvents: 'none',
            userSelect: 'none',
          }}
        >
          <span
            style={{
              fontFamily: "'Orbitron', sans-serif",
              fontSize: '0.60rem',
              fontWeight: 900,
              letterSpacing: '0.22em',
              color: '#ffffff',
              textShadow: '0 0 6px #000000cc, 0 0 16px ' + primaryColor,
              opacity: 0.92,
            }}
          >
            N.O.V.A.
          </span>
        </div>
        )}
        {/* Status pill — hidden in compactMode */}
        {!compactMode && (
        <div
          style={{
            position: 'absolute',
            bottom: 12,
            left: '50%',
            transform: 'translateX(-50%)',
            zIndex: 20,
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            padding: '3px 12px',
            borderRadius: 10,
            background: 'rgba(2, 8, 20, 0.72)',
            border: '1px solid ' + primaryColor + '44',
            backdropFilter: 'blur(8px)',
            boxShadow: '0 0 12px ' + primaryColor + '22',
            transition: 'border-color 0.5s ease',
            pointerEvents: 'none',
          }}
        >
          <span
            style={{
              width: 4,
              height: 4,
              borderRadius: '50%',
              background: primaryColor,
              boxShadow: '0 0 6px ' + primaryColor,
              animation: 'novaDotGlow 1.4s ease-in-out infinite',
              flexShrink: 0,
              display: 'block',
            }}
          />
          <span
            style={{
              fontFamily: "'Orbitron', sans-serif",
              fontSize: '0.44rem',
              fontWeight: 700,
              letterSpacing: '0.18em',
              color: primaryColor,
              textTransform: 'uppercase',
            }}
          >
            {statusLabel}
          </span>
        </div>
        )}
      </div>
      <style>{`
        @keyframes novaDotGlow {
          0%, 100% { opacity: 0.35; }
          50%       { opacity: 1.0; }
        }
      `}</style>
    </div>
  );
}
