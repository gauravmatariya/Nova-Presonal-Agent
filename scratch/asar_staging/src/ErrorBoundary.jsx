import React from 'react';

/**
 * ErrorBoundary — Protects core application from presentation-layer crashes.
 * If any HUD/visual rendering fails, Nova core services continue without interruption.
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
    console.warn('[ErrorBoundary] Presentation-layer error caught gracefully:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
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
