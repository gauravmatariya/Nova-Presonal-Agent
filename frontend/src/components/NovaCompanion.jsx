/**
 * NovaCompanion.jsx — NOVA ENGINE v7.0 (Conversational Physics & Task Bridge)
 * ----------------------------------------------------------------------
 */

import React, {
  useEffect, useRef, useImperativeHandle, forwardRef,
  useState, useCallback,
} from 'react';
import * as THREE from 'three';
import { GLTFLoader }    from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const BACKEND_CHAT_URL = 'http://localhost:8000/chat';

// --- Math helpers ---
const lerp  = (a, b, t) => a + (b - a) * t;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// --- VRM Shim ---
function vrmSetExpr(vrm, key, val) {
  if (!vrm) return;
  try {
    if (vrm.expressionManager) {
      vrm.expressionManager.setValue(key, val);
    } else if (vrm.blendShapeProxy) {
      const map0 = { aa: 'A', ih: 'I', ou: 'U', happy: 'Joy', blink: 'Blink', sad: 'Sorrow', angry: 'Angry', relaxed: 'Relaxed', surprised: 'Surprised' };
      vrm.blendShapeProxy.setValue(map0[key] ?? key, val);
    }
  } catch (_) {}
}

function vrmGetExpr(vrm, key) {
  if (!vrm) return 0;
  try {
    if (vrm.expressionManager) return vrm.expressionManager.getValue(key) ?? 0;
    if (vrm.blendShapeProxy) {
      const map0 = { aa: 'A', ih: 'I', ou: 'U', happy: 'Joy', blink: 'Blink', sad: 'Sorrow', angry: 'Angry', relaxed: 'Relaxed', surprised: 'Surprised' };
      return vrm.blendShapeProxy.getValue(map0[key] ?? key) ?? 0;
    }
  } catch (_) {}
  return 0;
}

const EMOTION_MAP = {
  smile:     { key: 'happy',     v: 1.0 },
  happy:     { key: 'happy',     v: 1.0 },
  blush:     { key: 'happy',     v: 0.75 },
  coy:       { key: 'relaxed',   v: 0.8 },
  relaxed:   { key: 'relaxed',   v: 0.9 },
  sad:       { key: 'sad',       v: 1.0 },
  angry:     { key: 'angry',     v: 1.0 },
  surprised: { key: 'surprised', v: 1.0 },
  neutral:   { key: null,        v: 0.0 },
};

function makeAudioCtx() {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return null;
  const ctx = new AudioContextClass();
  if (ctx.state === 'suspended') ctx.resume().catch(() => {});
  return ctx;
}

function base64ToArrayBuffer(base64) {
  const cleanB64 = base64.includes(',') ? base64.split(',')[1] : base64;
  const binaryString = window.atob(cleanB64);
  const bytes = new Uint8Array(binaryString.length);
  for (let i = 0; i < binaryString.length; i++) bytes[i] = binaryString.charCodeAt(i);
  return bytes.buffer;
}

