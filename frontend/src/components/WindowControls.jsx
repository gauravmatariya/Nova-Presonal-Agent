import { useEffect, useState } from 'react';
import './WindowControls.css';

const getMode = () => {
  if (typeof window === 'undefined') return null;
  return new URLSearchParams(window.location.search).get('mode');
};

/**
 * GlobalWindowBar — Always-mounted custom title bar & window controls.
 * Mounted outside AccountGate, Suspense, and workspace dependencies so
 * Minimize, Maximize/Restore, and Close remain usable on every screen
 * including loading, auth, history recovery, and crash fallback states.
 */
export default function GlobalWindowBar() {
  const mode = getMode();
  const isSecondary = mode === 'hologram' || mode === 'wake-overlay';
  const [floating, setFloating] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const desktop = typeof window !== 'undefined' ? window.novaDesktop : null;

  useEffect(() => {
    if (isSecondary || !desktop) return;
    let active = true;
    desktop.isMaximized?.().then((state) => {
      if (active && typeof state === 'boolean') setMaximized(state);
    }).catch(() => {});

    const unsubFloat = desktop.onFloatingModeChanged?.((isFloat) => {
      if (active) setFloating(Boolean(isFloat));
    });
    const unsubMax = desktop.onMaximizeChanged?.((isMax) => {
      if (active) setMaximized(Boolean(isMax));
    });
    return () => {
      active = false;
      unsubFloat?.();
      unsubMax?.();
    };
  }, [desktop, isSecondary]);

  if (isSecondary || floating || !desktop) return null;

  return (
    <div id="nova-title-bar" role="banner" aria-label="Nova window controls">
      <div className="nova-titlebar-brand">
        <svg width="21" height="21" viewBox="0 0 24 24" aria-hidden="true"><path fill="#77ccff" d="M12 0C13 8 16 11 24 12C16 13 13 16 12 24C11 16 8 13 0 12C8 11 11 8 12 0"/></svg>
        <span className="nova-titlebar-name">Nova</span>
      </div>

      <div className="nova-titlebar-actions">
        <div id="nova-titlebar-slot" />

        <button
          id="nova-btn-minimize"
          type="button"
          className="nova-win-btn"
          aria-label="Minimize"
          title="Minimize"
          onClick={() => desktop.minimize?.()}
        >
          <svg width="10" height="2" viewBox="0 0 10 2" aria-hidden="true">
            <rect width="10" height="1.5" fill="currentColor" rx="0.75" />
          </svg>
        </button>

        <button
          id="nova-btn-maximize"
          type="button"
          className="nova-win-btn"
          aria-label={maximized ? 'Restore' : 'Maximize'}
          title={maximized ? 'Restore' : 'Maximize'}
          onClick={() => desktop.maximize?.()}
        >
          {maximized ? (
            <svg width="10" height="10" viewBox="0 0 10 10" fill="none" aria-hidden="true">
              <path d="M2.5 2.5V1h6.5v6.5H7.5" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
              <rect x="1" y="2.5" width="6.5" height="6.5" stroke="currentColor" strokeWidth="1.3" rx="0.8" />
            </svg>
          ) : (
            <svg width="10" height="10" viewBox="0 0 10 10" fill="none" aria-hidden="true">
              <rect x="0.75" y="0.75" width="8.5" height="8.5" stroke="currentColor" strokeWidth="1.4" rx="1" />
            </svg>
          )}
        </button>

        <button
          id="nova-btn-close"
          type="button"
          className="nova-win-btn nova-win-btn-close"
          aria-label="Close Nova"
          title="Close Nova"
          onClick={() => desktop.close?.()}
        >
          <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
            <path d="M1 1l8 8M9 1l-8 8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
        </button>
      </div>
    </div>
  );
}
