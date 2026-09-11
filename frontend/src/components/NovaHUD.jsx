/**
 * NovaHUD.jsx — Nova 3D Quantum Reactor VFX Engine (Three.js WebGL)
 * ═════════════════════════════════════════════════════════════════════
 * 100% PROCEDURAL 3D GPU ANIMATION — ZERO STATIC IMAGES
 *
 * Cinematic VFX Architecture:
 *   1. Volumetric Simplex Plasma Core (Custom GLSL Vertex + Fragment Shaders)
 *   2. Procedural 3D Electrical Lightning Arcs across Dimensional Shells
 *   3. 4-Axis Gyroscope Kinetic Energy Rings with True 3D Perspective Depth
 *   4. 1,200+ Particle Accretion Storm & Harmonic Sonic Waves
 *   5. Real-Time Audio Reactivity (Microphone Voice + Nova TTS Amplitude)
 *   6. Distinct High-Level VFX for All 3 Primary Modes:
 *      - Mode 1: LISTENING (Electric Cyan & Emerald fluid audio displacement)
 *      - Mode 2: THINKING / PROCESSING (Cosmic Purple/Magenta singularity + crackling lightning)
 *      - Mode 3: SPEAKING (Radiant Cyan & White acoustic shockwave resonator)
 *      - Mode 4: STANDBY / IDLE (Living organic breathing & ambient quantum hum)
 */

import React, { useRef, useEffect, useMemo } from 'react';
import * as THREE from 'three';

// ── Math Helpers ──────────────────────────────────────────────────
const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// ── Mode Theme Specifications ──────────────────────────────────────
const MODE_THEMES = {
  idle: {
    core:    new THREE.Color(0.00, 0.85, 1.00), // Cyan
    rim:     new THREE.Color(0.00, 0.40, 0.95), // Deep Blue
    accent:  new THREE.Color(0.35, 0.15, 0.95), // Violet Indigo
    energy:  0.60,
    speed:   1.0,
    ptclSpd: 0.8,
    waveAmp: 0.05,
    spikes:  0.05,
    rotX:    0.005,
    rotY:    0.010,
    rotZ:    0.008,
  },
  listening: {
    core:    new THREE.Color(0.05, 1.00, 0.85), // Electric Cyan
    rim:     new THREE.Color(0.06, 1.00, 0.65), // Bioluminescent Emerald
    accent:  new THREE.Color(0.00, 0.75, 1.00), // Pure Blue
    energy:  0.90,
    speed:   1.6,
    ptclSpd: 1.4,
    waveAmp: 0.22,
    spikes:  0.30,
    rotX:    0.010,
    rotY:    0.022,
    rotZ:    0.015,
  },
  waking: {
    core:    new THREE.Color(0.00, 0.90, 1.00),
    rim:     new THREE.Color(1.00, 0.75, 0.10), // Amber Gold
    accent:  new THREE.Color(0.10, 1.00, 0.70),
    energy:  1.05,
    speed:   2.2,
    ptclSpd: 2.0,
    waveAmp: 0.20,
    spikes:  0.60,
    rotX:    0.018,
    rotY:    0.028,
    rotZ:    0.020,
  },
  thinking: {
    core:    new THREE.Color(0.70, 0.25, 1.00), // Hyper Violet
    rim:     new THREE.Color(0.95, 0.18, 0.75), // Electric Magenta
    accent:  new THREE.Color(0.35, 0.10, 0.95), // Cosmic Indigo
    energy:  1.35,
    speed:   3.8,
    ptclSpd: 3.5,
    waveAmp: 0.28,
    spikes:  1.20,
    rotX:    0.035,
    rotY:    0.055,
    rotZ:    0.040,
  },
  processing: {
    core:    new THREE.Color(0.70, 0.25, 1.00),
    rim:     new THREE.Color(0.95, 0.18, 0.75),
    accent:  new THREE.Color(0.35, 0.10, 0.95),
    energy:  1.35,
    speed:   3.8,
    ptclSpd: 3.5,
    waveAmp: 0.28,
    spikes:  1.20,
    rotX:    0.035,
    rotY:    0.055,
    rotZ:    0.040,
  },
  searching: {
    core:    new THREE.Color(0.40, 0.35, 1.00),
    rim:     new THREE.Color(0.10, 0.75, 1.00),
    accent:  new THREE.Color(0.85, 0.20, 0.90),
    energy:  1.15,
    speed:   3.2,
    ptclSpd: 2.8,
    waveAmp: 0.22,
    spikes:  0.80,
    rotX:    0.025,
    rotY:    0.040,
    rotZ:    0.030,
  },
  acting: {
    core:    new THREE.Color(0.90, 0.20, 0.95),
    rim:     new THREE.Color(0.50, 0.10, 0.90),
    accent:  new THREE.Color(0.00, 0.90, 1.00),
    energy:  1.20,
    speed:   3.0,
    ptclSpd: 2.6,
    waveAmp: 0.25,
    spikes:  0.90,
    rotX:    0.028,
    rotY:    0.045,
    rotZ:    0.032,
  },
  speaking: {
    core:    new THREE.Color(0.00, 0.95, 1.00), // Supernova Cyan
    rim:     new THREE.Color(0.00, 0.50, 1.00), // Radiant Blue
    accent:  new THREE.Color(1.00, 1.00, 1.00), // Solar White
    energy:  1.10,
    speed:   2.4,
    ptclSpd: 2.2,
    waveAmp: 0.45,
    spikes:  0.50,
    rotX:    0.015,
    rotY:    0.030,
    rotZ:    0.022,
  },
  live: {
    core:    new THREE.Color(0.08, 1.00, 0.75), // Live Mint
    rim:     new THREE.Color(0.00, 0.75, 0.95), // Teal
    accent:  new THREE.Color(0.65, 0.30, 1.00),
    energy:  0.95,
    speed:   1.8,
    ptclSpd: 1.6,
    waveAmp: 0.18,
    spikes:  0.25,
    rotX:    0.012,
    rotY:    0.024,
    rotZ:    0.016,
  },
  success: {
    core:    new THREE.Color(0.10, 1.00, 0.60),
    rim:     new THREE.Color(0.00, 0.85, 0.90),
    accent:  new THREE.Color(1.00, 1.00, 1.00),
    energy:  0.90,
    speed:   1.5,
    ptclSpd: 1.3,
    waveAmp: 0.12,
    spikes:  0.20,
    rotX:    0.010,
    rotY:    0.020,
    rotZ:    0.014,
  },
  error: {
    core:    new THREE.Color(1.00, 0.15, 0.30), // Alert Red
    rim:     new THREE.Color(1.00, 0.45, 0.05), // Orange
    accent:  new THREE.Color(0.60, 0.00, 0.20),
    energy:  0.80,
    speed:   0.8,
    ptclSpd: 0.7,
    waveAmp: 0.08,
    spikes:  1.00,
    rotX:    0.008,
    rotY:    0.012,
    rotZ:    0.010,
  }
};

