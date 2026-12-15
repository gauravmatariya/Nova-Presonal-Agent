import React from 'react';

/**
 * ErrorBoundary — Protects Nova presentation and app shell from uncaught React crashes.
 * When level="app", renders an interactive recovery UI while keeping GlobalWindowBar accessible.
 */
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    console.warn('[ErrorBoundary] Caught error gracefully:', error, errorInfo);
  }

  handleRetry = () => {
    this.setState({ hasError: false, error: null });
  };

  handleReload = () => {
    if (typeof window !== 'undefined') window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
      }
      if (this.props.level === 'app') {
        return (
          <div
            role="alert"
            style={{
              position: 'fixed',
              inset: 0,
              padding: '64px 24px 32px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              background: 'radial-gradient(circle at 50% 35%, rgba(0,229,255,0.08), #030712 65%)',
              color: '#e8f4ff',
              fontFamily: "'Space Grotesk', 'Segoe UI', sans-serif",
              zIndex: 100,
            }}
          >
            <div style={{
              width: 'min(480px, 92vw)',
              padding: '28px 26px',
              borderRadius: 20,
              background: 'rgba(8, 18, 36, 0.92)',
              border: '1px solid rgba(0, 229, 255, 0.25)',
              boxShadow: '0 24px 70px rgba(0, 0, 0, 0.7)',
            }}>
              <div style={{
                fontFamily: "'Orbitron', sans-serif",
                fontSize: '0.72rem',
                letterSpacing: '0.24em',
                color: '#00e5ff',
                marginBottom: 8,
              }}>
                NOVA RECOVERY MODE
              </div>
              <h1 style={{ fontSize: '1.35rem', fontWeight: 600, margin: '0 0 10px' }}>
                Something interrupted the interface
              </h1>
              <p style={{ color: '#9bb3cc', fontSize: '0.92rem', lineHeight: 1.55, margin: '0 0 20px' }}>
                Your account and local data remain intact. Retry rendering or reload Nova to resume cleanly.
              </p>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={this.handleRetry}
                  style={{
                    flex: '1 1 140px',
                    padding: '11px 16px',
                    borderRadius: 10,
                    border: 'none',
                    background: '#78eee2',
                    color: '#071825',
                    fontWeight: 700,
                    cursor: 'pointer',
                  }}
                >
                  Try again
                </button>
                <button
                  type="button"
                  onClick={this.handleReload}
                  style={{
                    flex: '1 1 140px',
                    padding: '11px 16px',
                    borderRadius: 10,
                    border: '1px solid rgba(0, 229, 255, 0.35)',
                    background: 'rgba(0, 229, 255, 0.08)',
                    color: '#e8f4ff',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  Reload Nova
                </button>
              </div>
            </div>
          </div>
        );
      }
      return (
        <div style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          pointerEvents: 'none',
          color: 'rgba(0,229,255,0.6)',
          fontFamily: "'Orbitron', sans-serif",
          fontSize: '0.8rem',
          letterSpacing: '0.15em',
          background: 'radial-gradient(circle, rgba(0,229,255,0.05) 0%, transparent 70%)',
        }}>
          <div style={{ fontSize: '1.4rem', fontWeight: 900, marginBottom: 8, color: '#00e5ff' }}>
            N.O.V.A.
          </div>
          <div>CORE SYSTEM ONLINE // HUD SAFE MODE</div>
        </div>
      );
    }
    return this.props.children;
  }
}
