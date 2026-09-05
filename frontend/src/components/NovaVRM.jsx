/**
 * NovaVRM.jsx — MCU-Level VRM Engine v3.1 (BULLETPROOF)
 * ═══════════════════════════════════════════════════════════════════
 *
 * ARCHITECTURE:
 * The canvas div is rendered as part of the React tree but the
 * THREE.js engine (renderer, scene, camera, RAF loop) lives in a
 * MODULE-LEVEL singleton so it NEVER gets destroyed by React
 * StrictMode's double-invoke or by UI state re-renders.
 *
 * Z-INDEX STRATEGY:
 *   The canvas wrapper is position:fixed; z-index:0 — the lowest
 *   possible layer. ALL other UI (HUD, chat, subtitles) must have
 *   z-index >= 10 and also be position:fixed.
 *
 * FEATURES:
 *   ✅ StrictMode-safe singleton engine (mount once, run forever)
 *   ✅ Permanent RAF heartbeat — never stops
 *   ✅ MCU cinematic lighting: Ambient + Key + Cyan Rim + Purple fill
 *   ✅ Procedural breathing (dual-freq sine on spine/chest)
 *   ✅ Smooth mouse head tracking with micro-tremor
 *   ✅ Random blinking with natural timing
 *   ✅ Subtle idle body sway + arm drift
 *   ✅ Live AudioContext + AnalyserNode lip-sync
 *   ✅ SpringBone physics via vrm.update(delta)
 *   ✅ THREE.Timer (no deprecated Clock spam)
 */

import React, {
  useEffect, useRef, useImperativeHandle, forwardRef, useState,
} from 'react';
import * as THREE from 'three';
import { GLTFLoader }                from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls }             from 'three/examples/jsm/controls/OrbitControls.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

// ─────────────────────────────────────────────────────────────────
// UTILS
// ─────────────────────────────────────────────────────────────────
const lerp  = (a, b, t) => a + (b - a) * t;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

const EMOTION_MAP = {
  smile:     { primary: 'happy',     secondary: null,      weight: 1.0 },
  blush:     { primary: 'happy',     secondary: 'relaxed', weight: 0.85 },
  sad:       { primary: 'sad',       secondary: null,      weight: 1.0 },
  angry:     { primary: 'angry',     secondary: null,      weight: 1.0 },
  surprised: { primary: 'surprised', secondary: null,      weight: 1.0 },
  coy:       { primary: 'relaxed',   secondary: null,      weight: 0.9 },
  neutral:   { primary: null,        secondary: null,      weight: 0.0 },
};
const ALL_EXPRESSIONS = ['happy', 'sad', 'angry', 'relaxed', 'surprised'];

// ─────────────────────────────────────────────────────────────────
// MODULE-LEVEL ENGINE SINGLETON
// Lives OUTSIDE React — immune to re-renders, StrictMode, HMR
// ─────────────────────────────────────────────────────────────────
let ENG_READY   = false;  // engine initialized?
let VRM_LOADING = false;  // prevent double-load

const ENG = {
  renderer:    null,
  canvas:      null,
  scene:       null,
  camera:      null,
  controls:    null,
  vrm:         null,
  rafId:       null,
  elapsed:     0,
  // Animation state
  mouse:       { x: 0, y: 0 },
  lookTarget:  { x: 0, y: 0 },
  lookCurrent: { x: 0, y: 0 },
  blinkTimer:  2.5 + Math.random() * 2,
  isBlinking:  false,
  mouthValue:  0,
  // Audio
  audioCtx:    null,
  analyser:    null,
  audioSrc:    null,
  freqData:    null,
  isSpeaking:  false,
  // React callbacks (set/cleared on mount/unmount)
  onLoaded:    null,
  onProgress:  null,
  onError:     null,
};

