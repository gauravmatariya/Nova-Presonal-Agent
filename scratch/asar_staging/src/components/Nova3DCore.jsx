/**
 * Nova3DCore.jsx — Production-Ready 3D VFX Futuristic AI Core
 * ═════════════════════════════════════════════════════════════════════
 *
 * Implements the exact 3D VFX AI Core based on the official Nova design:
 *   - 'standby':    Glowing cyan/blue central orb pulsing with energy,
 *                   subtle 'N.O.V.A.' text, 3D rotating tech-rings with particle nodes
 *   - 'processing': Rapid, complex multi-axis ring rotation with radiant purple hues,
 *                   plasma energy arcs, and excited particle storm
 *   - 'speaking':   Dynamic radiating 3D equalizer waveform ripples, acoustic
 *                   rings, and expanding shockwaves reactive to audio volume
 *
 * Clean deep dark navy/black digital void (#010409) with ZERO UI clutter.
 */

import React, { useRef, useEffect } from 'react';
import * as THREE from 'three';

import standbyImgUrl from '../assets/core/standby.jpg';
import processingImgUrl from '../assets/core/processing.jpg';
import speakingImgUrl from '../assets/core/speaking.jpg';

// ── Color Palettes for 3D Rings & Particles ─────────────────────────
const PALETTES = {
  standby: {
    ring:   new THREE.Color(0.0, 0.92, 1.0),   // cyan
    nodes:  new THREE.Color(0.75, 0.98, 1.0),  // cyan-white
    sparks: new THREE.Color(1.0, 0.7, 0.3),    // amber accent sparks
    waves:  new THREE.Color(0.0, 0.88, 1.0),
  },
  processing: {
    ring:   new THREE.Color(0.82, 0.42, 1.0),  // purple
    nodes:  new THREE.Color(0.95, 0.85, 1.0),  // lavender
    sparks: new THREE.Color(0.65, 0.25, 1.0),  // violet
    waves:  new THREE.Color(0.78, 0.38, 1.0),
  },
  speaking: {
    ring:   new THREE.Color(0.1, 0.95, 1.0),   // acoustic cyan
    nodes:  new THREE.Color(0.85, 1.0, 1.0),   // bright cyan
    sparks: new THREE.Color(0.0, 0.8, 1.0),    // electric blue
    waves:  new THREE.Color(0.0, 0.95, 1.0),   // radiating equalizer
  },
  listening: {
    ring:   new THREE.Color(0.08, 1.0, 0.7),   // emerald
    nodes:  new THREE.Color(0.7, 1.0, 0.85),
    sparks: new THREE.Color(0.1, 0.9, 0.6),
    waves:  new THREE.Color(0.08, 1.0, 0.7),
  },
};

// ── Helper: Particle Node Glow Texture ───────────────────────────────
function createParticleSpriteTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');

  const grad = ctx.createRadialGradient(32, 32, 0, 32, 32, 30);
  grad.addColorStop(0, 'rgba(255, 255, 255, 1)');
  grad.addColorStop(0.2, 'rgba(210, 245, 255, 0.9)');
  grad.addColorStop(0.55, 'rgba(0, 220, 255, 0.4)');
  grad.addColorStop(1, 'rgba(0, 0, 0, 0)');

  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 64, 64);

  const texture = new THREE.CanvasTexture(canvas);
  texture.needsUpdate = true;
  return texture;
}

// ── Helper: Segmented Ring Geometry ─────────────────────────────────
function createSegmentedRingGeometry(radius, segments = 128, arcRatio = 0.82) {
  const points = [];
  for (let i = 0; i < segments; i++) {
    const t0 = (i / segments) * Math.PI * 2;
    const t1 = ((i + arcRatio) / segments) * Math.PI * 2;
    points.push(new THREE.Vector3(Math.cos(t0) * radius, Math.sin(t0) * radius, 0));
    points.push(new THREE.Vector3(Math.cos(t1) * radius, Math.sin(t1) * radius, 0));
  }
  return new THREE.BufferGeometry().setFromPoints(points);
}

