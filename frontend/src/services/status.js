/**
 * NOVA Backend Status Service
 * ──────────────────────────────
 * Polls the backend health endpoint and exposes a React hook.
 * Used by the header status badge and the action launcher.
 */

import { useState, useEffect, useCallback } from 'react';

const BACKEND = `http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}`;
const POLL_INTERVAL_MS  = 10_000; // poll every 10s when online (stable)
const RETRY_INTERVAL_MS = 2_500;  // retry every 2.5s when offline (fast reconnect)
const TIMEOUT_MS        = 5_000;  // 5s timeout — tolerates slow backend startup or heavy AI calls
let _retryCount = 0;

export const STATUS = {
  CHECKING:  'checking',
  ONLINE:    'online',
  OFFLINE:   'offline',
};

/** Shared singleton so multiple consumers share one poll. */
const _listeners = new Set();

let _currentStatus = STATUS.CHECKING;
let _brainInfo = null;
let _pollTimer = null;
let _isPolling = false;

function _notify(status, brainInfo) {
  _currentStatus = status;
  _brainInfo = brainInfo;
  _listeners.forEach(fn => fn({ status, brainInfo }));
}

/** Immediately mark online from external signals (e.g. active WebSocket) */
export function markBackendOnline(brainInfo = null) {
  _retryCount = 0;
  if (_currentStatus !== STATUS.ONLINE || (brainInfo && !_brainInfo)) {
    _notify(STATUS.ONLINE, brainInfo || _brainInfo);
  }
}

async function _poll() {
  if (_isPolling) return;
  _isPolling = true;

  try {
    // Fast liveness check first — try /health, fallback to /
    let healthOk = false;
    try {
      const healthRes = await fetch(`${BACKEND}/health`, {
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      healthOk = healthRes.ok;
    } catch {
      // Fallback probe to root
      try {
        const rootRes = await fetch(`${BACKEND}/`, {
          signal: AbortSignal.timeout(TIMEOUT_MS),
        });
        healthOk = rootRes.ok;
      } catch {
        healthOk = false;
      }
    }

    if (!healthOk) {
      _retryCount++;
      // Grace period: don't flicker to OFFLINE on 1st or 2nd transient fail
      if (_currentStatus === STATUS.ONLINE && _retryCount <= 2) {
        _schedule(RETRY_INTERVAL_MS);
        _isPolling = false;
        return;
      }
      _notify(STATUS.OFFLINE, null);
      _schedule(RETRY_INTERVAL_MS);
      _isPolling = false;
      return;
    }

    // Online — reset retry count
    _retryCount = 0;

    // Full status for brain info
    try {
      const statusRes = await fetch(`${BACKEND}/api/status`, {
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      if (statusRes.ok) {
        const data = await statusRes.json();
        _notify(STATUS.ONLINE, data.brain || null);
      } else {
        _notify(STATUS.ONLINE, _brainInfo); // server up — stay online
      }
    } catch {
      _notify(STATUS.ONLINE, _brainInfo); // health ok — stay online
    }

    _schedule(POLL_INTERVAL_MS);
  } catch {
    _retryCount++;
    if (_currentStatus === STATUS.ONLINE && _retryCount <= 2) {
      _schedule(RETRY_INTERVAL_MS);
    } else {
      _notify(STATUS.OFFLINE, null);
      _schedule(RETRY_INTERVAL_MS);
    }
  } finally {
    _isPolling = false;
  }
}

function _schedule(ms) {
  clearTimeout(_pollTimer);
  _pollTimer = setTimeout(_poll, ms);
}

/** Start the singleton poller (safe to call multiple times). */
function _startPoller() {
  if (_pollTimer !== null) return;
  _poll();
}

// Auto-trigger immediate ping on window focus or network resume
if (typeof window !== 'undefined') {
  window.addEventListener('focus', () => {
    clearTimeout(_pollTimer);
    _poll();
  });
  window.addEventListener('online', () => {
    clearTimeout(_pollTimer);
    _poll();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      clearTimeout(_pollTimer);
      _poll();
    }
  });
}

/**
 * React hook — returns { status, brainInfo, recheck }.
 * Re-renders whenever backend status changes.
 */
export function useBackendStatus() {
  const [state, setState] = useState({ status: _currentStatus, brainInfo: _brainInfo });

  useEffect(() => {
    const listener = (s) => setState(s);
    _listeners.add(listener);
    _startPoller();

    // Sync with current known state after mount
    const syncTimer = setTimeout(() => {
      setState({ status: _currentStatus, brainInfo: _brainInfo });
    }, 0);

    return () => {
      _listeners.delete(listener);
      clearTimeout(syncTimer);
    };
  }, []);

  const recheck = useCallback(() => {
    setState({ status: STATUS.CHECKING, brainInfo: null });
    _notify(STATUS.CHECKING, null);
    clearTimeout(_pollTimer);
    _pollTimer = null;
    _poll();
  }, []);

  return { ...state, recheck };
}

/** Plain async check — used by non-React code (action launcher, etc.) */
export async function checkBackendOnce() {
  try {
    const res = await fetch(`${BACKEND}/health`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
    return res.ok;
  } catch {
    try {
      const res2 = await fetch(`${BACKEND}/`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
      return res2.ok;
    } catch {
      return false;
    }
  }
}

export const BACKEND_URL = BACKEND;