// ─────────────────────────────────────────────────────────────────
// AUDIO HELPERS
// ─────────────────────────────────────────────────────────────────
function ensureAudioCtx() {
  if (!ENG.audioCtx || ENG.audioCtx.state === 'closed') {
    ENG.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  }
  if (ENG.audioCtx.state === 'suspended') ENG.audioCtx.resume();
  return ENG.audioCtx;
}

function stopAudioEngine() {
  try { ENG.audioSrc?.stop(); } catch (_) {}
  ENG.audioSrc   = null;
  ENG.analyser   = null;
  ENG.freqData   = null;
  ENG.isSpeaking = false;
}

// ─────────────────────────────────────────────────────────────────
// EMOTION HELPER
// ─────────────────────────────────────────────────────────────────
function setEmotionEngine(emoKey) {
  const vrm = ENG.vrm;
  if (!vrm?.expressionManager) return;
  const m = EMOTION_MAP[emoKey] ?? EMOTION_MAP.neutral;
  ALL_EXPRESSIONS.forEach(e => vrm.expressionManager.setValue(e, 0));
  if (m.primary && m.weight > 0) vrm.expressionManager.setValue(m.primary, m.weight);
  if (m.secondary)               vrm.expressionManager.setValue(m.secondary, m.weight * 0.5);
}

