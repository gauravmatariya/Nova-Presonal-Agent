import React, { useEffect, useRef, useState, useCallback } from 'react';
import { markBackendOnline } from '../../services/status.js';

// ══════════════════════════════════════════════════════════════════
// EVENT TYPE CONFIG — colors, icons, labels
// ══════════════════════════════════════════════════════════════════
const EVENT_CONFIG = {
  NOVA_THINKING:  { icon: '🧠', color: '#a78bfa', label: 'Thinking',  bg: 'rgba(167,139,250,0.12)' },
  STEP_START:     { icon: '▶️', color: '#60a5fa', label: 'Working',   bg: 'rgba(96,165,250,0.12)'  },
  STEP_DONE:      { icon: '✅', color: '#34d399', label: 'Done',      bg: 'rgba(52,211,153,0.12)'  },
  STEP_ERROR:     { icon: '⚠️', color: '#f87171', label: 'Error',     bg: 'rgba(248,113,113,0.12)' },
  BROWSER_ACTION: { icon: '🌐', color: '#fb923c', label: 'Browser',   bg: 'rgba(251,146,60,0.12)'  },
  VAULT_ACCESS:   { icon: '🔐', color: '#e879f9', label: 'Memory',    bg: 'rgba(232,121,249,0.12)' },
  VOICE_SPEAK:    { icon: '🎤', color: '#f472b6', label: 'Speaking',  bg: 'rgba(244,114,182,0.12)' },
  TASK_COMPLETE:  { icon: '🎉', color: '#4ade80', label: 'Complete',  bg: 'rgba(74,222,128,0.15)'  },
  TASK_FAILED:    { icon: '❌', color: '#ef4444', label: 'Failed',    bg: 'rgba(239,68,68,0.12)'   },
  NOVA_ONLINE:    { icon: '🌟', color: '#fbbf24', label: 'Online',    bg: 'rgba(251,191,36,0.12)'  },
  HEARTBEAT:      { icon: '💓', color: '#6b7280', label: 'Alive',     bg: 'rgba(107,114,128,0.08)' },
  TEST:           { icon: '🧪', color: '#818cf8', label: 'Test',      bg: 'rgba(129,140,248,0.12)' },
};

const DEFAULT_CONFIG = { icon: '⚡', color: '#94a3b8', label: 'Event', bg: 'rgba(148,163,184,0.10)' };

// ══════════════════════════════════════════════════════════════════
// WEBSOCKET HOOK
// ══════════════════════════════════════════════════════════════════
function useNovaWebSocket(wsUrl, onEvent) {
  const wsRef = useRef(null);
  const reconnectTimer = useRef(null);
  const [status, setStatus] = useState('connecting'); // connecting | connected | disconnected

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    try {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        setStatus('connected');
        markBackendOnline();
        // Send a ping every 25 seconds to keep alive
        const pingInterval = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping');
        }, 25000);
        ws._pingInterval = pingInterval;
      };

      ws.onmessage = (e) => {
        markBackendOnline();
        try {
          const event = JSON.parse(e.data);
          if (event.event !== 'HEARTBEAT') {
            onEvent(event);
          }
        } catch {}
      };

      ws.onerror = () => { setStatus('disconnected'); };

      ws.onclose = () => {
        setStatus('disconnected');
        clearInterval(ws._pingInterval);
        // Reconnect after 3 seconds
        reconnectTimer.current = setTimeout(() => {
          setStatus('connecting');
          connect();
        }, 3000);
      };
    } catch {
      setStatus('disconnected');
    }
  }, [wsUrl, onEvent]);

  useEffect(() => {
    connect();
    return () => {
      clearTimeout(reconnectTimer.current);
      wsRef.current?.close();
    };
  }, [connect]);

  return status;
}

