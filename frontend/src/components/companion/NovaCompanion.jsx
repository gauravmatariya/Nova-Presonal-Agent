/**
 * NovaCompanion.jsx — NOVA CONVERSATIONAL ANIMATION ENGINE v2.0
 * ══════════════════════════════════════════════════════════════════
 *
 * PURPOSE:
 *   Complete 3D animation engine for Nova VRM model.
 *   Loads /models/nova.vrm, creates the Three.js scene,
 *   establishes cinematic lighting, and runs a full layered
 *   procedural animation stack every frame:
 *
 *   1. vrm.update(delta)        — SpringBone physics (required)
 *   2. applyBreathing()         — chest/spine sine wave
 *   3. applyLipSync()           — mouth driven by audio amplitude
 *   4. applyBlink()             — natural random blink intervals
 *   5. applyEyeGaze()           — soft saccades + camera eye contact
 *   6. applyHeadMotion()        — nods/tilts during speech, idle drift
 *   7. applyBodySway()          — subtle spine lateral sway
 *   8. applyArmGestures()       — expressive hand gestures while speaking
 *   9. applyEmotion()           — smooth expression weight lerping
 *
 * INTEGRATION BRIDGE:
 *   window.__novaMouth  (0-1)   — set by voice.js amplitude polling
 *   window.__novaState          — 'idle' | 'speaking' | 'listening'
 *
 * Three.js: ^0.185.x  |  @pixiv/three-vrm: ^3.5.x  |  React: ^19.x
 */

import React, {
  useEffect, useRef, useImperativeHandle, forwardRef, useState,
} from 'react';
import * as THREE from 'three';
import { GLTFLoader }                from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls }             from 'three/examples/jsm/controls/OrbitControls.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { resolveNovaVrmPath } from '../../services/vrmResolver.js';

// ══════════════════════════════════════════════════════════════════
// UTILITIES
// ══════════════════════════════════════════════════════════════════

const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
const rand = (min, max) => min + Math.random() * (max - min);

// ══════════════════════════════════════════════════════════════════
// MODULE-LEVEL ENGINE SINGLETON
// ══════════════════════════════════════════════════════════════════

let _engineReady = false;
let _vrmLoading  = false;

const ENG = {
  renderer: null,
  canvas:   null,
  scene:    null,
  camera:   null,
  controls: null,
  clock:    null,
  vrm:      null,
  rafId:    null,
  elapsed:  0,
  onLoaded:   null,
  onError:    null,
  onProgress: null,

  anim: {
    // Lip sync
    mouthCurrent: 0,
    mouthTarget:  0,

    // Blinking
    blinkCurrent: 0,
    blinkTarget:  0,
    blinkPhase:   'open',
    blinkHoldTimer: 0,
    nextBlinkAt:  2.5,

    // Eye gaze (radians offset)
    gazeX: 0, gazeY: 0,
    gazeTargetX: 0, gazeTargetY: 0,
    nextGazeAt: 3.0,

    // Head motion (radians)
    headPitch: 0, headRoll: 0, headYaw: 0,
    headPitchTarget: 0, headRollTarget: 0, headYawTarget: 0,
    nextHeadAt: 2.5,

    // Arm gestures
    gesturePhase: 'rest',
    gestureTimer: 0,
    nextGestureAt: 3.0,
    lUpperArmLift: 0, rUpperArmLift: 0,
    lForearmOut: 0,   rForearmOut: 0,
    lHandTwist: 0,    rHandTwist: 0,

    // Emotion
    emotionKey: 'neutral',
    prevEmotionKey: null,
    emotionWeight: 0,
    prevEmotionWeight: 0,

    // Audio
    audioCtx: null,
    audioSource: null,
    analyser: null,
    ampData: null,
    ampTimer: null,
  },
};

// VRM expression name map
const EMOTION_MAP = {
  smile:     'happy',
  blush:     'happy',
  sad:       'sad',
  angry:     'angry',
  surprised: 'surprised',
  coy:       'relaxed',
  neutral:   null,
  thinking:  'relaxed',
  excited:   'surprised',
};

// ══════════════════════════════════════════════════════════════════
// CONTROLS & CAMERA HELPERS
// ══════════════════════════════════════════════════════════════════

function ensureControls(containerEl) {
  if (!ENG.camera || !ENG.renderer) return;

  if (!ENG.controls) {
    const dom = ENG.renderer.domElement;
    const controls = new OrbitControls(ENG.camera, dom);
    controls.target.set(0, 1.3, 0); // Focus on chest/face
    controls.enableDamping = true;
    controls.dampingFactor = 0.05;
    controls.enableZoom = true;
    controls.enablePan = true;
    controls.minDistance = 0.25;
    controls.maxDistance = 15.0;
    controls.zoomSpeed = 1.2;
    controls.panSpeed = 1.0;
    controls.rotateSpeed = 0.8;
    controls.update();
    ENG.controls = controls;
    console.info('[NovaCompanion] OrbitControls initialized successfully');
  }

  if (ENG.canvas) {
    ENG.canvas.style.pointerEvents = 'auto';
    ENG.canvas.style.touchAction = 'none';
    ENG.canvas.style.cursor = 'grab';
  }
}