const STATUS_LABELS = {
  idle: 'STANDBY',
  listening: 'LISTENING',
  thinking: 'PROCESSING',
  processing: 'PROCESSING',
  searching: 'SEARCHING',
  acting: 'EXECUTING',
  speaking: 'SPEAKING',
  live: 'LIVE',
  waking: 'WAKING',
  success: 'CONFIRMED',
  error: 'ALERT',
};

// ── GLSL Shaders for Volumetric Procedural Plasma Core ───────────────
const PlasmaVertexShader = `
uniform float uTime;
uniform float uAudio;
uniform float uEnergy;
uniform float uSpikes;

varying vec3 vNormal;
varying vec3 vPosition;
varying float vNoise;
varying vec2 vUv;

// Classic Perlin/Simplex Noise
vec4 permute(vec4 x){return mod(((x*34.0)+1.0)*x, 289.0);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159 - 0.85373472095314 * r;}

float snoise(vec3 v){
  const vec2 C = vec2(1.0/6.0, 1.0/3.0);
  const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
  vec3 i  = floor(v + dot(v, C.yyy) );
  vec3 x0 = v - i + dot(i, C.xxx) ;
  vec3 g = step(x0.yzx, x0.xyz);
  vec3 l = 1.0 - g;
  vec3 i1 = min( g.xyz, l.zxy );
  vec3 i2 = max( g.xyz, l.zxy );
  vec3 x1 = x0 - i1 + 1.0 * C.xxx;
  vec3 x2 = x0 - i2 + 2.0 * C.xxx;
  vec3 x3 = x0 - 1.0 + 3.0 * C.xxx;
  i = mod(i, 289.0 );
  vec4 p = permute( permute( permute(
             i.z + vec4(0.0, i1.z, i2.z, 1.0 ))
           + i.y + vec4(0.0, i1.y, i2.y, 1.0 ))
           + i.x + vec4(0.0, i1.x, i2.x, 1.0 ));
  float n_ = 0.142857142857;
  vec3  ns = n_ * D.wyz - D.xzx;
  vec4 j = p - 49.0 * floor(p * ns.z *ns.z);
  vec4 x_ = floor(j * ns.z);
  vec4 y_ = floor(j - 7.0 * x_ );
  vec4 x = x_ *ns.x + ns.yyyy;
  vec4 y = y_ *ns.x + ns.yyyy;
  vec4 h = 1.0 - abs(x) - abs(y);
  vec4 b0 = vec4( x.xy, y.xy );
  vec4 b1 = vec4( x.zw, y.zw );
  vec4 s0 = floor(b0)*2.0 + 1.0;
  vec4 s1 = floor(b1)*2.0 + 1.0;
  vec4 sh = -step(h, vec4(0.0));
  vec4 a0 = b0.xzyw + s0.xzyw*sh.xxyy ;
  vec4 a1 = b1.xzyw + s1.xzyw*sh.zzww ;
  vec3 p0 = vec3(a0.xy,h.x);
  vec3 p1 = vec3(a0.zw,h.y);
  vec3 p2 = vec3(a1.xy,h.z);
  vec3 p3 = vec3(a1.zw,h.w);
  vec4 norm = taylorInvSqrt(vec4(dot(p0,p0), dot(p1,p1), dot(p2, p2), dot(p3,p3)));
  p0 *= norm.x;
  p1 *= norm.y;
  p2 *= norm.z;
  p3 *= norm.w;
  vec4 m = max(0.6 - vec4(dot(x0,x0), dot(x1,x1), dot(x2,x2), dot(x3,x3)), 0.0);
  m = m * m;
  return 42.0 * dot( m*m, vec4( dot(p0,x0), dot(p1,x1), dot(p2,x2), dot(p3,x3) ) );
}

void main() {
  vUv = uv;
  vNormal = normalize(normalMatrix * normal);
  vPosition = position;

  // Multi-frequency plasma wave turbulence
  float n1 = snoise(position * 0.045 + vec3(uTime * 0.75));
  float n2 = snoise(position * 0.095 - vec3(uTime * 1.10));
  float combined = n1 * 0.65 + n2 * 0.35;
  vNoise = combined;

  // Physical displacement modulated by audio volume and mode spikes
  float disp = (combined * 6.5 * uEnergy) + (n1 * uAudio * 18.0) + (combined * uSpikes * 14.0);
  vec3 displacedPos = position + normal * disp;

  gl_Position = projectionMatrix * modelViewMatrix * vec4(displacedPos, 1.0);
}
`;

