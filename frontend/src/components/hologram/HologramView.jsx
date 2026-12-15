import React, { useEffect, useRef, useState, useCallback } from 'react';
import NovaCompanion from '../companion/NovaCompanion.jsx';

/**
 * HologramView — Dedicated VRM-Only Floating Hologram Presentation Layer
 * ═════════════════════════════════════════════════════════════════════════
 * Mandatory Requirements:
 *   - ONLY the Nova VRM character appears outside the main software.
 *   - Transparent background with native OS window dragging.
 *   - Smooth multi-mode resizing:
 *       1. Drag bottom-right corner grip (or edges).
 *       2. Quick hover +/- buttons.
 *       3. Ctrl + Mouse Wheel scaling.
 *   - Aspect ratio locked to prevent avatar distortion.
 *   - Receives real-time state, emotion, and mouth lip-sync from Nova Core.
 */
export default function HologramView() {
  const companionRef = useRef(null);
  const [isHovered, setIsHovered] = useState(false);
  const isResizingRef = useRef(false);
  const startDragRef = useRef({ x: 0, y: 0, width: 420, height: 640 });

  useEffect(() => {
    // Ensure transparent document and body
    document.body.classList.add('hologram-mode');
    document.documentElement.style.backgroundColor = 'transparent';
    document.body.style.backgroundColor = 'transparent';

    // Hook state bridge from Nova Core
    const removeStateListener = window.novaDesktop?.onAvatarState?.((state) => {
      window.__novaState = state;
    });

    const removeEmotionListener = window.novaDesktop?.onAvatarEmotion?.((emotion) => {
      if (companionRef.current?.setEmotion) {
        companionRef.current.setEmotion(emotion);
      }
    });

    const removeMouthListener = window.novaDesktop?.onAvatarMouth?.((mouthVal) => {
      window.__novaMouth = mouthVal;
    });

    const removeVisibilityListener = window.novaDesktop?.onHologramVisibilityChanged?.((visible) => {
      if (companionRef.current?.setVisibility) {
        companionRef.current.setVisibility(visible);
      }
    });

    return () => {
      document.body.classList.remove('hologram-mode');
      if (typeof removeStateListener === 'function') removeStateListener();
      if (typeof removeEmotionListener === 'function') removeEmotionListener();
      if (typeof removeMouthListener === 'function') removeMouthListener();
      if (typeof removeVisibilityListener === 'function') removeVisibilityListener();
    };
  }, []);

  // Resize handler via corner/edge drag
  const handleResizePointerDown = (e) => {
    e.preventDefault();
    e.stopPropagation();
    isResizingRef.current = true;
    startDragRef.current = {
      x: e.screenX,
      y: e.screenY,
      width: window.innerWidth,
      height: window.innerHeight,
    };

    const handlePointerMove = (moveEvent) => {
      if (!isResizingRef.current) return;
      const deltaX = moveEvent.screenX - startDragRef.current.x;
      const newWidth = Math.round(Math.max(280, Math.min(1000, startDragRef.current.width + deltaX)));
      const newHeight = Math.round(newWidth / (420 / 640));
      if (window.novaDesktop?.setHologramSize) {
        window.novaDesktop.setHologramSize({ width: newWidth, height: newHeight });
      }
    };

    const handlePointerUp = () => {
      isResizingRef.current = false;
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
    };

    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
  };

  // Step-resize (+ / - 10%)
  const adjustSize = useCallback((factor) => {
    const currentW = window.innerWidth;
    const newWidth = Math.round(Math.max(280, Math.min(1000, currentW * factor)));
    const newHeight = Math.round(newWidth / (420 / 640));
    if (window.novaDesktop?.setHologramSize) {
      window.novaDesktop.setHologramSize({ width: newWidth, height: newHeight });
    }
  }, []);

  // Ctrl + Wheel to scale hologram
  useEffect(() => {
    const handleWheel = (e) => {
      if (e.ctrlKey) {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.06 : 0.94;
        adjustSize(factor);
      }
    };
    window.addEventListener('wheel', handleWheel, { passive: false });
    return () => window.removeEventListener('wheel', handleWheel);
  }, [adjustSize]);

  return (
    <div
      id="nova-hologram-root"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      style={{
        position: 'fixed',
        inset: 0,
        width: '100vw',
        height: '100vh',
        background: 'transparent',
        overflow: 'hidden',
        WebkitAppRegion: 'drag', // Native Windows desktop drag
        userSelect: 'none',
        cursor: 'grab',
      }}
    >
      <NovaCompanion
        ref={companionRef}
        isFloatingMode={true}
        isHologramOnly={true}
        onError={(err) => {
          console.warn('[HologramView] Isolated VRM presentation error:', err?.message || err);
        }}
      />

      {/* ── SUBTLE HOVER RESIZE CONTROLS (Only visible on hover, zero clutter otherwise) ── */}
      <div style={{
        position: 'absolute',
        top: 14,
        right: 14,
        display: 'flex',
        alignItems: 'center',
        gap: 6,
        opacity: isHovered ? 1 : 0,
        transition: 'opacity 0.25s ease',
        pointerEvents: isHovered ? 'auto' : 'none',
        WebkitAppRegion: 'no-drag',
        zIndex: 100,
      }}>
        <button
          onClick={() => adjustSize(1.1)}
          title="Enlarge Nova VRM (+10%)"
          style={{
            width: 26,
            height: 26,
            borderRadius: '50%',
            background: 'rgba(3, 10, 26, 0.85)',
            backdropFilter: 'blur(12px)',
            border: '1px solid rgba(0, 229, 255, 0.6)',
            color: '#00e5ff',
            fontSize: '0.85rem',
            fontWeight: 'bold',
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 10px rgba(0, 229, 255, 0.3)',
            transition: 'transform 0.15s, background 0.15s',
          }}
          onMouseEnter={e => { e.currentTarget.style.transform = 'scale(1.15)'; e.currentTarget.style.background = 'rgba(0,229,255,0.25)'; }}
          onMouseLeave={e => { e.currentTarget.style.transform = 'scale(1)'; e.currentTarget.style.background = 'rgba(3, 10, 26, 0.85)'; }}
        >
          +
        </button>

        <button
          onClick={() => adjustSize(0.9)}
          title="Shrink Nova VRM (-10%)"
          style={{
            width: 26,
            height: 26,
            borderRadius: '50%',
            background: 'rgba(3, 10, 26, 0.85)',
            backdropFilter: 'blur(12px)',
            border: '1px solid rgba(0, 229, 255, 0.6)',
            color: '#00e5ff',
            fontSize: '0.85rem',
            fontWeight: 'bold',
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 10px rgba(0, 229, 255, 0.3)',
            transition: 'transform 0.15s, background 0.15s',
          }}
          onMouseEnter={e => { e.currentTarget.style.transform = 'scale(1.15)'; e.currentTarget.style.background = 'rgba(0,229,255,0.25)'; }}
          onMouseLeave={e => { e.currentTarget.style.transform = 'scale(1)'; e.currentTarget.style.background = 'rgba(3, 10, 26, 0.85)'; }}
        >
          -
        </button>
      </div>

      {/* ── CORNER RESIZE GRIP (Bottom-Right) ── */}
      <div
        onPointerDown={handleResizePointerDown}
        title="Drag corner to resize Nova VRM (or use Ctrl + Mouse Scroll)"
        style={{
          position: 'absolute',
          bottom: 0,
          right: 0,
          width: 32,
          height: 32,
          cursor: 'nwse-resize',
          WebkitAppRegion: 'no-drag',
          zIndex: 100,
          display: 'flex',
          alignItems: 'flex-end',
          justifyContent: 'flex-end',
          padding: '6px',
          opacity: isHovered ? 0.95 : 0.3,
          transition: 'opacity 0.25s ease',
        }}
      >
        {/* Sleek sci-fi corner grip icon */}
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" style={{ pointerEvents: 'none' }}>
          <line x1="14" y1="2" x2="2" y2="14" stroke="#00e5ff" strokeWidth="1.8" strokeLinecap="round" />
          <line x1="14" y1="7" x2="7" y2="14" stroke="#00e5ff" strokeWidth="1.8" strokeLinecap="round" />
          <line x1="14" y1="12" x2="12" y2="14" stroke="#00e5ff" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      </div>

      {/* Right-edge resize stripe */}
      <div
        onPointerDown={handleResizePointerDown}
        style={{
          position: 'absolute',
          top: 0,
          right: 0,
          bottom: 32,
          width: 8,
          cursor: 'ew-resize',
          WebkitAppRegion: 'no-drag',
          zIndex: 90,
        }}
      />

      {/* Bottom-edge resize stripe */}
      <div
        onPointerDown={handleResizePointerDown}
        style={{
          position: 'absolute',
          left: 0,
          bottom: 0,
          right: 32,
          height: 8,
          cursor: 'ns-resize',
          WebkitAppRegion: 'no-drag',
          zIndex: 90,
        }}
      />
    </div>
  );
}