function zoomCamera(factor) {
  if (!ENG.camera || !ENG.controls) return;
  const offset = new THREE.Vector3().copy(ENG.camera.position).sub(ENG.controls.target);
  const currentDist = offset.length();
  const newDist = currentDist * factor;
  if (newDist >= 0.25 && newDist <= 15.0) {
    offset.multiplyScalar(factor);
    ENG.camera.position.copy(ENG.controls.target).add(offset);
    ENG.controls.update();
  }
}

function resetCamera() {
  if (!ENG.camera || !ENG.controls) return;
  ENG.camera.position.set(0, 1.4, 2.6);
  ENG.controls.target.set(0, 1.3, 0);
  ENG.controls.update();
}

// ══════════════════════════════════════════════════════════════════
// ENGINE INITIALIZATION
// ══════════════════════════════════════════════════════════════════

function initEngine(containerEl) {
  if (_engineReady) {
    if (ENG.canvas && !containerEl.contains(ENG.canvas)) {
      containerEl.appendChild(ENG.canvas);
    }
    ensureControls(containerEl);
    return;
  }
  _engineReady = true;

  const W = containerEl.clientWidth  || window.innerWidth;
  const H = containerEl.clientHeight || window.innerHeight;

  const scene = new THREE.Scene();
  // Transparent background — allows hologram mode to show desktop through
  scene.background = null;
  ENG.scene = scene;

  const camera = new THREE.PerspectiveCamera(28, W / H, 0.05, 100);
  camera.position.set(0, 1.4, 2.6);
  camera.lookAt(0, 1.1, 0);
  ENG.camera = camera;

  const renderer = new THREE.WebGLRenderer({
    antialias:       true,
    alpha:           true,   // transparent canvas background
    powerPreference: 'high-performance',
  });
  renderer.setSize(W, H);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
  renderer.setClearColor(0x000000, 0); // fully transparent clear
  renderer.outputColorSpace    = THREE.SRGBColorSpace;
  renderer.toneMapping         = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.2;
  ENG.renderer = renderer;
  ENG.canvas   = renderer.domElement;

  Object.assign(ENG.canvas.style, {
    position: 'absolute', inset: '0',
    width: '100%', height: '100%', display: 'block',
    pointerEvents: 'auto', touchAction: 'none', cursor: 'grab',
  });
  containerEl.appendChild(ENG.canvas);

  ensureControls(containerEl);

  // Use THREE.Timer if available, fall back to THREE.Clock
  try {
    ENG.clock = new THREE.Timer();
  } catch (_) {
    ENG.clock = new THREE.Clock();
  }

  setupLighting(scene);
  window.addEventListener('resize', onResize, { passive: true });
  startLoop();
  loadVRM();
}

function setupLighting(scene) {
  scene.add(new THREE.AmbientLight(0xffffff, 1.2));

  const keyLight = new THREE.DirectionalLight(0xffeedd, 2.0);
  keyLight.position.set(1.8, 3.5, 2.8);
  keyLight.target.position.set(0, 1.2, 0);
  scene.add(keyLight);
  scene.add(keyLight.target);

  const rimLight = new THREE.PointLight(0x00ffff, 5.0, 8.0);
  rimLight.position.set(0, 2.0, -2.2);
  scene.add(rimLight);

  const fillLight = new THREE.PointLight(0xaad4ff, 0.6, 5.0);
  fillLight.position.set(-1.5, 0.8, 1.5);
  scene.add(fillLight);
}

function onResize() {
  if (!ENG.renderer || !ENG.camera) return;
  const W = window.innerWidth;
  const H = window.innerHeight;
  ENG.camera.aspect = W / H;
  ENG.camera.updateProjectionMatrix();
  ENG.renderer.setSize(W, H);
}