// ====================================================================
// COMPONENT
// ====================================================================
const NovaCompanion = forwardRef(function NovaCompanion(
  { onLoaded, onError, onLoadProgress, onVoiceTranscript, onMessageReply, onMessageStart },
  ref
) {
  const R = useRef(null);
  const mountRef = useRef(null);

  const mouseRef   = useRef({ x: 0, y: 0 });
  const lookRef    = useRef({ x: 0, y: 0 });
  const mouthRef   = useRef(0);
  const blinkTimer = useRef(3 + Math.random() * 2);
  const isBlinking = useRef(false);
  const elapsedRef = useRef(0);
  const currentEmotionRef = useRef('neutral');
  const targetEmotionVals = useRef({ happy: 0, sad: 0, angry: 0, relaxed: 0, surprised: 0 });

  const recognitionRef = useRef(null);
  const isLiveModeRef  = useRef(false);

  const [loadPct,  setLoadPct]  = useState(0);
  const [loadErr,  setLoadErr]  = useState('');
  const [isLoaded, setIsLoaded] = useState(false);
  const [micState, setMicState] = useState('off');
  
  // Task UI State
  const [isPerformingTask, setIsPerformingTask] = useState(false);
  const [currentTask, setCurrentTask] = useState('');

  // Emotion Setter
  const setEmotionTarget = useCallback((emoKey) => {
    currentEmotionRef.current = emoKey;
    const normalizedKey = (emoKey || 'neutral').toLowerCase();
    const e = EMOTION_MAP[normalizedKey] ?? EMOTION_MAP.neutral;
    
    // Reset all targets
    Object.keys(targetEmotionVals.current).forEach(k => targetEmotionVals.current[k] = 0);
    if (e.key) targetEmotionVals.current[e.key] = e.v;
  }, []);

  // --- AUDIO ENGINE ---
  const playNovaAudio = useCallback(async (base64String, emotion = 'smile') => {
    if (!base64String) return;
    const E = R.current?.audio;
    if (!E) return;

    try {
      if (!E.ctx || E.ctx.state === 'closed') E.ctx = makeAudioCtx();
      if (E.ctx?.state === 'suspended') await E.ctx.resume();

      if (E.src) {
        try { E.src.onended = null; E.src.stop(); } catch (_) {}
      }

      setEmotionTarget(emotion);

      const arrayBuffer = base64ToArrayBuffer(base64String);
      const audioBuffer = await E.ctx.decodeAudioData(arrayBuffer.slice(0));

      if (!E.analyser) {
        const analyser = E.ctx.createAnalyser();
        analyser.fftSize = 512;
        analyser.smoothingTimeConstant = 0.8;
        E.analyser = analyser;
      }
      E.freqData = new Uint8Array(E.analyser.frequencyBinCount);

      const src = E.ctx.createBufferSource();
      src.buffer = audioBuffer;
      src.connect(E.analyser);
      E.analyser.connect(E.ctx.destination);
      E.src = src;
      E.speaking = true;

      return new Promise((resolve) => {
        src.onended = () => {
          E.speaking = false;
          E.src = null;
          setEmotionTarget('neutral');
          resolve();
        };
        src.start(0);
      });
    } catch (err) {
      console.error('[Nova Audio] Error:', err);
      if (E) E.speaking = false;
      setEmotionTarget('neutral');
    }
  }, [setEmotionTarget]);

  const stopAudio = useCallback(() => {
    const E = R.current?.audio;
    if (!E) return;
    try { if (E.src) { E.src.onended = null; E.src.stop(); } } catch (_) {}
    E.src = null;
    E.speaking = false;
    setEmotionTarget('neutral');
  }, [setEmotionTarget]);

  // --- BRAIN BRIDGE ---
  const sendMessage = useCallback(async (userMessage) => {
    if (!userMessage || !userMessage.trim()) return null;
    const trimmedMsg = userMessage.trim();
    onMessageStart?.(trimmedMsg);

    try {
      const response = await fetch(BACKEND_CHAT_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: trimmedMsg }),
      });

      if (!response.ok) throw new Error(`Backend error ${response.status}`);
      const data = await response.json();

      const replyText = data.text || '';
      const base64Audio = data.audio || data.audio_b64 || '';
      const emotion = data.emotion || 'smile';
      const action = data.action || 'none';

      // 2. THE BRAIN BRIDGE: Task Execution & Emotion parsing
      if (action && action !== 'none') {
        setIsPerformingTask(true);
        setCurrentTask(action);
        setTimeout(() => setIsPerformingTask(false), 4500);
      }

      const result = { text: replyText, audio: base64Audio, emotion: emotion, action: action };
      onMessageReply?.(result);

      if (base64Audio) {
        await playNovaAudio(base64Audio, emotion);
      } else {
        setEmotionTarget(emotion);
      }
      return result;
    } catch (err) {
      console.error('[Nova Engine] Error:', err);
      setEmotionTarget('sad');
      return null;
    }
  }, [playNovaAudio, setEmotionTarget, onMessageStart, onMessageReply]);

  useImperativeHandle(ref, () => ({
    sendMessage, playNovaAudio, stopAudio,
    setEmotion: setEmotionTarget,
    getVRM: () => R.current?.vrm ?? null,
    isReady: () => !!R.current?.vrm,
    startListening: () => { try { recognitionRef.current?.start(); } catch (_) {}; setMicState('listening'); },
    stopListening: () => { isLiveModeRef.current = false; try { recognitionRef.current?.stop(); } catch (_) {}; setMicState('off'); },
  }), [sendMessage, playNovaAudio, stopAudio, setEmotionTarget]);

  useEffect(() => {
    const onMouse = e => {
      mouseRef.current.x =  (e.clientX / window.innerWidth)  * 2 - 1;
      mouseRef.current.y = -(e.clientY / window.innerHeight) * 2 + 1;
    };
    window.addEventListener('mousemove', onMouse, { passive: true });
    return () => window.removeEventListener('mousemove', onMouse);
  }, []);

  // --- THREE.JS LIFECYCLE ---
  useEffect(() => {
    if (R.current) {
      if (mountRef.current && !mountRef.current.contains(R.current.renderer.domElement)) {
        mountRef.current.appendChild(R.current.renderer.domElement);
      }
      return;
    }

    const el = mountRef.current;
    if (!el) return;
    const W = el.clientWidth  || window.innerWidth;
    const H = el.clientHeight || window.innerHeight;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(26, W / H, 0.1, 100);
    camera.position.set(0, 1.52, 2.0);
    camera.lookAt(0, 1.3, 0);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
    renderer.setSize(W, H);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.35;
    
    el.appendChild(renderer.domElement);

    scene.add(new THREE.AmbientLight(0xffffff, 1.5));
    const keyLight = new THREE.DirectionalLight(0xfff4e0, 2.0); keyLight.position.set(1.5, 4.0, 3.0); scene.add(keyLight);
    const fillLight = new THREE.DirectionalLight(0xd0e8ff, 1.4); fillLight.position.set(-1.5, 2.0, 2.5); scene.add(fillLight);
    const rimLight = new THREE.PointLight(0x00ffff, 5.0, 8.0); rimLight.position.set(-2.0, 2.5, -1.8); scene.add(rimLight);
    const accentLight = new THREE.PointLight(0x9945ff, 3.0, 6.0); accentLight.position.set(2.0, 1.5, -1.5); scene.add(accentLight);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0, 1.3, 0);
    controls.enableDamping = true; controls.dampingFactor = 0.06;
    controls.minDistance = 0.4; controls.maxDistance = 9.0; controls.maxPolarAngle = Math.PI / 2 + 0.25;

    R.current = {
      renderer, scene, camera, controls,
      vrm: null, rafId: null, clock: new THREE.Clock(),
      audio: { ctx: null, analyser: null, src: null, freqData: null, speaking: false },
    };

    const onResize = () => {
      const w = el.clientWidth || window.innerWidth;
      const h = el.clientHeight || window.innerHeight;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener('resize', onResize);

    // --- CONVERSATIONAL PHYSICS ENGINE ---
    function tick() {
      const eng = R.current;
      if (!eng) return;
      eng.rafId = requestAnimationFrame(tick);
      
      const dt = clamp(eng.clock.getDelta(), 0.001, 0.05);
      elapsedRef.current += dt;
      const t = elapsedRef.current;
      controls.update();

      if (eng.vrm) {
        const { humanoid, expressionManager } = eng.vrm;
        const E = eng.audio;

        // 1. TRUE AUDIO-REACTIVE LIP-SYNC & CONVERSATIONAL BODY LANGUAGE
        let averageVolume = 0;
        if (E.speaking && E.analyser && E.freqData) {
          E.analyser.getByteFrequencyData(E.freqData);
          let sum = 0;
          for (let i = 0; i < E.freqData.length; i++) {
            sum += E.freqData[i];
          }
          averageVolume = sum / E.freqData.length;
        }

        // The Mouth (Lip-Sync)
        const mouthTarget = Math.min((averageVolume * 1.5) / 50, 1.0);
        mouthRef.current = THREE.MathUtils.lerp(mouthRef.current, mouthTarget, 0.3);

        if (expressionManager) {
          expressionManager.setValue('aa', mouthRef.current);
          expressionManager.setValue('ih', mouthRef.current * 0.5);
          expressionManager.setValue('ou', mouthRef.current * 0.3);
        } else {
          vrmSetExpr(eng.vrm, 'aa', mouthRef.current);
          vrmSetExpr(eng.vrm, 'ih', mouthRef.current * 0.5);
          vrmSetExpr(eng.vrm, 'ou', mouthRef.current * 0.3);
        }

        // Emotion Lerp
        const currentVals = {
          happy: vrmGetExpr(eng.vrm, 'happy'),
          sad: vrmGetExpr(eng.vrm, 'sad'),
          angry: vrmGetExpr(eng.vrm, 'angry'),
          relaxed: vrmGetExpr(eng.vrm, 'relaxed'),
          surprised: vrmGetExpr(eng.vrm, 'surprised')
        };
        
        Object.keys(currentVals).forEach(key => {
          let target = targetEmotionVals.current[key];
          // Keep persistent subtle smile if speaking and target is 0
          if (key === 'happy' && target === 0 && E.speaking) target = 0.25;
          if (key === 'happy' && target === 0 && !E.speaking) target = 0.15;
          vrmSetExpr(eng.vrm, key, THREE.MathUtils.lerp(currentVals[key], target, 0.15));
        });

        // The Body (Speaking Animation vs Idle)
        const spine      = humanoid?.getNormalizedBoneNode('spine');
        const chest      = humanoid?.getNormalizedBoneNode('chest');
        const upperChest = humanoid?.getNormalizedBoneNode('upperChest');
        const neck       = humanoid?.getNormalizedBoneNode('neck');
        const head       = humanoid?.getNormalizedBoneNode('head');
        const hips       = humanoid?.getNormalizedBoneNode('hips');
        
        // Mouse look base
        lookRef.current.x = lerp(lookRef.current.x, mouseRef.current.y * 0.20, 0.06);
        lookRef.current.y = lerp(lookRef.current.y, mouseRef.current.x * -0.32, 0.06);

        // Reset procedural rotations for this frame to avoid additive drift
        if (chest) chest.rotation.set(0,0,0);
        if (upperChest) upperChest.rotation.set(0,0,0);
        if (spine) spine.rotation.set(0,0,0);
        if (neck) neck.rotation.set(0,0,0);
        if (head) head.rotation.set(0,0,0);
        if (hips) hips.rotation.set(0,0,0);

        if (averageVolume > 10) {
          // Actively speaking - Conversational Body Language
          if (head) {
            head.rotation.x = lookRef.current.x * 0.65 + Math.sin(t * 3) * (averageVolume / 500);
            head.rotation.y = lookRef.current.y * 0.65;
          }
          if (spine) {
            spine.rotation.z = Math.sin(t * 2) * (averageVolume / 600);
            spine.rotation.y = Math.sin(t * 1.5) * 0.02; // slight sway
          }
          if (neck) {
            neck.rotation.x = lookRef.current.x * 0.35;
            neck.rotation.y = lookRef.current.y * 0.35;
          }
        } else {
          // Idle breathing
          const breathCycle = Math.sin(t * 1.5);
          if (chest)      chest.rotation.x      = breathCycle * 0.020;
          if (upperChest) upperChest.rotation.x = breathCycle * 0.012;
          if (spine)      spine.rotation.x      = breathCycle * 0.008;
          if (spine)      spine.rotation.y      = Math.sin(t * 0.8) * 0.010;
          if (hips)       hips.rotation.z       = Math.sin(t * 0.45) * 0.004;

          if (head) {
            head.rotation.x = lookRef.current.x * 0.65;
            head.rotation.y = lookRef.current.y * 0.65;
          }
          if (neck) {
            neck.rotation.x = lookRef.current.x * 0.35 + Math.sin(t * 3.7) * 0.003 + Math.sin(t * 1.5 + Math.PI) * 0.01;
            neck.rotation.y = lookRef.current.y * 0.35 + Math.sin(t * 2.9) * 0.002;
          }
        }

        // Arm micro-sway (Resting pose is preserved)
        const lArm  = humanoid?.getNormalizedBoneNode('leftUpperArm');
        const rArm  = humanoid?.getNormalizedBoneNode('rightUpperArm');
        const lLArm = humanoid?.getNormalizedBoneNode('leftLowerArm');
        const rLArm = humanoid?.getNormalizedBoneNode('rightLowerArm');
        if (lArm)  lArm.rotation.z  =  1.2 + Math.sin(t * 0.55) * 0.016;
        if (rArm)  rArm.rotation.z  = -1.2 - Math.sin(t * 0.55 + 0.4) * 0.016;
        if (lLArm) lLArm.rotation.x = -0.14;
        if (rLArm) rLArm.rotation.x = -0.14;

        // Blinking
        blinkTimer.current -= dt;
        if (blinkTimer.current <= 0 && !isBlinking.current) {
          isBlinking.current = true;
          vrmSetExpr(eng.vrm, 'blink', 1.0);
          setTimeout(() => { vrmSetExpr(eng.vrm, 'blink', 0.0); isBlinking.current = false; }, 110 + Math.random() * 60);
          blinkTimer.current = 3.0 + Math.random() * 2.5;
        }

        eng.vrm.update(dt);
      }

      renderer.render(scene, camera);
    }
    requestAnimationFrame(tick);

    // Load VRM
    const loader = new GLTFLoader();
    loader.register(parser => new VRMLoaderPlugin(parser));
    loader.load('/models/nova.vrm', gltf => {
      const vrm = gltf.userData.vrm;
      if (!vrm) return;
      vrm.scene.traverse(o => { o.frustumCulled = false; });
      vrm.scene.rotation.y = Math.PI;
      try { VRMUtils.resetPose(vrm); } catch (_) {}
      
      const setB = (name, fn) => { const b = vrm.humanoid?.getNormalizedBoneNode(name); if (b) fn(b); };
      setB('leftUpperArm',  b => { b.rotation.z =  1.2; b.rotation.x = 0.08; });
      setB('rightUpperArm', b => { b.rotation.z = -1.2; b.rotation.x = 0.08; });
      setB('leftLowerArm',  b => { b.rotation.x = -0.14; });
      setB('rightLowerArm', b => { b.rotation.x = -0.14; });

      scene.add(vrm.scene);
      R.current.vrm = vrm;
      setIsLoaded(true);
      onLoaded?.(vrm);
    });
    return () => window.removeEventListener('resize', onResize);
  }, []);

  return (
    <>
      <div ref={mountRef} style={{ position: 'fixed', inset: 0, zIndex: 0 }} />
      
      {/* 2. THE BRAIN BRIDGE - TASK UI SYNC */}
      {isPerformingTask && (
        <div style={{
          position: 'fixed',
          top: '20%',
          left: '50%',
          transform: 'translate(-50%, -50%)',
          zIndex: 9999,
          pointerEvents: 'none',
          display: 'flex',
          alignItems: 'center',
          gap: 16,
          background: 'rgba(0, 10, 20, 0.85)',
          border: '1.5px solid #00e5ff',
          borderRadius: 8,
          padding: '16px 24px',
          boxShadow: '0 0 30px rgba(0, 229, 255, 0.4), inset 0 0 10px rgba(0, 229, 255, 0.2)',
          backdropFilter: 'blur(10px)',
          animation: 'novaOsFlash 0.3s ease-out, novaOsPulse 2s infinite',
        }}>
          <div style={{
            width: 24, height: 24,
            border: '2px solid #10ffaa',
            borderTopColor: 'transparent',
            borderRadius: '50%',
            animation: 'novaOsSpin 1s linear infinite'
          }} />
          <span style={{
            fontFamily: 'Orbitron, sans-serif',
            fontSize: '1rem',
            color: '#00e5ff',
            letterSpacing: '0.1em',
            textShadow: '0 0 8px rgba(0,229,255,0.8)'
          }}>
            NOVA OS: EXECUTING COMMAND <span style={{ color: '#10ffaa' }}>&rarr; [{currentTask.toUpperCase()}]</span>
          </span>
        </div>
      )}


      <style>{`
        @keyframes novaOsFlash {
          0% { opacity: 0; transform: translate(-50%, -60%) scale(0.9); }
          100% { opacity: 1; transform: translate(-50%, -50%) scale(1); }
        }
        @keyframes novaOsPulse {
          0%, 100% { box-shadow: 0 0 30px rgba(0, 229, 255, 0.4); }
          50% { box-shadow: 0 0 50px rgba(0, 229, 255, 0.7); }
        }
        @keyframes novaOsSpin {
          100% { transform: rotate(360deg); }
        }
      `}</style>
    </>
  );
});

export default NovaCompanion;
