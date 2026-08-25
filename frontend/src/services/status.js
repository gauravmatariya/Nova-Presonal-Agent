/**
 * NOVA Backend Status Service
 * ──────────────────────────────
 * Polls the backend health endpoint and exposes a React hook.
 * Used by the header status badge and the action launcher.
 */

import { useState, useEffect, useCallback } from 'react';

const BACKEND = 'http://127.0.0.1:8000';
const POLL_INTERVAL_MS  = 20_000; // poll every 20s when online (stable)
const RETRY_INTERVAL_MS = 8_000;  // retry every 8s when offline
const TIMEOUT_MS        = 4_000;  // 4s timeout — tolerates slow backend startup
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

function _notify(status, brainInfo) {
  _currentStatus = status;
  _brainInfo = brainInfo;
  _listeners.forEach(fn => fn({ status, brainInfo }));
}

async function _poll() {
  try {
    // Fast liveness check first
    const healthRes = await fetch(`${BACKEND}/health`, {
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!healthRes.ok) {
      _retryCount++;
      _notify(STATUS.OFFLINE, null);
      // Exponential backoff — but cap at 30s
      const backoff = Math.min(RETRY_INTERVAL_MS * Math.pow(1.5, Math.min(_retryCount - 1, 3)), 30_000);
      _schedule(Math.round(backoff));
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
        _notify(STATUS.ONLINE, null); // server up but status failed — still online
      }
    } catch {
      _notify(STATUS.ONLINE, null); // health ok, status failed — still online
    }
    _schedule(POLL_INTERVAL_MS);
  } catch {
    _retryCount++;
    // Don't flip to OFFLINE immediately if we were recently online (prevents flicker)
    if (_currentStatus === STATUS.ONLINE && _retryCount <= 2) {
      // Grace period: stay 'online' for first 2 failed pings
      _schedule(RETRY_INTERVAL_MS);
      return;
    }
    _notify(STATUS.OFFLINE, null);
    const backoff = Math.min(RETRY_INTERVAL_MS * Math.pow(1.5, Math.min(_retryCount - 1, 3)), 30_000);
    _schedule(Math.round(backoff));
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

    // Sync with current known state after mount (not during effect body)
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
    const res = await fetch(`${BACKEND}/`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
    return res.ok;
  } catch {
    return false;
  }
}

export const BACKEND_URL = BACKEND;