async function loadVRM(targetUrl) {
  if (_vrmLoading && !targetUrl) return;
  _vrmLoading = true;

  let url = targetUrl;
  if (!url) {
    try {
      const resolved = await resolveNovaVrmPath();
      if (resolved && resolved.success && resolved.url) {
        url = resolved.url;
      } else if (resolved && !resolved.success) {
        _vrmLoading = false;
        const msg = resolved.error || 'VRM_RESOURCE_MISSING';
        console.warn('[NovaCompanion] Authoritative resolver reported:', msg);
        ENG.onError?.(new Error(msg));
        return;
      }
    } catch (e) {
      console.warn('[NovaCompanion] Path resolution error, using default fallback:', e);
      url = 'nova://models/nova.vrm';
    }
  }
  if (!url) url = 'nova://models/nova.vrm';

  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));

  loader.load(
    url,
    (gltf) => {
      _vrmLoading = false;
      const vrm = gltf.userData.vrm;
      if (!vrm) {
        const msg = '[NovaCompanion] VRM not found in gltf.userData.vrm';
        console.error(msg);
        ENG.onError?.(new Error(msg));
        return;
      }
      vrm.scene.traverse((node) => { node.frustumCulled = false; });
      vrm.scene.rotation.y = Math.PI;
      try { VRMUtils.resetPose(vrm); } catch (_) {}
      applyRestingPose(vrm);
      ENG.scene.add(vrm.scene);
      ENG.vrm = vrm;
      ENG.anim.nextBlinkAt = rand(1.5, 3.5);
      console.info('[NovaCompanion] VRM loaded successfully from:', url);
      ENG.onLoaded?.(vrm);
    },
    (progress) => {
      if (progress.total > 0) {
        const pct = Math.round((progress.loaded / progress.total) * 100);
        ENG.onProgress?.(pct);
      }
    },
    (error) => {
      console.warn(`[NovaCompanion] Failed to load ${url}:`, error);
      if (url === 'nova://models/nova.vrm') {
        console.info('[NovaCompanion] Retrying with ./models/nova.vrm...');
        loadVRM('./models/nova.vrm');
        return;
      }
      if (url === './models/nova.vrm') {
        console.info('[NovaCompanion] Retrying with /models/nova.vrm...');
        loadVRM('/models/nova.vrm');
        return;
      }
      _vrmLoading = false;
      ENG.onError?.(error);
    },
  );
}

function applyRestingPose(vrm) {
  const lUpperArm = getSafeBone(vrm, 'leftUpperArm');
  if (lUpperArm) { lUpperArm.rotation.z = 1.2; lUpperArm.rotation.x = 0.08; }

  const rUpperArm = getSafeBone(vrm, 'rightUpperArm');
  if (rUpperArm) { rUpperArm.rotation.z = -1.2; rUpperArm.rotation.x = 0.08; }

  const lLowerArm = getSafeBone(vrm, 'leftLowerArm');
  if (lLowerArm) lLowerArm.rotation.x = -0.12;

  const rLowerArm = getSafeBone(vrm, 'rightLowerArm');
  if (rLowerArm) rLowerArm.rotation.x = -0.12;
}

function getSafeBone(vrm, boneName) {
  try { return vrm?.humanoid?.getNormalizedBoneNode(boneName) ?? null; }
  catch (_) { return null; }
}

function setExpression(vrm, name, weight) {
  try {
    if (!vrm?.expressionManager) return;
    vrm.expressionManager.setValue(name, clamp(weight, 0, 1));
  } catch (_) {}
}

// ══════════════════════════════════════════════════════════════════
// ANIMATION LOOP
let _isRenderingActive = true;

function _setVisibility(visible) {
  _isRenderingActive = visible;
  if (!visible) {
    if (ENG.rafId) {
      cancelAnimationFrame(ENG.rafId);
      ENG.rafId = null;
    }
  } else {
    if (!ENG.rafId && _engineReady && ENG.renderer && ENG.scene && ENG.camera) {
      startLoop();
    }
  }
}