// ══════════════════════════════════════════════════════════════════
// ACTIVITY FEED ITEM
// ══════════════════════════════════════════════════════════════════
function FeedItem({ event, index }) {
  const cfg = EVENT_CONFIG[event.event] || DEFAULT_CONFIG;
  const time = new Date(event.timestamp || Date.now()).toLocaleTimeString('en-IN', {
    hour: '2-digit', minute: '2-digit', second: '2-digit'
  });
  const data = event.data || {};
  const stepInfo = data.step && data.total ? `[${data.step}/${data.total}]` : '';

  return (
    <div
      className="nova-feed-item"
      style={{
        background: cfg.bg,
        borderLeft: `3px solid ${cfg.color}`,
        borderRadius: '8px',
        padding: '8px 12px',
        marginBottom: '6px',
        animation: 'feedItemIn 0.25s ease forwards',
        opacity: 0,
        animationDelay: `${Math.min(index * 0.03, 0.15)}s`,
        display: 'flex',
        alignItems: 'flex-start',
        gap: '10px',
      }}
    >
      {/* Icon */}
      <span style={{ fontSize: '1rem', lineHeight: 1.4, flexShrink: 0 }}>
        {cfg.icon}
      </span>

      {/* Content */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
          <span style={{
            fontSize: '0.65rem',
            fontWeight: 600,
            color: cfg.color,
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            background: `${cfg.color}22`,
            padding: '1px 6px',
            borderRadius: '4px',
            flexShrink: 0,
          }}>
            {cfg.label}
          </span>
          {stepInfo && (
            <span style={{ fontSize: '0.6rem', color: '#6b7280' }}>{stepInfo}</span>
          )}
          <span style={{ fontSize: '0.6rem', color: '#4b5563', marginLeft: 'auto', flexShrink: 0 }}>
            {time}
          </span>
        </div>
        <div style={{
          fontSize: '0.78rem',
          color: '#e2e8f0',
          marginTop: '3px',
          lineHeight: 1.4,
          wordBreak: 'break-word',
        }}>
          {data.message || ''}
        </div>
        {data.url && (
          <div style={{
            fontSize: '0.68rem',
            color: '#60a5fa',
            marginTop: '2px',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}>
            🔗 {data.url}
          </div>
        )}
        {data.error && (
          <div style={{
            fontSize: '0.68rem',
            color: '#f87171',
            marginTop: '2px',
            fontFamily: 'monospace',
          }}>
            {data.error.slice(0, 120)}
          </div>
        )}
      </div>
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════
// CONNECTION STATUS DOT
// ══════════════════════════════════════════════════════════════════
function StatusDot({ status }) {
  const colors = { connected: '#34d399', connecting: '#fbbf24', disconnected: '#f87171' };
  const labels = { connected: 'Live', connecting: 'Connecting...', disconnected: 'Reconnecting...' };
  const color = colors[status] || '#6b7280';

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
      <div style={{
        width: '8px', height: '8px', borderRadius: '50%',
        background: color,
        boxShadow: status === 'connected' ? `0 0 6px ${color}` : 'none',
        animation: status === 'connected' ? 'pulse 2s infinite' : 'none',
      }} />
      <span style={{ fontSize: '0.65rem', color, fontWeight: 600 }}>
        {labels[status]}
      </span>
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════
// MAIN COMPONENT
// ══════════════════════════════════════════════════════════════════
export default function NovaActivityFeed({
  wsUrl = `ws://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/ws/nova-status`,
  maxItems = 50,
  collapsed = false,
  onCollapse,
  style = {},
}) {
  const [events, setEvents] = useState([]);
  const [isCollapsed, setIsCollapsed] = useState(collapsed);
  const [taskName, setTaskName] = useState('');
  const feedRef = useRef(null);
  const autoScroll = useRef(true);

  const handleEvent = useCallback((event) => {
    setEvents(prev => {
      const newEvents = [...prev, { ...event, _id: `${Date.now()}_${Math.random()}` }];
      return newEvents.slice(-maxItems); // Keep last N events
    });

    // Update current task name
    if (event.data?.task) {
      setTaskName(event.data.task.slice(0, 50));
    }
    if (event.event === 'TASK_COMPLETE' || event.event === 'TASK_FAILED') {
      setTimeout(() => setTaskName(''), 3000);
    }
  }, [maxItems]);

  const wsStatus = useNovaWebSocket(wsUrl, handleEvent);

  // Auto-scroll to bottom
  useEffect(() => {
    if (autoScroll.current && feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight;
    }
  }, [events]);

  const handleScroll = () => {
    if (!feedRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = feedRef.current;
    autoScroll.current = scrollHeight - scrollTop - clientHeight < 50;
  };

  const toggleCollapse = () => {
    const next = !isCollapsed;
    setIsCollapsed(next);
    onCollapse?.(next);
  };

  const clearFeed = () => setEvents([]);

  return (
    <>
      {/* Keyframe animations */}
      <style>{`
        @keyframes feedItemIn {
          from { opacity: 0; transform: translateX(-8px); }
          to   { opacity: 1; transform: translateX(0); }
        }
        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.5; }
        }
        .nova-feed-scroll::-webkit-scrollbar { width: 4px; }
        .nova-feed-scroll::-webkit-scrollbar-track { background: transparent; }
        .nova-feed-scroll::-webkit-scrollbar-thumb {
          background: rgba(167,139,250,0.3);
          border-radius: 2px;
        }
        .nova-feed-scroll::-webkit-scrollbar-thumb:hover {
          background: rgba(167,139,250,0.6);
        }
        .nova-feed-btn {
          background: rgba(255,255,255,0.06);
          border: 1px solid rgba(255,255,255,0.1);
          border-radius: 6px;
          color: #94a3b8;
          font-size: 0.65rem;
          padding: 3px 8px;
          cursor: pointer;
          transition: all 0.2s;
        }
        .nova-feed-btn:hover {
          background: rgba(255,255,255,0.12);
          color: #e2e8f0;
        }
      `}</style>

      <div style={{
        width: '100%',
        background: 'rgba(10, 10, 20, 0.75)',
        backdropFilter: 'blur(20px)',
        border: '1px solid rgba(167, 139, 250, 0.2)',
        borderRadius: '16px',
        overflow: 'hidden',
        fontFamily: "'Inter', 'Segoe UI', sans-serif",
        boxShadow: '0 4px 32px rgba(0,0,0,0.4), inset 0 1px 0 rgba(255,255,255,0.05)',
        ...style,
      }}>
        {/* Header */}
        <div style={{
          padding: '10px 14px',
          borderBottom: '1px solid rgba(167,139,250,0.15)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: 'rgba(167,139,250,0.05)',
          cursor: 'pointer',
        }}
          onClick={toggleCollapse}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span style={{ fontSize: '1rem' }}>⚡</span>
            <div>
              <div style={{
                fontSize: '0.75rem',
                fontWeight: 700,
                color: '#a78bfa',
                letterSpacing: '0.08em',
                textTransform: 'uppercase',
              }}>
                Nova Activity
              </div>
              {taskName && (
                <div style={{ fontSize: '0.63rem', color: '#6b7280', marginTop: '1px' }}>
                  {taskName}...
                </div>
              )}
            </div>
            <StatusDot status={wsStatus} />
          </div>

          <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
            {events.length > 0 && (
              <button
                className="nova-feed-btn"
                onClick={(e) => { e.stopPropagation(); clearFeed(); }}
              >
                Clear
              </button>
            )}
            <span style={{
              fontSize: '0.6rem',
              color: '#6b7280',
              background: 'rgba(107,114,128,0.15)',
              padding: '2px 6px',
              borderRadius: '10px',
            }}>
              {events.length}/{maxItems}
            </span>
            <span style={{ color: '#6b7280', fontSize: '0.7rem' }}>
              {isCollapsed ? '▲' : '▼'}
            </span>
          </div>
        </div>

        {/* Feed */}
        {!isCollapsed && (
          <div
            ref={feedRef}
            className="nova-feed-scroll"
            onScroll={handleScroll}
            style={{
              maxHeight: '320px',
              overflowY: 'auto',
              padding: '10px',
            }}
          >
            {events.length === 0 ? (
              <div style={{
                textAlign: 'center',
                padding: '30px 20px',
                color: '#4b5563',
                fontSize: '0.75rem',
              }}>
                <div style={{ fontSize: '2rem', marginBottom: '8px' }}>⚡</div>
                <div>Nova's actions will appear here in real-time</div>
                <div style={{ fontSize: '0.65rem', marginTop: '6px', color: '#374151' }}>
                  Waiting for activity...
                </div>
              </div>
            ) : (
              events.map((event, i) => (
                <FeedItem key={event._id} event={event} index={i} />
              ))
            )}
          </div>
        )}
      </div>
    </>
  );
}