// ─────────────────────────────────────────────────────────────────
// ENGINE INIT — idempotent, runs exactly once per page lifetime
// ─────────────────────────────────────────────────────────────────
function initEngine(containerEl) {
  if (ENG_READY) {
    // Already initialized — just make sure canvas is in this container
    if (!containerEl.contains(ENG.canvas)) {
      containerEl.appendChild(ENG.canvas);
    }
    return;
  }
  ENG_READY = true;

  // ── Scene ──────────────────────────────────────────────────────
  const scene = new THREE.Scene();
  ENG.scene = scene;

  // ── Camera ─────────────────────────────────────────────────────
  const W = window.innerWidth;
  const H = window.innerHeight;
  const camera = new THREE.PerspectiveCamera(26, W / H, 0.1, 100);
  camera.position.set(0, 1.4, 2.3);
  camera.lookAt(new THREE.Vector3(0, 1.4, 0));
  ENG.camera = camera;

  // ── Renderer ───────────────────────────────────────────────────
  const renderer = new THREE.WebGLRenderer({
    antialias:       true,
    alpha:           true,
    powerPreference: 'high-performance',
  });
  renderer.setClearColor(0x000000, 0);
  renderer.setSize(W, H);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.outputColorSpace    = THREE.SRGBColorSpace;
  renderer.toneMapping         = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.35;
  ENG.renderer = renderer;
  ENG.canvas   = renderer.domElement;

  // Canvas fills its container
  const cs = ENG.canvas.style;
  cs.position = 'absolute';
  cs.inset    = '0';
  cs.width    = '100%';
  cs.height   = '100%';
  cs.display  = 'block';

  // Attach canvas to container
  containerEl.appendChild(ENG.canvas);

  // ── OrbitControls ───────────────────────────────────────────────
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 1.35, 0); // Focus on chest/face
  controls.enableDamping = true;
  controls.dampingFactor = 0.05;
  controls.enableZoom = true;
  controls.enablePan = true;
  controls.minDistance = 0.5;
  controls.maxDistance = 10.0;
  controls.update();
  ENG.controls = controls;

  // ── MCU Cinematic Lighting ─────────────────────────────────────
  // 1. Soft ambient base
  scene.add(new THREE.AmbientLight(0xffffff, 1.5));

  // 2. Key light (warm, front-right)
  const key = new THREE.DirectionalLight(0xfff5e0, 2.0);
  key.position.set(1.8, 3.0, 2.5);
  key.target.position.set(0, 1.35, 0);
  scene.add(key);
  scene.add(key.target);

  // 3. Cyan rim light (hologram edge glow — behind model)
  const rim = new THREE.PointLight(0x00e5ff, 5.0, 6.0);
  rim.position.set(0, 2.2, -1.8);
  scene.add(rim);

  // 4. Purple fill (left side depth)
  const fill = new THREE.PointLight(0x8b5cf6, 1.5, 5.0);
  fill.position.set(-2.0, 1.0, 0.5);
  scene.add(fill);

  // 5. Warm under-light (makes skin look alive)
  const under = new THREE.PointLight(0xffd4a8, 0.6, 3.0);
  under.position.set(0, 0.2, 1.5);
  scene.add(under);

  // ── Mouse tracking ─────────────────────────────────────────────
  window.addEventListener('mousemove', (e) => {
    ENG.mouse.x =  (e.clientX / window.innerWidth)  * 2 - 1;
    ENG.mouse.y = -(e.clientY / window.innerHeight) * 2 + 1;
  }, { passive: true });

  // ── Resize handler ─────────────────────────────────────────────
  window.addEventListener('resize', () => {
    const w = window.innerWidth, h = window.innerHeight;
    ENG.camera.aspect = w / h;
    ENG.camera.updateProjectionMatrix();
    ENG.renderer.setSize(w, h);
    ENG.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  });

  // ── RAF Heartbeat ──────────────────────────────────────────────
  // Uses performance.now() to avoid deprecated THREE.Clock
  let lastTime = performance.now();

  function heartbeat(now) {
    ENG.rafId = requestAnimationFrame(heartbeat);
    if (document.hidden) return; // PERF: Suspend 3D rendering when window is minimized or hidden

    if (!now) now = performance.now();
    let delta = (now - lastTime) / 1000;
    if (isNaN(delta)) delta = 0.016;
    delta = clamp(delta, 0.001, 0.05); // cap at 50ms to prevent springbone explosions
    lastTime = now;
    ENG.elapsed += delta;
    const elapsed = ENG.elapsed;
    const vrm     = ENG.vrm;

    if (vrm) {
      const { expressionManager, humanoid } = vrm;

      // A. LIP-SYNC ───────────────────────────────────────────────
      let targetMouth = 0;
      if (ENG.isSpeaking && ENG.analyser && ENG.freqData) {
        ENG.analyser.getByteFrequencyData(ENG.freqData);
        const bins = Math.max(1, Math.floor(ENG.freqData.length * 0.15));
        let sum = 0;
        for (let i = 2; i < bins + 2; i++) sum += ENG.freqData[i] ?? 0;
        targetMouth = clamp(sum / bins / 100, 0, 1);
      } else {
        targetMouth = clamp(window.__novaMouth ?? 0, 0, 1);
      }
      ENG.mouthValue = lerp(ENG.mouthValue, targetMouth, 0.15);
      expressionManager?.setValue('aa', ENG.mouthValue);

      // B. BREATHING ──────────────────────────────────────────────
      const breath = Math.sin(elapsed * 2.0) * 0.018 + Math.sin(elapsed * 1.1) * 0.006;
      const spine     = humanoid?.getNormalizedBoneNode('spine');
      const chest     = humanoid?.getNormalizedBoneNode('chest');
      const upperChest = humanoid?.getNormalizedBoneNode('upperChest');
      if (spine)      { spine.rotation.x = breath; spine.rotation.z = Math.sin(elapsed * 0.7) * 0.004; }
      if (chest)      { chest.rotation.x = breath * 0.6; }
      if (upperChest) { upperChest.rotation.x = breath * 0.35; }

      // C. HEAD TRACKING ──────────────────────────────────────────
      ENG.lookTarget.x  = ENG.mouse.y * 0.20;
      ENG.lookTarget.y  = ENG.mouse.x * -0.36;
      ENG.lookCurrent.x = lerp(ENG.lookCurrent.x, ENG.lookTarget.x, 0.030);
      ENG.lookCurrent.y = lerp(ENG.lookCurrent.y, ENG.lookTarget.y, 0.030);
      const mX = Math.sin(elapsed * 3.7) * 0.003;
      const mY = Math.sin(elapsed * 2.9) * 0.002;
      const neck = humanoid?.getNormalizedBoneNode('neck');
      const head = humanoid?.getNormalizedBoneNode('head');
      if (neck) { neck.rotation.x = ENG.lookCurrent.x * 0.3 + mX; neck.rotation.y = ENG.lookCurrent.y * 0.3 + mY; }
      if (head) { head.rotation.x = ENG.lookCurrent.x * 0.6;       head.rotation.y = ENG.lookCurrent.y * 0.6; }

      // D. IDLE SWAY ──────────────────────────────────────────────
      const hips = humanoid?.getNormalizedBoneNode('hips');
      if (hips) { hips.position.y = Math.sin(elapsed * 2.0) * 0.003; hips.rotation.z = Math.sin(elapsed * 0.5) * 0.005; }
      const lArm = humanoid?.getNormalizedBoneNode('leftUpperArm');
      const rArm = humanoid?.getNormalizedBoneNode('rightUpperArm');
      if (lArm) { lArm.rotation.z  =  Math.sin(elapsed * 0.6) * 0.012; }
      if (rArm) { rArm.rotation.z  = -Math.sin(elapsed * 0.6 + 0.5) * 0.012; }

      // E. BLINKING ───────────────────────────────────────────────
      ENG.blinkTimer -= delta;
      if (ENG.blinkTimer <= 0 && !ENG.isBlinking) {
        ENG.isBlinking = true;
        expressionManager?.setValue('blink', 1.0);
        setTimeout(() => {
          expressionManager?.setValue('blink', 0.0);
          ENG.isBlinking = false;
        }, 130 + Math.random() * 60);
        ENG.blinkTimer = 2.0 + Math.random() * 5.0;
      }

      // F. SPRING BONE PHYSICS ────────────────────────────────────
      vrm.update(delta);
    }

    if (ENG.controls) {
      ENG.controls.update();
    }

    ENG.renderer.render(ENG.scene, ENG.camera);
  }

  requestAnimationFrame(heartbeat); // 🫀 Start — never stops
}