const PlasmaFragmentShader = `
uniform vec3 uColorCore;
uniform vec3 uColorRim;
uniform vec3 uColorAccent;
uniform float uTime;
uniform float uAudio;
uniform float uEnergy;

varying vec3 vNormal;
varying vec3 vPosition;
varying float vNoise;
varying vec2 vUv;

void main() {
  // Fresnel calculation
  vec3 viewDir = normalize(-vPosition);
  float fresnel = 1.0 - max(dot(vNormal, vec3(0.0, 0.0, 1.0)), 0.0);
  fresnel = pow(fresnel, 2.4);

  // Plasma heat veins
  float heat = vNoise * 0.5 + 0.5;
  vec3 color = mix(uColorCore, uColorRim, heat);
  color = mix(color, uColorAccent, fresnel * 0.75);

  // White-hot nuclear center
  float center = pow(max(dot(vNormal, vec3(0.0, 0.0, 1.0)), 0.0), 3.5);
  color += vec3(1.0, 1.0, 1.0) * center * (0.85 + uAudio * 1.8);

  // Volumetric rim radiance
  color += uColorRim * fresnel * (1.35 + uEnergy * 0.6);

  float alpha = clamp(0.55 + fresnel * 0.45 + center * 0.5 + uAudio * 0.35, 0.0, 1.0);
  gl_FragColor = vec4(color, alpha);
}
`;