function startLoop() {
  if (ENG.rafId) cancelAnimationFrame(ENG.rafId);
  function tick() {
    if (!_isRenderingActive) {
      ENG.rafId = null;
      return;
    }
    ENG.rafId = requestAnimationFrame(tick);
    if (document.hidden) return; // Pause rendering while window is hidden

    let delta;
    try {
      ENG.clock.update?.();
      delta = ENG.clock.getDelta?.() ?? ENG.clock.delta ?? 0.016;
    } catch (_) {
      delta = 0.016;
    }
    delta = clamp(delta, 0.001, 0.05);
    ENG.elapsed += delta;
    const t = ENG.elapsed;

    // Update OrbitControls (damping requires per-frame update)
    if (ENG.controls) {
      ENG.controls.update();
    }

    if (ENG.vrm) {
      ENG.vrm.update(delta);
      applyBreathing(ENG.vrm, t);
      applyLipSync(ENG.vrm, delta);
      applyBlink(ENG.vrm, delta);
      applyEyeGaze(ENG.vrm, delta, t);
      applyHeadMotion(ENG.vrm, delta, t);
      applyBodySway(ENG.vrm, delta, t);
      applyArmGestures(ENG.vrm, delta);
      applyEmotion(ENG.vrm, delta);
    }

    ENG.renderer.render(ENG.scene, ENG.camera);
  }
  tick();
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 1: BREATHING
// ══════════════════════════════════════════════════════════════════

function applyBreathing(vrm, t) {
  const breathCycle = Math.sin(t * 1.5);

  const chest = getSafeBone(vrm, 'chest');
  if (chest) chest.rotation.x = breathCycle * 0.02;

  const spine = getSafeBone(vrm, 'spine');
  if (spine) spine.rotation.x = breathCycle * 0.010;

  const upperChest = getSafeBone(vrm, 'upperChest');
  if (upperChest) upperChest.rotation.x = breathCycle * 0.012;
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 2: LIP SYNC
// ══════════════════════════════════════════════════════════════════

function applyLipSync(vrm, delta) {
  const a = ENG.anim;
  const rawMouth = clamp(window.__novaMouth ?? 0, 0, 1);
  const speed = rawMouth > a.mouthCurrent ? 14 : 7;
  a.mouthCurrent = lerp(a.mouthCurrent, rawMouth, clamp(delta * speed, 0, 1));
  const m = a.mouthCurrent;
  setExpression(vrm, 'aa', m * 0.65);
  setExpression(vrm, 'oh', m * 0.35);
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 3: BLINKING
// ══════════════════════════════════════════════════════════════════

function applyBlink(vrm, delta) {
  const a = ENG.anim;
  a.nextBlinkAt -= delta;

  if (a.blinkPhase === 'open' && a.nextBlinkAt <= 0) {
    a.blinkPhase = 'closing';
    a.blinkTarget = 1;
    const isSpeaking = (window.__novaMouth ?? 0) > 0.05;
    a.nextBlinkAt = isSpeaking ? rand(1.8, 4.0) : rand(2.5, 5.5);
  }

  if (a.blinkPhase === 'closing') {
    a.blinkCurrent = lerp(a.blinkCurrent, 1, clamp(delta * 18, 0, 1));
    if (a.blinkCurrent >= 0.95) {
      a.blinkCurrent = 1;
      a.blinkPhase = 'holding';
      a.blinkHoldTimer = 0.06;
    }
  }

  if (a.blinkPhase === 'holding') {
    a.blinkHoldTimer -= delta;
    if (a.blinkHoldTimer <= 0) {
      a.blinkPhase = 'opening';
      a.blinkTarget = 0;
    }
  }

  if (a.blinkPhase === 'opening') {
    a.blinkCurrent = lerp(a.blinkCurrent, 0, clamp(delta * 10, 0, 1));
    if (a.blinkCurrent <= 0.04) {
      a.blinkCurrent = 0;
      a.blinkPhase = 'open';
    }
  }

  setExpression(vrm, 'blink', a.blinkCurrent);
  setExpression(vrm, 'blinkLeft',  a.blinkCurrent);
  setExpression(vrm, 'blinkRight', a.blinkCurrent);
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 4: EYE GAZE
// ══════════════════════════════════════════════════════════════════

function applyEyeGaze(vrm, delta, t) {
  const a = ENG.anim;
  a.nextGazeAt -= delta;

  if (a.nextGazeAt <= 0) {
    const lockToCamera = Math.random() < 0.30;
    if (lockToCamera) {
      a.gazeTargetX = 0;
      a.gazeTargetY = 0;
    } else {
      a.gazeTargetX = rand(-0.06, 0.06);
      a.gazeTargetY = rand(-0.03, 0.04);
    }
    a.nextGazeAt = rand(2.5, 5.0);
  }

  a.gazeX = lerp(a.gazeX, a.gazeTargetX, clamp(delta * 2.5, 0, 1));
  a.gazeY = lerp(a.gazeY, a.gazeTargetY, clamp(delta * 2.5, 0, 1));

  const leftEye  = getSafeBone(vrm, 'leftEye');
  const rightEye = getSafeBone(vrm, 'rightEye');

  if (leftEye)  { leftEye.rotation.y  = -a.gazeX; leftEye.rotation.x  = a.gazeY; }
  if (rightEye) { rightEye.rotation.y = -a.gazeX; rightEye.rotation.x = a.gazeY; }
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 5: HEAD MOTION
// ══════════════════════════════════════════════════════════════════

function applyHeadMotion(vrm, delta, t) {
  const a = ENG.anim;
  const isSpeaking = (window.__novaMouth ?? 0) > 0.05;

  a.nextHeadAt -= delta;
  if (a.nextHeadAt <= 0) {
    if (isSpeaking) {
      const gesture = Math.random();
      if (gesture < 0.45) {
        a.headPitchTarget = rand(0.02, 0.05);
      } else if (gesture < 0.75) {
        a.headRollTarget  = rand(-0.04, 0.04);
        a.headPitchTarget = rand(-0.02, 0.02);
      } else {
        a.headYawTarget = rand(-0.03, 0.03);
      }
      a.nextHeadAt = rand(1.5, 3.0);
    } else {
      a.headPitchTarget = rand(-0.015, 0.015);
      a.headRollTarget  = rand(-0.012, 0.012);
      a.headYawTarget   = rand(-0.01,  0.01);
      a.nextHeadAt = rand(3.5, 7.0);
    }
  }

  const headSpeed = isSpeaking ? 1.8 : 1.0;
  a.headPitch = lerp(a.headPitch, a.headPitchTarget, clamp(delta * headSpeed, 0, 1));
  a.headRoll  = lerp(a.headRoll,  a.headRollTarget,  clamp(delta * headSpeed, 0, 1));
  a.headYaw   = lerp(a.headYaw,   a.headYawTarget,   clamp(delta * headSpeed, 0, 1));

  const head = getSafeBone(vrm, 'head');
  if (head) {
    head.rotation.x = a.headPitch;
    head.rotation.z = a.headRoll;
    head.rotation.y = a.headYaw;
  }

  const neck = getSafeBone(vrm, 'neck');
  if (neck) {
    neck.rotation.x = a.headPitch * 0.4;
    neck.rotation.z = a.headRoll  * 0.3;
    neck.rotation.y = a.headYaw   * 0.3;
  }
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 6: BODY SWAY
// ══════════════════════════════════════════════════════════════════

function applyBodySway(vrm, delta, t) {
  const swayZ = Math.sin(t * 0.38) * 0.012;
  const swayX = Math.sin(t * 0.52 + 1.2) * 0.006;

  const spine = getSafeBone(vrm, 'spine');
  if (spine) spine.rotation.z = swayZ;

  const hips = getSafeBone(vrm, 'hips');
  if (hips) { hips.rotation.z = swayZ * 0.5; hips.rotation.x = swayX * 0.3; }
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 7: ARM GESTURES
// ══════════════════════════════════════════════════════════════════

const GESTURES = {
  rest:  { lLift: 0,     rLift: 0,     lFore: 0,    rFore: 0,     lHand: 0,   rHand: 0   },
  raise: { lLift: -0.35, rLift: -0.35, lFore: 0.1,  rFore: 0.1,   lHand: 0,   rHand: 0   },
  open:  { lLift: -0.30, rLift: -0.30, lFore: 0.45, rFore: -0.45, lHand: 0.2, rHand: -0.2},
  chest: { lLift: 0,     rLift: -0.65, lFore: 0,    rFore: -0.5,  lHand: 0,   rHand: 0.3 },
  point: { lLift: 0,     rLift: -0.50, lFore: 0,    rFore: -0.2,  lHand: 0,   rHand: 0   },
};

const GESTURE_SEQUENCE = ['rest', 'raise', 'open', 'rest', 'chest', 'rest', 'raise', 'point', 'rest'];
let _gestureIndex = 0;

function applyArmGestures(vrm, delta) {
  const a = ENG.anim;
  const isSpeaking = (window.__novaMouth ?? 0) > 0.05;

  a.gestureTimer -= delta;

  if (isSpeaking) {
    if (a.gestureTimer <= 0) {
      _gestureIndex = (_gestureIndex + 1) % GESTURE_SEQUENCE.length;
      a.gesturePhase = GESTURE_SEQUENCE[_gestureIndex];
      a.gestureTimer = rand(1.8, 4.0);
    }
  } else {
    a.gesturePhase = 'rest';
    a.gestureTimer = 0;
  }

  const target = GESTURES[a.gesturePhase] ?? GESTURES.rest;
  const gSpeed = 2.2;

  a.lUpperArmLift = lerp(a.lUpperArmLift, target.lLift, clamp(delta * gSpeed, 0, 1));
  a.rUpperArmLift = lerp(a.rUpperArmLift, target.rLift, clamp(delta * gSpeed, 0, 1));
  a.lForearmOut   = lerp(a.lForearmOut,   target.lFore, clamp(delta * gSpeed, 0, 1));
  a.rForearmOut   = lerp(a.rForearmOut,   target.rFore, clamp(delta * gSpeed, 0, 1));
  a.lHandTwist    = lerp(a.lHandTwist,    target.lHand, clamp(delta * gSpeed, 0, 1));
  a.rHandTwist    = lerp(a.rHandTwist,    target.rHand, clamp(delta * gSpeed, 0, 1));

  const lUpperArm = getSafeBone(vrm, 'leftUpperArm');
  if (lUpperArm) { lUpperArm.rotation.z = 1.2 + a.lUpperArmLift; lUpperArm.rotation.x = 0.08; }

  const rUpperArm = getSafeBone(vrm, 'rightUpperArm');
  if (rUpperArm) { rUpperArm.rotation.z = -1.2 + a.rUpperArmLift; rUpperArm.rotation.x = 0.08; }

  const lLowerArm = getSafeBone(vrm, 'leftLowerArm');
  if (lLowerArm) lLowerArm.rotation.x = -0.12 + a.lForearmOut;

  const rLowerArm = getSafeBone(vrm, 'rightLowerArm');
  if (rLowerArm) rLowerArm.rotation.x = -0.12 + a.rForearmOut;

  const lHand = getSafeBone(vrm, 'leftHand');
  if (lHand) lHand.rotation.z = a.lHandTwist;

  const rHand = getSafeBone(vrm, 'rightHand');
  if (rHand) rHand.rotation.z = a.rHandTwist;
}

// ══════════════════════════════════════════════════════════════════
// SYSTEM 8: EMOTION EXPRESSIONS
// ══════════════════════════════════════════════════════════════════

function applyEmotion(vrm, delta) {
  const a = ENG.anim;
  const eSpeed = 2.5;

  const activeVrmName = EMOTION_MAP[a.emotionKey] ?? null;
  if (activeVrmName) {
    a.emotionWeight = lerp(a.emotionWeight, 1, clamp(delta * eSpeed, 0, 1));
    setExpression(vrm, activeVrmName, a.emotionWeight);
  } else {
    // Neutral: fade all expression weights out
    a.emotionWeight = lerp(a.emotionWeight, 0, clamp(delta * eSpeed, 0, 1));
    for (const vrmName of Object.values(EMOTION_MAP)) {
      if (vrmName) setExpression(vrm, vrmName, 0);
    }
  }

  // Fade out previous emotion
  if (a.prevEmotionKey && a.prevEmotionKey !== a.emotionKey) {
    const prevVrmName = EMOTION_MAP[a.prevEmotionKey] ?? null;
    if (prevVrmName) {
      a.prevEmotionWeight = lerp(a.prevEmotionWeight, 0, clamp(delta * eSpeed, 0, 1));
      setExpression(vrm, prevVrmName, a.prevEmotionWeight);
      if (a.prevEmotionWeight < 0.01) {
        a.prevEmotionKey    = null;
        a.prevEmotionWeight = 0;
      }
    }
  }
}

// ══════════════════════════════════════════════════════════════════
// IMPERATIVE API IMPLEMENTATIONS
// ══════════════════════════════════════════════════════════════════

function _setEmotion(key) {
  const a = ENG.anim;
  if (key === a.emotionKey) return;
  if (a.emotionKey && a.emotionKey !== 'neutral') {
    a.prevEmotionKey    = a.emotionKey;
    a.prevEmotionWeight = a.emotionWeight;
  }
  a.emotionKey    = key ?? 'neutral';
  a.emotionWeight = 0;
}

async function _playBase64Audio(b64, emotion = 'neutral') {
  const a = ENG.anim;
  _stopAudio();
  if (emotion) _setEmotion(emotion);

  try {
    const binary = atob(b64);
    const bytes  = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) { console.warn('[NovaCompanion] AudioContext not available'); return; }

    const ctx = new AudioCtx();
    a.audioCtx = ctx;

    if (ctx.state === 'suspended') {
      try { await ctx.resume(); } catch (_) {}
    }

    const audioBuffer = await ctx.decodeAudioData(bytes.buffer);

    const analyser = ctx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.75;
    a.analyser = analyser;
    a.ampData  = new Uint8Array(analyser.frequencyBinCount);

    const source = ctx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(analyser);
    analyser.connect(ctx.destination);
    a.audioSource = source;

    a.ampTimer = setInterval(() => {
      if (!a.analyser) return;
      a.analyser.getByteFrequencyData(a.ampData);
      const avg = a.ampData.reduce((s, v) => s + v, 0) / a.ampData.length;
      window.__novaMouth = clamp(avg / 90, 0, 1);
    }, 33);

    source.onended = () => {
      clearInterval(a.ampTimer);
      a.ampTimer = null;
      window.__novaMouth = 0;
      _setEmotion('neutral');
      _cleanupAudio();
    };

    source.start(0);
    console.info('[NovaCompanion] Audio playback started, duration:', audioBuffer.duration.toFixed(2) + 's');

  } catch (err) {
    console.error('[NovaCompanion] playBase64Audio error:', err);
    window.__novaMouth = 0;
  }
}

function _stopAudio() {
  const a = ENG.anim;
  clearInterval(a.ampTimer);
  a.ampTimer = null;
  window.__novaMouth = 0;
  if (a.audioSource) {
    try { a.audioSource.stop(); } catch (_) {}
    a.audioSource = null;
  }
  _cleanupAudio();
}

function _cleanupAudio() {
  const a = ENG.anim;
  if (a.audioCtx) {
    a.audioCtx.close().catch(() => {});
    a.audioCtx = null;
  }
  a.analyser = null;
  a.ampData  = null;
}

// ══════════════════════════════════════════════════════════════════
// REACT COMPONENT
// ══════════════════════════════════════════════════════════════════

const NovaCompanion = forwardRef(function NovaCompanion(
  { onLoaded, onError, onLoadProgress, isFloatingMode, isHologramOnly },
  ref,
) {
  const containerRef = useRef(null);
  const controlsRef  = useRef(null);
  const [loadPct,  setLoadPct]  = useState(0);
  const [isLoaded, setIsLoaded] = useState(false);
  const [loadErr,  setLoadErr]  = useState('');
  const [retrying, setRetrying] = useState(false);

  useImperativeHandle(ref, () => ({
    getVRM:           () => ENG.vrm ?? null,
    getControls:      () => ENG.controls ?? controlsRef.current ?? null,
    isReady:          () => _engineReady && ENG.vrm !== null,
    zoomIn:           () => zoomCamera(0.85),
    zoomOut:          () => zoomCamera(1.15),
    resetCamera:      () => resetCamera(),
    setEmotion:       (key)       => _setEmotion(key),
    setVisibility:    (visible)   => _setVisibility(visible),
    playBase64Audio:  (b64, emo)  => _playBase64Audio(b64, emo),
    stopAudio:        ()          => _stopAudio(),
    sendMessage:      (_msg)      => Promise.resolve(null),
    startListening:   ()          => {},
    stopListening:    ()          => {},
  }), []);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    ENG.onLoaded = (vrm) => {
      setIsLoaded(true);
      setLoadPct(100);
      onLoaded?.(vrm);
    };
    ENG.onProgress = (pct) => {
      setLoadPct(pct);
      onLoadProgress?.(pct);
    };
    ENG.onError = (err) => {
      setLoadErr(err?.message ?? String(err));
      onError?.(err);
    };

    if (ENG.vrm) {
      setIsLoaded(true);
      setLoadPct(100);
      onLoaded?.(ENG.vrm);
    }
    
    initEngine(container);
    ensureControls(container);
    controlsRef.current = ENG.controls;

    // Direct wheel listener for 100% reliable mouse scroll zooming
    const handleWheel = (e) => {
      const target = e.target;
      if (
        container.contains(target) || 
        target === ENG.canvas ||
        target.id === 'root' ||
        target.tagName === 'BODY'
      ) {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 0.90 : 1.10;
        zoomCamera(factor);
      }
    };

    // Keyboard shortcuts for quick zoom (+ / - / 0)
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
      if (e.key === '=' || e.key === '+') {
        e.preventDefault();
        zoomCamera(0.88);
      } else if (e.key === '-' || e.key === '_') {
        e.preventDefault();
        zoomCamera(1.12);
      } else if (e.key === '0') {
        e.preventDefault();
        resetCamera();
      }
    };

    const handlePointerDown = () => {
      if (ENG.canvas) ENG.canvas.style.cursor = 'grabbing';
    };
    const handlePointerUp = () => {
      if (ENG.canvas) ENG.canvas.style.cursor = 'grab';
    };

    window.addEventListener('wheel', handleWheel, { passive: false });
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('pointerdown', handlePointerDown);
    window.addEventListener('pointerup', handlePointerUp);

    return () => {
      window.removeEventListener('wheel', handleWheel);
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('pointerdown', handlePointerDown);
      window.removeEventListener('pointerup', handlePointerUp);
    };
    // If hologram-only mode, disable OrbitControls so dragging moves the OS window
    if (isHologramOnly && ENG.controls) {
      ENG.controls.enabled = false;
    }
  }, [isHologramOnly]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div
      ref={containerRef}
      style={{
        position: 'fixed', inset: 0, zIndex: 0,
        overflow: 'hidden',
        pointerEvents: 'auto',
        // In normal mode: opaque dark bg. In floating/hologram mode: transparent.
        background: isFloatingMode ? 'transparent' : '#05050a',
      }}
    >
      {/* ── CAMERA ZOOM HUD WIDGET (Bottom-right, non-floating) ── */}
      {isLoaded && !isFloatingMode && (
        <div
          style={{
            position: 'absolute',
            bottom: 24,
            right: 28,
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            zIndex: 60,
            pointerEvents: 'auto',
            background: 'rgba(3, 10, 26, 0.78)',
            backdropFilter: 'blur(16px)',
            WebkitBackdropFilter: 'blur(16px)',
            border: '1px solid rgba(0, 229, 255, 0.35)',
            borderRadius: 20,
            padding: '4px 10px',
            boxShadow: '0 4px 20px rgba(0,0,0,0.6)',
          }}
        >
          <span style={{
            fontFamily: 'Orbitron, sans-serif',
            fontSize: '0.52rem',
            color: 'rgba(0, 229, 255, 0.7)',
            letterSpacing: '0.12em',
            marginRight: 4,
            userSelect: 'none',
          }}>
            ZOOM
          </span>

          <button
            onClick={() => zoomCamera(0.85)}
            title="Zoom In (+ or scroll up)"
            style={{
              width: 26, height: 26, borderRadius: '50%',
              background: 'rgba(0, 229, 255, 0.1)',
              border: '1px solid rgba(0, 229, 255, 0.4)',
              color: '#00e5ff',
              fontSize: '0.85rem',
              fontWeight: 'bold',
              cursor: 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              transition: 'all 0.2s',
            }}
            onMouseEnter={e => { e.currentTarget.style.background = 'rgba(0, 229, 255, 0.3)'; e.currentTarget.style.borderColor = '#00e5ff'; }}
            onMouseLeave={e => { e.currentTarget.style.background = 'rgba(0, 229, 255, 0.1)'; e.currentTarget.style.borderColor = 'rgba(0, 229, 255, 0.4)'; }}
          >+</button>

          <button
            onClick={() => zoomCamera(1.15)}
            title="Zoom Out (- or scroll down)"
            style={{
              width: 26, height: 26, borderRadius: '50%',
              background: 'rgba(0, 229, 255, 0.1)',
              border: '1px solid rgba(0, 229, 255, 0.4)',
              color: '#00e5ff',
              fontSize: '0.85rem',
              fontWeight: 'bold',
              cursor: 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              transition: 'all 0.2s',
            }}
            onMouseEnter={e => { e.currentTarget.style.background = 'rgba(0, 229, 255, 0.3)'; e.currentTarget.style.borderColor = '#00e5ff'; }}
            onMouseLeave={e => { e.currentTarget.style.background = 'rgba(0, 229, 255, 0.1)'; e.currentTarget.style.borderColor = 'rgba(0, 229, 255, 0.4)'; }}
          >−</button>

          <button
            onClick={() => resetCamera()}
            title="Reset View (0)"
            style={{
              width: 26, height: 26, borderRadius: '50%',
              background: 'rgba(0, 229, 255, 0.1)',
              border: '1px solid rgba(0, 229, 255, 0.4)',
              color: '#00e5ff',
              fontSize: '0.75rem',
              cursor: 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              transition: 'all 0.2s',
            }}
            onMouseEnter={e => { e.currentTarget.style.background = 'rgba(0, 229, 255, 0.3)'; e.currentTarget.style.borderColor = '#00e5ff'; }}
            onMouseLeave={e => { e.currentTarget.style.background = 'rgba(0, 229, 255, 0.1)'; e.currentTarget.style.borderColor = 'rgba(0, 229, 255, 0.4)'; }}
          >⟲</button>
        </div>
      )}
      {!isLoaded && !loadErr && !isFloatingMode && !isHologramOnly && (
        <div style={S.loadOverlay}>
          <div style={S.loadInner}>
            <div style={S.loadTitle}>NOVA</div>
            <div style={S.loadSub}>INITIALIZING AVATAR ENGINE</div>
            <div style={S.barTrack}>
              <div style={{ ...S.barFill, width: `${loadPct}%` }} />
            </div>
            <div style={S.pctLabel}>{loadPct}%</div>
          </div>
        </div>
      )}
      {loadErr && !isFloatingMode && !isHologramOnly && (
        <div style={S.errOverlay}>
          <div style={S.errBox}>
            <div style={S.errTitle}>AVATAR ERROR</div>
            <div style={S.errMsg}>{loadErr}</div>
            <div style={S.errHint}>
              Ensure <code style={{ color: '#ff3366' }}>nova.vrm</code> is available.
              Nova core remains online — only the avatar failed to load.
            </div>
            <button
              onClick={() => {
                setLoadErr('');
                setRetrying(true);
                _vrmLoading = false;
                setTimeout(() => {
                  loadVRM();
                  setRetrying(false);
                }, 500);
              }}
              style={{
                marginTop: 8,
                padding: '8px 20px',
                background: 'rgba(0,229,255,0.1)',
                border: '1px solid rgba(0,229,255,0.4)',
                borderRadius: 8,
                color: '#00e5ff',
                cursor: retrying ? 'not-allowed' : 'pointer',
                fontFamily: 'Orbitron, monospace',
                fontSize: '0.65rem',
                letterSpacing: '0.15em',
              }}
            >
              {retrying ? 'RETRYING...' : 'RETRY AVATAR LOAD'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
});

const S = {
  loadOverlay: {
    position: 'absolute', inset: 0,
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    zIndex: 1, pointerEvents: 'none',
  },
  loadInner: {
    display: 'flex', flexDirection: 'column',
    alignItems: 'center', gap: '12px',
  },
  loadTitle: {
    fontFamily: '"Orbitron", "Rajdhani", monospace',
    fontSize: '2.4rem', fontWeight: 700, color: '#00e5ff',
    letterSpacing: '0.35em', textShadow: '0 0 24px rgba(0,229,255,0.7)',
  },
  loadSub: {
    fontFamily: '"Orbitron", monospace', fontSize: '0.62rem',
    color: 'rgba(0,229,255,0.55)', letterSpacing: '0.2em',
  },
  barTrack: {
    width: '200px', height: '2px', background: 'rgba(0,229,255,0.15)',
    borderRadius: '2px', overflow: 'hidden', marginTop: '4px',
  },
  barFill: {
    height: '100%', background: 'linear-gradient(90deg,#00e5ff,#00ffcc)',
    boxShadow: '0 0 8px rgba(0,229,255,0.8)', borderRadius: '2px',
    transition: 'width 0.15s ease',
  },
  pctLabel: {
    fontFamily: 'monospace', fontSize: '0.68rem',
    color: 'rgba(0,229,255,0.45)', letterSpacing: '0.1em',
  },
  errOverlay: {
    position: 'absolute', inset: 0,
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    zIndex: 1, background: 'rgba(5,5,10,0.92)',
  },
  errBox: {
    display: 'flex', flexDirection: 'column', gap: '12px',
    maxWidth: '420px', padding: '32px',
    border: '1px solid rgba(255,51,102,0.4)', borderRadius: '8px',
    background: 'rgba(15,5,10,0.9)',
    boxShadow: '0 0 40px rgba(255,51,102,0.15)',
  },
  errTitle: {
    fontFamily: '"Orbitron", monospace', fontSize: '0.78rem',
    color: '#ff3366', letterSpacing: '0.2em',
  },
  errMsg: {
    fontFamily: 'monospace', fontSize: '0.84rem',
    color: 'rgba(255,255,255,0.7)', lineHeight: '1.5', wordBreak: 'break-word',
  },
  errHint: {
    fontFamily: 'monospace', fontSize: '0.74rem',
    color: 'rgba(255,255,255,0.4)', lineHeight: '1.5',
  },
};

export default NovaCompanion;
