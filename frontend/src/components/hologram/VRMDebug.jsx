import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin } from '@pixiv/three-vrm';

// ── Simple linear interpolation helper ─────────────────────────
const lerp = (a, b, t) => a + (b - a) * t;

export default function VRMDebug() {
  const mountRef = useRef(null);
  const [status, setStatus] = useState('Initializing...');

  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;

    // ── 1. Scene ─────────────────────────────────────────────────
    const scene = new THREE.Scene();

    // ── 2. Camera ────────────────────────────────────────────────
    const camera = new THREE.PerspectiveCamera(
      30,
      window.innerWidth / window.innerHeight,
      0.1,
      100
    );
    camera.position.set(0, 1.5, 3);
    camera.lookAt(0, 1.5, 0);

    // ── 3. Renderer ──────────────────────────────────────────────
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setClearColor(0x050510, 1);        // dark sci-fi navy — proves canvas is active
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.setPixelRatio(window.devicePixelRatio);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.0;

    // ── Force canvas position so it fills the parent exactly ─────
    renderer.domElement.style.position = 'absolute';
    renderer.domElement.style.top = '0';
    renderer.domElement.style.left = '0';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    renderer.domElement.style.display = 'block';

    el.appendChild(renderer.domElement);

    // ── 4. Lights ────────────────────────────────────────────────
    scene.add(new THREE.AmbientLight(0xffffff, 5.0));       // massive fill — cannot be dark

    const keyLight = new THREE.DirectionalLight(0xffffff, 2.0);
    keyLight.position.set(1, 2, 2);
    scene.add(keyLight);

    const rimLight = new THREE.PointLight(0x00f3ff, 3.0, 10);
    rimLight.position.set(0, 1.5, -2);
    scene.add(rimLight);

    // ── 5. Load VRM ──────────────────────────────────────────────
    const loader = new GLTFLoader();
    loader.register(p => new VRMLoaderPlugin(p));

    console.log('[Nova3D] Loading VRM...');
    setStatus('Loading avatar...');

    let currentVrm = null;

    loader.load(
      '/models/nova.vrm',
      (gltf) => {
        const vrm = gltf.userData.vrm;
        console.log('✅ VRM LOADED SUCCESSFULLY!', vrm);

        vrm.scene.rotation.y = Math.PI;  // face camera
        vrm.scene.scale.set(1, 1, 1);

        // Disable frustum culling — prevents model disappearing
        vrm.scene.traverse(o => { o.frustumCulled = false; });

        scene.add(vrm.scene);
        currentVrm = vrm;
        setStatus('');                    // clear loading text — model visible
      },
      (xhr) => {
        const pct = Math.round((xhr.loaded / xhr.total) * 100);
        setStatus(`Loading avatar... ${pct}%`);
      },
      (err) => {
        console.error('❌ VRM LOAD ERROR:', err);
        setStatus('Error: /models/nova.vrm not found');
      }
    );

    // ── 6. Mouse tracking for head look ──────────────────────────
    const mouse = { x: 0, y: 0 };
    const targetLook = { x: 0, y: 0 };
    const currentLook = { x: 0, y: 0 };

    const onMouseMove = (e) => {
      mouse.x = (e.clientX / window.innerWidth)  * 2 - 1;
      mouse.y = (e.clientY / window.innerHeight) * 2 - 1;
    };
    window.addEventListener('mousemove', onMouseMove);

    // ── 7. Animation Loop ────────────────────────────────────────
    const clock = new THREE.Clock();
    let rafId;
    let currentMouth = 0;
    let blinkTimer = 0;
    let isBlinking = false;

    const animate = () => {
      rafId = requestAnimationFrame(animate);

      const delta = clock.getDelta();
      const elapsed = clock.getElapsedTime();

      if (currentVrm) {
        const { expressionManager, humanoid } = currentVrm;

        // ── Lip-sync lerp (driven externally via window.__novaMouth) ──
        const targetMouth = window.__novaMouth ?? 0;
        currentMouth = lerp(currentMouth, targetMouth, 0.15);
        expressionManager?.setValue('aa', currentMouth);

        // ── Breathing: sine-wave on spine ────────────────────────
        const spine = humanoid.getNormalizedBoneNode('spine');
        if (spine) {
          spine.rotation.x = Math.sin(elapsed * Math.PI * 0.4) * 0.025;
          spine.rotation.z = Math.sin(elapsed * Math.PI * 0.25) * 0.008;
        }

        // ── Head/Neck tracking — smooth lerp ─────────────────────
        targetLook.x = -mouse.y * 0.3;   // up/down
        targetLook.y = -mouse.x * 0.45;  // left/right (inverted — model faces us)

        currentLook.x = lerp(currentLook.x, targetLook.x, 0.04);
        currentLook.y = lerp(currentLook.y, targetLook.y, 0.04);

        const neck = humanoid.getNormalizedBoneNode('neck');
        if (neck) {
          neck.rotation.x = currentLook.x * 0.4 + Math.sin(elapsed * Math.PI * 0.4) * 0.008;
          neck.rotation.y = currentLook.y * 0.4;
        }

        const head = humanoid.getNormalizedBoneNode('head');
        if (head) {
          head.rotation.x = currentLook.x * 0.6;
          head.rotation.y = currentLook.y * 0.6;
        }

        // ── Random blinking ───────────────────────────────────────
        blinkTimer -= delta;
        if (blinkTimer <= 0 && !isBlinking) {
          isBlinking = true;
          expressionManager?.setValue('blink', 1.0);
          setTimeout(() => {
            expressionManager?.setValue('blink', 0.0);
            isBlinking = false;
          }, 140);
          blinkTimer = 2.5 + Math.random() * 3.5; // blink every 2.5–6s
        }

        // ── Emotion expression (from window.__novaEmotion) ───────
        const emoMap = {
          smile:    'happy',
          blush:    'happy',
          coy:      'relaxed',
          sad:      'sad',
          angry:    'angry',
          surprised:'surprised',
          neutral:  'neutral',
        };
        const targetEmo = emoMap[window.__novaEmotion] ?? 'neutral';
        if (expressionManager && window.__novaEmotionDirty) {
          ['happy','sad','angry','relaxed','surprised','neutral'].forEach(e =>
            expressionManager.setValue(e, 0)
          );
          expressionManager.setValue(targetEmo, 1.0);
          window.__novaEmotionDirty = false;
        }

        // ── SpringBone physics update ─────────────────────────────
        currentVrm.update(delta);
      }

      renderer.render(scene, camera);
    };
    animate();

    // ── 8. Resize handler ────────────────────────────────────────
    const onResize = () => {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight);
    };
    window.addEventListener('resize', onResize);

    // ── Cleanup ──────────────────────────────────────────────────
    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('resize', onResize);
      try { el.removeChild(renderer.domElement); } catch { /* ignore */ }
      renderer.dispose();
    };
  }, []);

  return (
    <div
      ref={mountRef}
      style={{
        position: 'fixed',
        top: 0, left: 0,
        width: '100vw',
        height: '100vh',
        zIndex: 9999,
        pointerEvents: 'none',
        overflow: 'hidden',
      }}
    >
      {/* Loading / error overlay */}
      {status && (
        <div style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          pointerEvents: 'none',
          zIndex: 2,
        }}>
          <p style={{
            fontFamily: 'Orbitron, sans-serif',
            fontSize: '1rem',
            letterSpacing: '0.2em',
            color: status.startsWith('Error') ? '#ff3366' : '#00e5ff',
            textShadow: '0 0 12px currentColor',
          }}>
            {status}
          </p>
        </div>
      )}
    </div>
  );
}