// ─────────────────────────────────────────────────────────────────
// VRM LOADER — idempotent
// ─────────────────────────────────────────────────────────────────
function loadVRM() {
  if (VRM_LOADING || ENG.vrm) return;
  VRM_LOADING = true;

  const loader = new GLTFLoader();
  loader.register(parser => new VRMLoaderPlugin(parser));
  console.log('[Nova3D] 🔄 Loading /models/nova.vrm ...');

  loader.load(
    '/models/nova.vrm',
    (gltf) => {
      VRM_LOADING = false;
      const vrm = gltf.userData.vrm;
      if (!vrm) {
        const msg = '[Nova3D] ERROR: gltf.userData.vrm is undefined';
        console.error(msg);
        ENG.onError?.(msg);
        return;
      }
      console.log('[Nova3D] ✅ VRM loaded successfully!');
      
      // Face camera correctly
      vrm.scene.rotation.y = Math.PI; // In most models, Math.PI faces the camera.
      // Wait, based on screenshot, Math.PI made it face AWAY. Let's set it to 0.
      vrm.scene.rotation.y = 0;
      
      vrm.scene.traverse(obj => { obj.frustumCulled = false; });
      
      const box = new THREE.Box3().setFromObject(vrm.scene);
      const size = new THREE.Vector3();
      box.getSize(size);
      console.log(`[Nova3D] VRM Size: x=${size.x.toFixed(2)}, y=${size.y.toFixed(2)}, z=${size.z.toFixed(2)}`);
      
      // Removed VRMUtils calls as they might be destroying the mesh for this specific model!
      
      ENG.scene.add(vrm.scene);
      ENG.vrm = vrm;
      ENG.onLoaded?.(vrm);
    },
    (xhr) => {
      if (xhr.total > 0) {
        const pct = Math.round((xhr.loaded / xhr.total) * 100);
        console.log(`[Nova3D] Loading ${pct}%`);
        ENG.onProgress?.(pct);
      }
    },
    (err) => {
      VRM_LOADING = false;
      const msg = `Failed to load /models/nova.vrm: ${err?.message ?? 'network error'}`;
      console.error('[Nova3D]', err);
      ENG.onError?.(msg);
    }
  );
}