export default function NovaHUD({
  state = 'idle',
  novaState,
  audioVolume = 0,
  mouthValue,
  isListening = false,
  isSpeaking = false,
  isLive = false,
  buildStage = 8,
  compactMode = false,
}) {
  const resolvedState = novaState || state;
  const resolvedAudioVol = typeof mouthValue === 'number' ? mouthValue : audioVolume;

  const mountRef = useRef(null);
  const stateRef = useRef(resolvedState);
  const audioRef = useRef(resolvedAudioVol);

  useEffect(() => { stateRef.current = resolvedState; }, [resolvedState]);
  useEffect(() => { audioRef.current = resolvedAudioVol; }, [resolvedAudioVol]);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    const width = 560;
    const height = 560;

    // 1. Scene & Camera
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, width / height, 1, 2000);
    camera.position.z = 480;

    // 2. High-Performance Renderer
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: true,
        powerPreference: 'high-performance',
      });
      renderer.setSize(width, height);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      container.appendChild(renderer.domElement);
    } catch (e) {
      console.warn('[NovaHUD] WebGL initialization failed:', e);
      return;
    }

    // 3. Central Procedural Plasma Core Sphere
    const coreRadius = 72;
    const coreGeometry = new THREE.IcosahedronGeometry(coreRadius, 32);
    const plasmaUniforms = {
      uTime:        { value: 0 },
      uAudio:       { value: 0 },
      uEnergy:      { value: 0.6 },
      uSpikes:      { value: 0 },
      uColorCore:   { value: new THREE.Color(0.0, 0.85, 1.0) },
      uColorRim:    { value: new THREE.Color(0.0, 0.40, 0.95) },
      uColorAccent: { value: new THREE.Color(0.35, 0.15, 0.95) },
    };

    const plasmaMaterial = new THREE.ShaderMaterial({
      vertexShader: PlasmaVertexShader,
      fragmentShader: PlasmaFragmentShader,
      uniforms: plasmaUniforms,
      transparent: true,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });

    const coreMesh = new THREE.Mesh(coreGeometry, plasmaMaterial);
    scene.add(coreMesh);

    // 4. Inner Radiant Supernova Star
    const starGeom = new THREE.SphereGeometry(24, 24, 24);
    const starMat = new THREE.MeshBasicMaterial({
      color: 0xffffff,
      transparent: true,
      opacity: 0.95,
      blending: THREE.AdditiveBlending,
    });
    const starMesh = new THREE.Mesh(starGeom, starMat);
    scene.add(starMesh);

    // 5. Procedural 3D Electrical Lightning Arcs
    const ARC_COUNT = 8;
    const ARC_SEGMENTS = 14;
    const lightningGeometries = [];
    const lightningLines = [];

    const lightningMat = new THREE.LineBasicMaterial({
      color: 0x00ffff,
      transparent: true,
      opacity: 0.85,
      blending: THREE.AdditiveBlending,
      linewidth: 1.5,
    });

    for (let a = 0; a < ARC_COUNT; a++) {
      const geom = new THREE.BufferGeometry();
      const posArray = new Float32Array((ARC_SEGMENTS + 1) * 3);
      geom.setAttribute('position', new THREE.BufferAttribute(posArray, 3));
      const line = new THREE.Line(geom, lightningMat);
      lightningGeometries.push(geom);
      lightningLines.push(line);
      scene.add(line);
    }

    // 6. 3D Gyroscope Energy Rings (Concentric Mechanical & Energy Rings)
    const gyroGroup = new THREE.Group();
    scene.add(gyroGroup);

    // Ring 1: Heavy Equator Torus Ring with segmented nodes
    const ring1Geom = new THREE.TorusGeometry(125, 2.2, 16, 100);
    const ring1Mat = new THREE.MeshBasicMaterial({
      color: 0x00e5ff,
      transparent: true,
      opacity: 0.75,
      blending: THREE.AdditiveBlending,
    });
    const ring1Mesh = new THREE.Mesh(ring1Geom, ring1Mat);
    gyroGroup.add(ring1Mesh);

    // Ring 1 Nodes (Orbiting glowing satellite beacons)
    const nodeCount = 8;
    const nodeGroup = new THREE.Group();
    const nodeSphereGeom = new THREE.SphereGeometry(3.5, 12, 12);
    const nodeSphereMat = new THREE.MeshBasicMaterial({
      color: 0xffffff,
      blending: THREE.AdditiveBlending,
    });
    for (let n = 0; n < nodeCount; n++) {
      const angle = (n / nodeCount) * Math.PI * 2;
      const nodeM = new THREE.Mesh(nodeSphereGeom, nodeSphereMat);
      nodeM.position.set(Math.cos(angle) * 125, Math.sin(angle) * 125, 0);
      nodeGroup.add(nodeM);
    }
    ring1Mesh.add(nodeGroup);

    // Ring 2: Tilted Gyro Horizon Ring (45° tilt)
    const ring2Geom = new THREE.TorusGeometry(155, 1.8, 16, 100);
    const ring2Mat = new THREE.MeshBasicMaterial({
      color: 0x8b5cf6,
      transparent: true,
      opacity: 0.60,
      blending: THREE.AdditiveBlending,
    });
    const ring2Mesh = new THREE.Mesh(ring2Geom, ring2Mat);
    ring2Mesh.rotation.x = Math.PI * 0.35;
    gyroGroup.add(ring2Mesh);

    // Ring 3: Polar Precession Ring (75° tilt)
    const ring3Geom = new THREE.TorusGeometry(180, 1.4, 16, 100);
    const ring3Mat = new THREE.MeshBasicMaterial({
      color: 0x00e5ff,
      transparent: true,
      opacity: 0.50,
      blending: THREE.AdditiveBlending,
    });
    const ring3Mesh = new THREE.Mesh(ring3Geom, ring3Mat);
    ring3Mesh.rotation.y = Math.PI * 0.42;
    gyroGroup.add(ring3Mesh);

    // Ring 4: Outer Quantum Perimeter Ring
    const ring4Geom = new THREE.TorusGeometry(210, 1.0, 16, 120);
    const ring4Mat = new THREE.MeshBasicMaterial({
      color: 0x10ffaa,
      transparent: true,
      opacity: 0.35,
      blending: THREE.AdditiveBlending,
    });
    const ring4Mesh = new THREE.Mesh(ring4Geom, ring4Mat);
    ring4Mesh.rotation.x = Math.PI * 0.15;
    ring4Mesh.rotation.y = Math.PI * 0.15;
    gyroGroup.add(ring4Mesh);

    // 7. 3D Quantum Particle Storm (1,200 Particles in Accretion Disk)
    const PARTICLE_COUNT = 1200;
    const ptclPositions = new Float32Array(PARTICLE_COUNT * 3);
    const ptclVelocities = [];
    const ptclRadii = [];
    const ptclPhases = [];
    const ptclElevs = [];

    for (let i = 0; i < PARTICLE_COUNT; i++) {
      const radius = 90 + Math.random() * 150;
      const angle = Math.random() * Math.PI * 2;
      const elev = (Math.random() - 0.5) * 0.7; // slight vertical flare
      const speed = (0.2 + Math.random() * 0.5) * (Math.random() > 0.5 ? 1 : -1);

      ptclPositions[i * 3]     = Math.cos(angle) * radius;
      ptclPositions[i * 3 + 1] = Math.sin(angle) * radius * Math.cos(elev);
      ptclPositions[i * 3 + 2] = Math.sin(elev) * radius * 0.6;

      ptclRadii.push(radius);
      ptclVelocities.push(speed);
      ptclPhases.push(Math.random() * Math.PI * 2);
      ptclElevs.push(elev);
    }

    const ptclGeom = new THREE.BufferGeometry();
    ptclGeom.setAttribute('position', new THREE.BufferAttribute(ptclPositions, 3));

    // Dynamic Canvas Particle Texture
    const ptclCanvas = document.createElement('canvas');
    ptclCanvas.width = 32;
    ptclCanvas.height = 32;
    const pCtx = ptclCanvas.getContext('2d');
    const pGrad = pCtx.createRadialGradient(16, 16, 0, 16, 16, 16);
    pGrad.addColorStop(0, 'rgba(255, 255, 255, 1)');
    pGrad.addColorStop(0.3, 'rgba(0, 229, 255, 0.8)');
    pGrad.addColorStop(0.8, 'rgba(0, 150, 255, 0.2)');
    pGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
    pCtx.fillStyle = pGrad;
    pCtx.fillRect(0, 0, 32, 32);

    const ptclTex = new THREE.CanvasTexture(ptclCanvas);
    const ptclMat = new THREE.PointsMaterial({
      size: 4.5,
      map: ptclTex,
      transparent: true,
      opacity: 0.85,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });

    const particleSystem = new THREE.Points(ptclGeom, ptclMat);
    scene.add(particleSystem);

    // 8. Acoustic Expanding Shockwave Halos (Speaking Mode VFX)
    const SHOCKWAVE_COUNT = 3;
    const shockwaves = [];
    for (let s = 0; s < SHOCKWAVE_COUNT; s++) {
      const sGeom = new THREE.RingGeometry(coreRadius, coreRadius + 2.5, 64);
      const sMat = new THREE.MeshBasicMaterial({
        color: 0x00ffff,
        transparent: true,
        opacity: 0.0,
        side: THREE.DoubleSide,
        blending: THREE.AdditiveBlending,
      });
      const sMesh = new THREE.Mesh(sGeom, sMat);
      sMesh.visible = false;
      scene.add(sMesh);
      shockwaves.push({ mesh: sMesh, scale: 1.0, opacity: 0.0, phase: s * (Math.PI * 2 / SHOCKWAVE_COUNT) });
    }

    // ── Animation Loop State ──────────────────────────────────────
    let clock = new THREE.Clock();
    let animId = null;
    let isAlive = true;

    let curCoreColor   = new THREE.Color(0.00, 0.85, 1.00);
    let curRimColor    = new THREE.Color(0.00, 0.40, 0.95);
    let curAccentColor = new THREE.Color(0.35, 0.15, 0.95);
    let curEnergy      = 0.60;
    let curSpeed       = 1.0;
    let curPtclSpd     = 0.8;
    let curSpikes      = 0.05;
    let smoothAudio    = 0;

    let lightningTimer = 0;

    const renderLoop = () => {
      if (!isAlive) return;
      animId = requestAnimationFrame(renderLoop);

      const delta = Math.min(clock.getDelta(), 0.1);
      const elapsedTime = clock.getElapsedTime();

      // Read current state & audio target
      const currentState = stateRef.current || 'idle';
      const theme = MODE_THEMES[currentState] || MODE_THEMES.idle;

      // Smoothly interpolate towards mode targets
      const TL = delta * 3.5;
      curCoreColor.lerp(theme.core, TL);
      curRimColor.lerp(theme.rim, TL);
      curAccentColor.lerp(theme.accent, TL);
      curEnergy  = lerp(curEnergy,  theme.energy,  TL);
      curSpeed   = lerp(curSpeed,   theme.speed,   TL);
      curPtclSpd = lerp(curPtclSpd, theme.ptclSpd, TL);
      curSpikes  = lerp(curSpikes,  theme.spikes,  TL * 1.5);

      // Smooth real-time microphone or TTS audio volume
      const rawAudio = Math.max(0, audioRef.current || 0);
      smoothAudio = lerp(smoothAudio, rawAudio, delta * 12);
      const dynamicBoost = 1.0 + smoothAudio * 1.2;

      // Update Plasma Core Uniforms
      plasmaUniforms.uTime.value = elapsedTime * curSpeed;
      plasmaUniforms.uAudio.value = smoothAudio;
      plasmaUniforms.uEnergy.value = curEnergy;
      plasmaUniforms.uSpikes.value = curSpikes;
      plasmaUniforms.uColorCore.value.copy(curCoreColor);
      plasmaUniforms.uColorRim.value.copy(curRimColor);
      plasmaUniforms.uColorAccent.value.copy(curAccentColor);

      // Core dynamic scale & pulse
      const breathe = Math.sin(elapsedTime * 2.2) * 0.025;
      const coreScale = (1.0 + breathe + smoothAudio * 0.22) * dynamicBoost;
      coreMesh.scale.set(coreScale, coreScale, coreScale);

      // Inner Star Pulse
      const starScale = (1.0 + Math.sin(elapsedTime * 6.0) * 0.15 + smoothAudio * 0.8) * dynamicBoost;
      starMesh.scale.set(starScale, starScale, starScale);
      starMesh.material.color.copy(curAccentColor).lerp(new THREE.Color(1, 1, 1), 0.7);

      // Rotate 3D Gyro Rings with mode-dependent RPM
      ring1Mesh.rotation.z += theme.rotZ * curSpeed * dynamicBoost;
      ring2Mesh.rotation.y += theme.rotY * curSpeed * dynamicBoost;
      ring2Mesh.rotation.x += theme.rotX * curSpeed * dynamicBoost;
      ring3Mesh.rotation.x += theme.rotX * curSpeed * 1.3 * dynamicBoost;
      ring3Mesh.rotation.z -= theme.rotZ * curSpeed * 0.9 * dynamicBoost;
      ring4Mesh.rotation.y -= theme.rotY * curSpeed * 0.6;

      // Ring Colors
      ring1Mat.color.copy(curCoreColor);
      ring2Mat.color.copy(curRimColor);
      ring3Mat.color.copy(curCoreColor);
      ring4Mat.color.copy(curAccentColor);

      // Update Procedural Lightning Electrical Arcs
      lightningTimer += delta * 18 * curSpeed;
      const isThinking = currentState === 'thinking' || currentState === 'processing';
      const isListening = currentState === 'listening';
      const isSpeaking = currentState === 'speaking';

      lightningMat.color.copy(isThinking ? curRimColor : curCoreColor);
      lightningMat.opacity = isThinking ? 0.95 : (isListening ? 0.75 : (isSpeaking ? 0.85 : 0.35));

      lightningLines.forEach((line, a) => {
        const geom = lightningGeometries[a];
        const pos = geom.attributes.position.array;

        // Origin at core surface
        const startPhi = Math.sin(a * 1.2 + lightningTimer * 0.3) * Math.PI;
        const startTheta = a * (Math.PI * 2 / ARC_COUNT) + lightningTimer * 0.2;
        const r1 = coreRadius * 0.95;
        const x1 = Math.sin(startPhi) * Math.cos(startTheta) * r1;
        const y1 = Math.sin(startPhi) * Math.sin(startTheta) * r1;
        const z1 = Math.cos(startPhi) * r1;

        // Target on outer gyro ring
        const r2 = 145 + Math.sin(lightningTimer * 0.5 + a) * 25;
        const x2 = Math.cos(startTheta + 0.6) * r2;
        const y2 = Math.sin(startTheta + 0.6) * r2;
        const z2 = Math.sin(a * 2.0) * 30;

        pos[0] = x1;
        pos[1] = y1;
        pos[2] = z1;

        // Jagged fractal lightning segments
        for (let s = 1; s < ARC_SEGMENTS; s++) {
          const t = s / ARC_SEGMENTS;
          const jitter = (Math.sin(lightningTimer * 3.0 + s * 5.0 + a * 2.0) * 8.0) * (isThinking ? 2.2 : 1.0);
          pos[s * 3]     = lerp(x1, x2, t) + (Math.random() - 0.5) * jitter;
          pos[s * 3 + 1] = lerp(y1, y2, t) + (Math.random() - 0.5) * jitter;
          pos[s * 3 + 2] = lerp(z1, z2, t) + (Math.random() - 0.5) * jitter;
        }

        pos[ARC_SEGMENTS * 3]     = x2;
        pos[ARC_SEGMENTS * 3 + 1] = y2;
        pos[ARC_SEGMENTS * 3 + 2] = z2;

        geom.attributes.position.needsUpdate = true;
      });

      // Update 3D Quantum Particle Storm Positions
      const positions = ptclGeom.attributes.position.array;
      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const vel = ptclVelocities[i];
        ptclPhases[i] += vel * delta * curPtclSpd * dynamicBoost;

        let r = ptclRadii[i];
        if (isThinking) {
          // Collapse toward singularity
          r = 80 + (r - 80) * (0.95 + Math.sin(elapsedTime * 4.0 + i) * 0.08);
        } else if (isListening) {
          // Sonic soundwave rippling
          r += Math.sin(elapsedTime * 8.0 + ptclPhases[i] * 3.0) * (smoothAudio * 25.0);
        } else if (isSpeaking) {
          // Expanding bursts
          r += Math.sin(elapsedTime * 5.0 + i) * (smoothAudio * 35.0);
        }

        const elev = ptclElevs[i];
        positions[i * 3]     = Math.cos(ptclPhases[i]) * r;
        positions[i * 3 + 1] = Math.sin(ptclPhases[i]) * r * Math.cos(elev);
        positions[i * 3 + 2] = Math.sin(elev) * r * 0.65;
      }
      ptclGeom.attributes.position.needsUpdate = true;
      ptclMat.color.copy(curCoreColor);

      // Update Acoustic Shockwaves (Speaking Mode)
      shockwaves.forEach((sw, idx) => {
        if (isSpeaking && smoothAudio > 0.05) {
          sw.mesh.visible = true;
          sw.scale += delta * 1.8 * (1.0 + smoothAudio * 2.0);
          sw.opacity = Math.max(0, 0.85 - (sw.scale - 1.0) / 2.2);

          if (sw.scale > 3.2 || sw.opacity <= 0.01) {
            sw.scale = 1.0;
            sw.opacity = 0.85;
          }

          sw.mesh.scale.set(sw.scale, sw.scale, 1);
          sw.mesh.material.opacity = sw.opacity;
          sw.mesh.material.color.copy(curCoreColor);
        } else {
          sw.mesh.visible = false;
        }
      });

      renderer.render(scene, camera);
    };

    renderLoop();

    // ── Clean Cleanup ─────────────────────────────────────────────
    return () => {
      isAlive = false;
      if (animId) cancelAnimationFrame(animId);

      try {
        if (renderer && renderer.domElement && container.contains(renderer.domElement)) {
          container.removeChild(renderer.domElement);
        }
        renderer?.dispose();
        coreGeometry?.dispose();
        plasmaMaterial?.dispose();
        starGeom?.dispose();
        starMat?.dispose();
        ring1Geom?.dispose();
        ring1Mat?.dispose();
        ring2Geom?.dispose();
        ring2Mat?.dispose();
        ring3Geom?.dispose();
        ring3Mat?.dispose();
        ring4Geom?.dispose();
        ring4Mat?.dispose();
        ptclGeom?.dispose();
        ptclMat?.dispose();
        ptclTex?.dispose();
        lightningGeometries.forEach(g => g.dispose());
        lightningMat?.dispose();
      } catch (err) {
        console.warn('[NovaHUD] Error during Three.js cleanup:', err);
      }
    };
  }, []);

  const primaryColorHex = useMemo(() => {
    const t = MODE_THEMES[resolvedState] || MODE_THEMES.idle;
    return '#' + t.core.getHexString();
  }, [resolvedState]);

  const statusLabel = STATUS_LABELS[resolvedState] || 'STANDBY';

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
        style={{
          position: 'relative',
          width: 560,
          height: 560,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {/* Three.js 3D WebGL Canvas Mount */}
        <div
          ref={mountRef}
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width: 560,
            height: 560,
            display: 'block',
            pointerEvents: 'none',
          }}
        />

        {/* 3D Holographic Status Pill (Compact mode aware) */}
        {!compactMode && (
          <div
            style={{
              position: 'absolute',
              bottom: 18,
              left: '50%',
              transform: 'translateX(-50%)',
              zIndex: 20,
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '4px 16px',
              borderRadius: 20,
              background: 'rgba(2, 8, 24, 0.82)',
              border: `1.5px solid ${primaryColorHex}55`,
              backdropFilter: 'blur(16px)',
              boxShadow: `0 0 20px ${primaryColorHex}33, inset 0 0 10px ${primaryColorHex}22`,
              transition: 'border-color 0.4s ease, box-shadow 0.4s ease',
              pointerEvents: 'none',
            }}
          >
            <span
              style={{
                width: 6,
                height: 6,
                borderRadius: '50%',
                background: primaryColorHex,
                boxShadow: `0 0 8px ${primaryColorHex}`,
                animation: 'novaHoloGlow 1.2s ease-in-out infinite',
                flexShrink: 0,
                display: 'block',
              }}
            />
            <span
              style={{
                fontFamily: "'Orbitron', sans-serif",
                fontSize: '0.52rem',
                fontWeight: 800,
                letterSpacing: '0.22em',
                color: primaryColorHex,
                textTransform: 'uppercase',
                textShadow: `0 0 10px ${primaryColorHex}`,
              }}
            >
              {statusLabel}
            </span>
          </div>
        )}
      </div>

      <style>{`
        @keyframes novaHoloGlow {
          0%, 100% { opacity: 0.45; transform: scale(0.9); }
          50%      { opacity: 1.00; transform: scale(1.3); }
        }
      `}</style>
    </div>
  );
}
