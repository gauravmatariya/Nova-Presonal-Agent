/**
 * NOVA Backend Status Service
 * ──────────────────────────────
 * Polls the backend health endpoint and exposes a React hook.
 * Used by the header status badge and the action launcher.
 */

import { useState, useEffect, useCallback } from 'react';

const BACKEND = 'http://127.0.0.1:8000';
const POLL_INTERVAL_MS  = 15_000; // PERF: poll every 15s when online (was 8s)
const RETRY_INTERVAL_MS = 6_000;  // PERF: retry every 6s when offline (was 4s)
const TIMEOUT_MS        = 2_000;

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
      _notify(STATUS.OFFLINE, null);
      _schedule(RETRY_INTERVAL_MS);
      return;
    }
    // Full status for brain info
    const statusRes = await fetch(`${BACKEND}/api/status`, {
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (statusRes.ok) {
      const data = await statusRes.json();
      _notify(STATUS.ONLINE, data.brain || null);
    } else {
      _notify(STATUS.ONLINE, null); // server up but status failed — still online
    }
    _schedule(POLL_INTERVAL_MS);
  } catch {
    _notify(STATUS.OFFLINE, null);
    _schedule(RETRY_INTERVAL_MS);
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
