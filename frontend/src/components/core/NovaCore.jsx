/**
 * NovaCore.jsx — Master Procedural 3D Nova Core Adapter
 * ══════════════════════════════════════════════════════
 * Adapts NovaHUD 3D procedural WebGL engine to the NovaCore interface.
 */

import React from 'react';
import NovaHUD from './NovaHUD.jsx';

export default function NovaCore({
  state = 'idle',
  audioAmplitude = 0,
  size = 560,
  liveMode = false,
  onClick,
}) {
  const effectiveState = liveMode && state === 'idle' ? 'live' : state;
  const scale = size / 560;

  return (
    <div
      onClick={onClick}
      style={{
        position: 'relative',
        width: size,
        height: size,
        transform: `scale(${scale})`,
        transformOrigin: 'top left',
        cursor: onClick ? 'pointer' : 'default',
      }}
    >
      <NovaHUD
        state={effectiveState}
        audioVolume={audioAmplitude}
        isListening={state === 'listening'}
        isSpeaking={state === 'speaking'}
        isLive={liveMode}
      />
    </div>
  );
}
