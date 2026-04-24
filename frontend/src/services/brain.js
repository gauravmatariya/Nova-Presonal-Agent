/**
 * JARVIS Brain Service — Frontend Client
 * ────────────────────────────────────────
 * Sends messages to the backend brain.
 * Falls back gracefully to the local reply engine if backend is down.
 *
 * To connect a real AI: start the backend and change brain.provider
 * in jarvis.config.json from "local" to "ollama", "openai", etc.
 */

const BACKEND = 'http://localhost:8000';
let _available = null;
let _availableCheckedAt = 0;
const CACHE_MS = 10_000; // re-check backend every 10s

/**
 * Check if backend brain is available (with caching).
 */
async function isBrainAvailable() {
  const now = Date.now();
  if (_available !== null && now - _availableCheckedAt < CACHE_MS) {
    return _available;
  }
  try {
    const res = await fetch(`${BACKEND}/`, { signal: AbortSignal.timeout(1500) });
    _available = res.ok;
  } catch {
    _available = false;
  }
  _availableCheckedAt = now;
  return _available;
}

/**
 * Ask the brain a question.
 *
 * @param {string} message       - User's message
 * @param {string} sessionId     - Session ID for memory context
 * @returns {Promise<string|null>} - Reply text, or null if backend unavailable/local
 */
export async function askBrain(message, sessionId = 'default') {
  const available = await isBrainAvailable();
  if (!available) return null; // caller uses local fallback

  try {
    const res = await fetch(`${BACKEND}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, session_id: sessionId }),
      signal: AbortSignal.timeout(15_000),
    });

    if (res.status === 501) return null; // Local brain → use frontend engine
    if (!res.ok) return null;

    const data = await res.json();
    return data.reply || null;
  } catch {
    return null;
  }
}

/**
 * Get backend brain status.
 */
export async function getBrainStatus() {
  try {
    const res = await fetch(`${BACKEND}/api/status`, { signal: AbortSignal.timeout(2000) });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

/**
 * Clear conversation memory for a session.
 */
export async function clearMemory(sessionId = 'default') {
  try {
    await fetch(`${BACKEND}/api/memory/${sessionId}`, {
      method: 'DELETE',
      signal: AbortSignal.timeout(3000),
    });
  } catch {
    // Silently ignore — memory will clear on next backend restart anyway
  }
}