export default function Nova3DCore({
  state = 'standby',
  audioVolume = 0,
  isSpeaking = false,
  isListening = false,
  className = '',
  style = {},
}) {
  const mountRef = useRef(null);
  const stateRef = useRef(state);
  const audioRef = useRef(audioVolume);
  const speakingRef = useRef(isSpeaking);
  const listeningRef = useRef(isListening);

  useEffect(() => { stateRef.current = state; }, [state]);
  useEffect(() => { audioRef.current = audioVolume; }, [audioVolume]);
  useEffect(() => { speakingRef.current = isSpeaking; }, [isSpeaking]);
  useEffect(() => { listeningRef.current = isListening; }, [isListening]);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    let width = container.clientWidth || 500;
    let height = container.clientHeight || 500;

    // ── Three.js Scene & Camera ───────────────────────────────────────
    const scene = new THREE.Scene();

    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
    camera.position.set(0, 0, 8.8);

    const renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: 'high-performance',
    });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.3;
    container.appendChild(renderer.domElement);

    // ── Texture Loader for Reference VFX Visuals ──────────────────────
    const textureLoader = new THREE.TextureLoader();
    const spriteTexture = createParticleSpriteTexture();

    const texStandby = textureLoader.load(standbyImgUrl);
    const texProc = textureLoader.load(processingImgUrl);
    const texSpeak = textureLoader.load(speakingImgUrl);

    [texStandby, texProc, texSpeak].forEach((t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      t.minFilter = THREE.LinearMipmapLinearFilter;
      t.magFilter = THREE.LinearFilter;
      t.generateMipmaps = true;
    });

    // ── Central High-End 3D VFX Core Disc ─────────────────────────────
    const corePlaneGeo = new THREE.PlaneGeometry(5.2, 5.2);
    const coreShaderMat = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      uniforms: {
        uTexStandby:    { value: texStandby },
        uTexProcessing: { value: texProc },
        uTexSpeaking:   { value: texSpeak },
        uWeights:       { value: new THREE.Vector3(1, 0, 0) }, // (standby, proc, speak)
        uTime:          { value: 0 },
        uAudioAmp:      { value: 0 },
        uPulse:         { value: 1.0 },
      },
      vertexShader: `
        varying vec2 vUv;
        varying vec3 vPosition;
        uniform float uTime;
        uniform float uPulse;

        void main() {
          vUv = uv;
          vPosition = position;
          vec3 pos = position * uPulse;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
        }
      `,
      fragmentShader: `
        varying vec2 vUv;
        varying vec3 vPosition;
        uniform sampler2D uTexStandby;
        uniform sampler2D uTexProcessing;
        uniform sampler2D uTexSpeaking;
        uniform vec3 uWeights;
        uniform float uTime;
        uniform float uAudioAmp;

        void main() {
          vec2 uv = vUv;
          vec2 center = vec2(0.5, 0.5);
          float dist = distance(uv, center) * 2.0;

          // Smooth circular edge vignette into clean void
          float mask = smoothstep(0.98, 0.65, dist);

          // Sample reference visual states
          vec4 colStandby = texture2D(uTexStandby, uv);
          vec4 colProc    = texture2D(uTexProcessing, uv);
          vec4 colSpeak   = texture2D(uTexSpeaking, uv);

          // Seamless cross-fade
          vec3 blended = colStandby.rgb * uWeights.x
                       + colProc.rgb    * uWeights.y
                       + colSpeak.rgb   * uWeights.z;

          // Audio reactive radiance in speaking mode
          blended += blended * (uWeights.z * uAudioAmp * 0.45);

          // Subtle energy breathing
          float breath = sin(uTime * 2.0) * 0.05 + 0.95;
          blended *= breath;

          float alpha = mask * clamp(length(blended) * 0.95, 0.0, 1.0);
          gl_FragColor = vec4(blended, alpha);
        }
      `,
    });

    const coreMesh = new THREE.Mesh(corePlaneGeo, coreShaderMat);
    scene.add(coreMesh);

    // ── Multi-Axis 3D Tech-Rings with Traveling Particle Nodes ─────────
    const ringConfigs = [
      {
        radius: 2.1,
        tilt: new THREE.Euler(0.45, 0.2, 0.35),
        spinAxis: new THREE.Vector3(0.15, 1.0, 0.1).normalize(),
        baseSpeed: 0.008,
        nodeCount: 5,
        nodeSpeed: 0.022,
        dashSegments: 110,
        arcRatio: 0.85,
      },
      {
        radius: 2.65,
        tilt: new THREE.Euler(-0.7, 0.5, -0.2),
        spinAxis: new THREE.Vector3(-0.35, -0.25, 0.9).normalize(),
        baseSpeed: -0.006,
        nodeCount: 6,
        nodeSpeed: -0.018,
        dashSegments: 120,
        arcRatio: 0.78,
      },
      {
        radius: 3.2,
        tilt: new THREE.Euler(0.3, -0.9, 0.75),
        spinAxis: new THREE.Vector3(0.75, -0.35, 0.25).normalize(),
        baseSpeed: 0.005,
        nodeCount: 7,
        nodeSpeed: 0.015,
        dashSegments: 140,
        arcRatio: 0.9,
      },
      {
        radius: 3.85,
        tilt: new THREE.Euler(-0.35, 0.3, -0.7),
        spinAxis: new THREE.Vector3(-0.25, 0.65, -0.7).normalize(),
        baseSpeed: -0.004,
        nodeCount: 5,
        nodeSpeed: -0.012,
        dashSegments: 150,
        arcRatio: 0.7,
      },
    ];

    const ringsData = ringConfigs.map((cfg) => {
      const gimbalGroup = new THREE.Group();
      gimbalGroup.rotation.copy(cfg.tilt);
      scene.add(gimbalGroup);

      const rotatingGroup = new THREE.Group();
      gimbalGroup.add(rotatingGroup);

      // Glowing Segmented Tech Ring
      const ringGeo = createSegmentedRingGeometry(cfg.radius, cfg.dashSegments, cfg.arcRatio);
      const ringMat = new THREE.LineBasicMaterial({
        color: new THREE.Color().copy(PALETTES.standby.ring),
        transparent: true,
        opacity: 0.55,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const ringLine = new THREE.LineSegments(ringGeo, ringMat);
      rotatingGroup.add(ringLine);

      // Fine Guidance Circle
      const guideGeo = new THREE.BufferGeometry();
      const guidePts = [];
      for (let i = 0; i <= 64; i++) {
        const a = (i / 64) * Math.PI * 2;
        guidePts.push(new THREE.Vector3(Math.cos(a) * cfg.radius, Math.sin(a) * cfg.radius, 0));
      }
      guideGeo.setFromPoints(guidePts);
      const guideMat = new THREE.LineBasicMaterial({
        color: new THREE.Color().copy(PALETTES.standby.ring),
        transparent: true,
        opacity: 0.2,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const guideLine = new THREE.Line(guideGeo, guideMat);
      rotatingGroup.add(guideLine);

      // Dynamic Particle Nodes on Ring
      const nodeGeo = new THREE.BufferGeometry();
      const nodePos = new Float32Array(cfg.nodeCount * 3);
      const nodeAngles = [];
      for (let i = 0; i < cfg.nodeCount; i++) {
        const initialAngle = (i / cfg.nodeCount) * Math.PI * 2;
        nodeAngles.push(initialAngle);
        nodePos[i * 3 + 0] = Math.cos(initialAngle) * cfg.radius;
        nodePos[i * 3 + 1] = Math.sin(initialAngle) * cfg.radius;
        nodePos[i * 3 + 2] = 0;
      }
      nodeGeo.setAttribute('position', new THREE.BufferAttribute(nodePos, 3));

      const nodeMat = new THREE.PointsMaterial({
        size: 0.18,
        map: spriteTexture,
        transparent: true,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
        color: new THREE.Color().copy(PALETTES.standby.nodes),
        opacity: 0.95,
      });
      const nodePoints = new THREE.Points(nodeGeo, nodeMat);
      rotatingGroup.add(nodePoints);

      return {
        cfg,
        gimbalGroup,
        rotatingGroup,
        ringMat,
        guideMat,
        nodeMat,
        nodeGeo,
        nodeAngles,
      };
    });

    // ── Radiating 3D Equalizer Waves (Speaking State) ──────────────────
    const waveCount = 6;
    const waveGeo = new THREE.BufferGeometry();
    const wavePts = [];
    for (let i = 0; i <= 72; i++) {
      const a = (i / 72) * Math.PI * 2;
      wavePts.push(new THREE.Vector3(Math.cos(a), Math.sin(a), 0));
    }
    waveGeo.setFromPoints(wavePts);

    const waveRings = [];
    const wavesRootGroup = new THREE.Group();
    scene.add(wavesRootGroup);

    for (let i = 0; i < waveCount; i++) {
      const wMat = new THREE.LineBasicMaterial({
        color: new THREE.Color().copy(PALETTES.speaking.waves),
        transparent: true,
        opacity: 0.0,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const wMesh = new THREE.Line(waveGeo, wMat);
      wavesRootGroup.add(wMesh);
      waveRings.push({ mesh: wMesh, mat: wMat, phase: i / waveCount });
    }

    // ── State Transition Engine ──────────────────────────────────────
    const currentWeights = new THREE.Vector3(1, 0, 0);
    const targetWeights = new THREE.Vector3(1, 0, 0);

    const activeColors = {
      ring:  new THREE.Color().copy(PALETTES.standby.ring),
      nodes: new THREE.Color().copy(PALETTES.standby.nodes),
      waves: new THREE.Color().copy(PALETTES.standby.waves),
    };

    let lerpedSpeedMult = 1.0;
    let lerpedAudioAmp = 0.0;
    let waveProgress = 0;
    let lastTime = performance.now();
    let rafId = null;

    function animate() {
      rafId = requestAnimationFrame(animate);

      const now = performance.now();
      const delta = Math.min((now - lastTime) * 0.001, 0.1);
      lastTime = now;
      const elapsed = now * 0.001;

      // Determine current dynamic state
      const rawState = stateRef.current;
      const isSpeakingState = speakingRef.current || rawState === 'speaking';
      const isListeningState = listeningRef.current || rawState === 'listening';
      const isProcessingState = rawState === 'thinking' || rawState === 'processing';

      if (isProcessingState) {
        targetWeights.set(0, 1, 0); // processing
      } else if (isSpeakingState) {
        targetWeights.set(0, 0, 1); // speaking
      } else {
        targetWeights.set(1, 0, 0); // standby
      }

      // Smooth state crossfade (approx 0.3s)
      currentWeights.lerp(targetWeights, Math.min(1.0, delta * 5.0));
      coreShaderMat.uniforms.uWeights.value.copy(currentWeights);

      // Target colors interpolation
      const targetPalette = isProcessingState
        ? PALETTES.processing
        : isSpeakingState
        ? PALETTES.speaking
        : isListeningState
        ? PALETTES.listening
        : PALETTES.standby;

      activeColors.ring.lerp(targetPalette.ring, Math.min(1.0, delta * 4.5));
      activeColors.nodes.lerp(targetPalette.nodes, Math.min(1.0, delta * 4.5));
      activeColors.waves.lerp(targetPalette.waves, Math.min(1.0, delta * 4.5));

      // Rotational speed multiplier (4.2x in processing)
      const targetSpeed = isProcessingState ? 4.2 : isSpeakingState ? 2.2 : 1.0;
      lerpedSpeedMult += (targetSpeed - lerpedSpeedMult) * Math.min(1.0, delta * 4.0);

      // Audio volume smoothing
      const rawAudio = (typeof window !== 'undefined' && typeof window.__novaMouth === 'number')
        ? window.__novaMouth
        : audioRef.current || 0;
      const targetAudio = Math.max(0, Math.min(1, rawAudio));
      lerpedAudioAmp += (targetAudio - lerpedAudioAmp) * Math.min(1.0, delta * 14.0);

      // ── 1. Pulse Central Core ──
      let pulse = 1.0;
      if (isProcessingState) {
        pulse = 1.0 + Math.sin(elapsed * 9.0) * 0.035;
      } else if (isSpeakingState) {
        pulse = 1.0 + (lerpedAudioAmp * 0.18) + Math.sin(elapsed * 5.0) * 0.02;
      } else {
        // Gentle rhythmic pulse for 'standby'
        pulse = 1.0 + Math.sin(elapsed * 1.8) * 0.03;
      }

      coreShaderMat.uniforms.uPulse.value = pulse;
      coreShaderMat.uniforms.uTime.value = elapsed;
      coreShaderMat.uniforms.uAudioAmp.value = lerpedAudioAmp;

      // ── 2. Update Multi-Axis 3D Tech Rings & Particle Nodes ──
      ringsData.forEach((ringItem, idx) => {
        const { cfg, rotatingGroup, ringMat, guideMat, nodeMat, nodeGeo, nodeAngles } = ringItem;

        // Multi-axis compound rotation
        const axisSpeed = cfg.baseSpeed * lerpedSpeedMult * (1.0 + (idx % 2 === 0 ? 0.2 : -0.2));
        rotatingGroup.rotateOnAxis(cfg.spinAxis, axisSpeed);

        ringMat.color.copy(activeColors.ring);
        ringMat.opacity = isProcessingState ? 0.7 : 0.45;
        guideMat.color.copy(activeColors.ring);

        // Move dynamic particle nodes
        const nodePosAttr = nodeGeo.attributes.position;
        const nodeArr = nodePosAttr.array;
        const nSpeed = cfg.nodeSpeed * lerpedSpeedMult;

        for (let k = 0; k < cfg.nodeCount; k++) {
          nodeAngles[k] += nSpeed;
          const a = nodeAngles[k];
          nodeArr[k * 3 + 0] = Math.cos(a) * cfg.radius;
          nodeArr[k * 3 + 1] = Math.sin(a) * cfg.radius;
          nodeArr[k * 3 + 2] = 0;
        }
        nodePosAttr.needsUpdate = true;

        nodeMat.color.copy(activeColors.nodes);
        nodeMat.size = isProcessingState ? 0.24 : 0.18;
      });

      // ── 3. Dynamic Radiating Equalizer Waves (Speaking State) ──
      const waveOpacityTarget = isSpeakingState ? 0.85 : 0.0;
      waveProgress += delta * (isSpeakingState ? (1.6 + lerpedAudioAmp * 2.2) : 0.8);

      waveRings.forEach((wRing) => {
        const prog = (waveProgress + wRing.phase) % 1.0;
        const waveRadius = 1.2 + prog * 3.8;
        wRing.mesh.scale.set(waveRadius, waveRadius, 1.0);

        const falloff = Math.sin(prog * Math.PI);
        wRing.mat.opacity = falloff * waveOpacityTarget * (0.3 + lerpedAudioAmp * 0.7);
        wRing.mat.color.copy(activeColors.waves);
      });

      // Render
      renderer.render(scene, camera);
    }

    rafId = requestAnimationFrame(animate);

    // ── Resize Observer ───────────────────────────────────────────────
    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const cr = entry.contentRect;
        if (cr.width > 0 && cr.height > 0) {
          width = cr.width;
          height = cr.height;
          camera.aspect = width / height;
          camera.updateProjectionMatrix();
          renderer.setSize(width, height);
        }
      }
    });
    resizeObserver.observe(container);

    // ── Memory Cleanup on Unmount ─────────────────────────────────────
    return () => {
      if (rafId) cancelAnimationFrame(rafId);
      resizeObserver.disconnect();

      corePlaneGeo.dispose();
      coreShaderMat.dispose();
      texStandby.dispose();
      texProc.dispose();
      texSpeak.dispose();
      spriteTexture.dispose();
      waveGeo.dispose();

      ringsData.forEach(({ ringMat, guideMat, nodeMat, nodeGeo }) => {
        ringMat.dispose();
        guideMat.dispose();
        nodeMat.dispose();
        nodeGeo.dispose();
      });

      waveRings.forEach(({ mat }) => mat.dispose());

      renderer.dispose();
      if (renderer.domElement && renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div
      ref={mountRef}
      className={`nova-3d-core-container ${className}`}
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        overflow: 'hidden',
        background: 'transparent',
        userSelect: 'none',
        pointerEvents: 'none',
        ...style,
      }}
    />
  );
}