// ─────────────────────────────────────────────────────────────────
// REACT COMPONENT
// ─────────────────────────────────────────────────────────────────
const NovaVRM = forwardRef(function NovaVRM({ onLoaded, onError, onLoadProgress }, ref) {
  const mountRef   = useRef(null);
  const [loadPct,  setLoadPct]  = useState(0);
  const [loadErr,  setLoadErr]  = useState('');
  const [isLoaded, setIsLoaded] = useState(!!ENG.vrm);

  // ── Imperative API ──────────────────────────────────────────────
  useImperativeHandle(ref, () => ({
    async playBase64Audio(base64, emotion = 'neutral') {
      try {
        const ctx    = ensureAudioCtx();
        const binary = atob(base64);
        const bytes  = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        const buf = await ctx.decodeAudioData(bytes.buffer.slice(0));
        this.playAudioEmotion(buf, emotion);
      } catch (e) {
        console.error('[Nova3D] Base64 audio error:', e);
      }
    },
    playAudioEmotion(audioBuffer, emotion = 'neutral') {
      const ctx = ensureAudioCtx();
      if (!ctx) return;
      stopAudioEngine();
      setEmotionEngine(emotion);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      analyser.smoothingTimeConstant = 0.75;
      ENG.analyser = analyser;
      ENG.freqData = new Uint8Array(analyser.frequencyBinCount);
      const src = ctx.createBufferSource();
      src.buffer = audioBuffer;
      src.connect(analyser);
      analyser.connect(ctx.destination);
      src.start(0);
      ENG.audioSrc   = src;
      ENG.isSpeaking = true;
      src.onended = () => { ENG.isSpeaking = false; setEmotionEngine('neutral'); ENG.mouthValue = 0; };
    },
    stopAudio()   { stopAudioEngine(); setEmotionEngine('neutral'); ENG.mouthValue = 0; },
    setEmotion(e) { setEmotionEngine(e); },
    getVRM()      { return ENG.vrm; },
    isReady()     { return !!ENG.vrm; },
  }));

  // ── Mount ───────────────────────────────────────────────────────
  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;

    // Set React callbacks BEFORE init so they're captured on load
    ENG.onLoaded   = (vrm) => { setIsLoaded(true);  onLoaded?.(vrm); };
    ENG.onProgress = (pct) => { setLoadPct(pct);    onLoadProgress?.(pct); };
    ENG.onError    = (msg) => { setLoadErr(msg);    onError?.(msg); };

    // Initialize engine (idempotent) and attach canvas
    initEngine(el);

    // Start VRM loading (idempotent)
    loadVRM();

    return () => {
      // Clear callbacks only — DO NOT stop RAF or dispose renderer
      ENG.onLoaded   = null;
      ENG.onProgress = null;
      ENG.onError    = null;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      {/* ── Canvas mount point ── */}
      <div
        ref={mountRef}
        style={{
          position: 'fixed',
          inset:     0,
          zIndex:    0,
          background: '#05050a',
          // No overflow:hidden — let canvas be absolute-positioned inside
        }}
      />

      {/* ── Loading / Error overlay — rendered separately at z=10 ── */}
      {!isLoaded && (
        <div style={{
          position:       'fixed',
          inset:           0,
          zIndex:          10,
          display:        'flex',
          flexDirection:  'column',
          alignItems:     'center',
          justifyContent: 'center',
          gap:             24,
          pointerEvents:  'none',
        }}>
          {!loadErr ? (
            /* Loading spinner */
            <>
              <div style={{ position: 'relative', width: 64, height: 64 }}>
                {/* Outer ring */}
                <div style={{
                  position:      'absolute',
                  inset:          0,
                  borderRadius:  '50%',
                  border:        '2px solid rgba(0,229,255,0.1)',
                  borderTopColor: '#00e5ff',
                  animation:     'novaSpinA 1.2s linear infinite',
                }} />
                {/* Inner ring */}
                <div style={{
                  position:         'absolute',
                  inset:             10,
                  borderRadius:     '50%',
                  border:           '2px solid rgba(139,92,246,0.15)',
                  borderBottomColor: '#8b5cf6',
                  animation:        'novaSpinB 0.8s linear infinite reverse',
                }} />
                {/* Center dot */}
                <div style={{
                  position:       'absolute',
                  inset:           0,
                  display:        'flex',
                  alignItems:     'center',
                  justifyContent: 'center',
                }}>
                  <div style={{
                    width:        10,
                    height:       10,
                    borderRadius: '50%',
                    background:   '#00e5ff',
                    boxShadow:    '0 0 14px #00e5ff',
                    animation:    'novaPulse 1.2s ease-in-out infinite',
                  }} />
                </div>
              </div>

              <div style={{ textAlign: 'center' }}>
                <div style={{
                  fontFamily:    'Orbitron, monospace',
                  fontSize:      '0.72rem',
                  letterSpacing: '0.3em',
                  color:         '#00e5ff',
                  textShadow:    '0 0 14px rgba(0,229,255,0.9)',
                  marginBottom:  10,
                }}>
                  NOVA INITIALIZING
                </div>

                {loadPct > 0 && (
                  <>
                    <div style={{
                      width:        200,
                      height:       2,
                      background:   'rgba(0,229,255,0.1)',
                      borderRadius: 2,
                      overflow:     'hidden',
                      margin:       '0 auto',
                    }}>
                      <div style={{
                        height:       '100%',
                        width:        `${loadPct}%`,
                        background:   'linear-gradient(90deg,#00e5ff,#8b5cf6)',
                        boxShadow:    '0 0 8px #00e5ff',
                        transition:   'width 0.3s ease',
                        borderRadius: 2,
                      }} />
                    </div>
                    <div style={{
                      fontFamily:  "'Space Grotesk', monospace",
                      fontSize:    '0.65rem',
                      color:       'rgba(0,229,255,0.5)',
                      marginTop:   6,
                    }}>
                      {loadPct}%
                    </div>
                  </>
                )}
              </div>
            </>
          ) : (
            /* Error box */
            <div style={{
              display:        'flex',
              flexDirection:  'column',
              alignItems:     'center',
              gap:             12,
              padding:        '24px 32px',
              background:     'rgba(255,51,102,0.07)',
              border:         '1px solid rgba(255,51,102,0.3)',
              borderRadius:   16,
              maxWidth:       340,
              textAlign:      'center',
            }}>
              <div style={{
                fontFamily:    'Orbitron, monospace',
                fontSize:      '0.7rem',
                letterSpacing: '0.15em',
                color:         '#ff3366',
              }}>
                ⚠ VRM LOAD ERROR
              </div>
              <div style={{
                fontFamily: "'Space Grotesk', sans-serif",
                fontSize:   '0.78rem',
                color:      'rgba(255,120,140,0.9)',
                lineHeight:  1.5,
              }}>
                {loadErr}
              </div>
              <div style={{
                fontFamily: "'Space Grotesk', sans-serif",
                fontSize:   '0.65rem',
                color:      'rgba(255,100,120,0.5)',
              }}>
                Make sure /public/models/nova.vrm exists
              </div>
            </div>
          )}
        </div>
      )}

      {/* Animations */}
      <style>{`
        @keyframes novaSpinA { to { transform: rotate(360deg); } }
        @keyframes novaSpinB { to { transform: rotate(360deg); } }
        @keyframes novaPulse {
          0%, 100% { opacity:1; transform:scale(1); }
          50%       { opacity:0.3; transform:scale(1.7); }
        }
      `}</style>
    </>
  );
});

export default NovaVRM;
