/**
 * NOVA Brain Service v3 — Streaming + Interrupt-Aware
 * ────────────────────────────────────────────────────────────────────
 * Supports two modes:
 *   1. askBrain()       — classic full-response (fallback)
 *   2. askBrainStream() — SSE streaming, sentence-by-sentence
 *
 * The streaming path lets the frontend start TTS on the FIRST
 * sentence while the backend is still generating the rest.
 * AbortController support enables instant cancellation on interrupt.
 *
 * Features:
 *   - Streaming chat with SSE (Server-Sent Events)
 *   - Cancelable requests via AbortController
 *   - Emotion / context / suggestion intelligence passthrough
 *   - Graceful fallback to classic endpoint
 */

const BACKEND = `http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}`;
let _available = null;
let _availableCheckedAt = 0;
const CACHE_MS = 30_000;  // Cache availability for 30s — reduces redundant pings

// ── Last response intelligence data (accessible to UI) ───────────
let _lastEmotion = null;
let _lastContext = null;
let _lastSuggestion = null;

// ── Active stream abort controller ──────────────────────────────
let _activeAbort = null;

/**
 * Check if backend brain is available (with caching).
 */
async function isBrainAvailable() {
  const now = Date.now();
  if (_available !== null && now - _availableCheckedAt < (_available ? CACHE_MS : 700)) {
    return _available;
  }
  try {
    const res = await fetch(`${BACKEND}/health`, { signal: AbortSignal.timeout(4000) });
    _available = res.ok;
  } catch {
    // If we had a recent positive, keep it alive for a short grace period
    if (_available === true && now - _availableCheckedAt < 15_000) {
      return true;
    }
    _available = false;
  }
  _availableCheckedAt = now;
  return _available;
}

/**
 * Abort any in-flight brain request (streaming or classic).
 * Called when user interrupts NOVA while she's speaking/thinking.
 */
export function abortBrainRequest() {
  if (_activeAbort) {
    _activeAbort.abort();
    _activeAbort = null;
    console.log('[NOVA Brain] Request aborted (user interrupt)');
  }
}

/**
 * Streaming chat via SSE — sentence-by-sentence delivery.
 *
 * @param {string} message         - User's message
 * @param {object} callbacks       - Event handlers
 * @param {function} callbacks.onSentence  - (text, index, total) => void
 * @param {function} callbacks.onEmotion   - (emotionData) => void
 * @param {function} callbacks.onContext   - (contextData) => void
 * @param {function} callbacks.onActions   - (actionsArray) => void
 * @param {function} callbacks.onProgress  - (message, {completed, total}) => void
 * @param {function} callbacks.onDone      - (fullText, metadata) => void
 * @param {function} callbacks.onError     - (errorMessage) => void
 * @param {string} sessionId       - Session ID for memory context
 * @returns {Promise<boolean>}     - true if stream completed, false if fallback needed
 */
export async function askBrainStream(message, callbacks = {}, sessionId = 'default') {
  // Abort any previous in-flight request
  abortBrainRequest();

  const abort = new AbortController();
  _activeAbort = abort;
  let reader;

  try {
    // Wait for the signed-in local service on cold start. Never replay a POST.
    if (!await isBrainAvailable()) {
      if (abort.signal.aborted) return true;
      if (!globalThis.novaDesktop?.repairService) return false;
      callbacks.onProgress?.('Starting Nova on this PC…');
      const ready = await globalThis.novaDesktop.repairService();
      if (!ready && !abort.signal.aborted) return false;
    }
    if (abort.signal.aborted) return true;
    const res = await fetch(`${BACKEND}/api/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, session_id: sessionId }),
      signal: abort.signal,
    });

    if (!res.ok) {
      // Non-200 — fallback to classic
      console.warn(`[NOVA Brain] Stream endpoint ${res.status}, falling back`);
      return false;
    }

    reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (abort.signal.aborted) return true;
      buffer += decoder.decode(value, { stream: !done });
      if (done) buffer += '\n';

      // Parse SSE lines
      const lines = buffer.split('\n');
      buffer = lines.pop() || ''; // keep incomplete line

      for (const line of lines) {
        if (abort.signal.aborted) return true;
        if (!line.startsWith('data:')) continue;
        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;

        let event;
        try { event = JSON.parse(jsonStr); } catch { continue; }
        switch (event?.type) {
            case 'sentence':
              callbacks.onSentence?.(event.text, event.index, event.total);
              break;

            case 'result_card':
              callbacks.onResultCard?.(event.items);
              break;

            case 'task_progress':
            case 'progress':
            case 'status':
              // RUNNING heartbeats keep the stream open without replacing the last task.
              if (event.text || event.message || Number.isInteger(event.total)) {
                callbacks.onProgress?.(event.text || event.message, {
                  completed: event.completed, total: event.total, goalId: event.goal_id,
                });
              }
              break;

            case 'emotion':
              _lastEmotion = event.emotion;
              callbacks.onEmotion?.(event.emotion);
              break;

            case 'context':
              _lastContext = event.context;
              _lastSuggestion = event.context?.suggestion || null;
              callbacks.onContext?.(event.context);
              break;

            case 'actions':
              callbacks.onActions?.(event.actions);
              if (event.actions?.length > 0) {
                console.log('[NOVA] AI executed actions:', event.actions);
              }
              break;

            case 'needs_user':
              callbacks.onNeedsUser?.(event.message || event.error || 'Action needs your input.');
              break;

            case 'done':
              await callbacks.onDone?.(event.full_text, {
                sources: event.sources || [],
                skipTts: event.skip_tts === true,
                success: event.success !== false && !event.cancelled && event.provider !== 'error',
                status: event.cancelled ? 'CANCELLED' : event.status,
                goals: Array.isArray(event.goals) ? event.goals : [],
              });
              return true;

            case 'error':
              {
                const errMsg = event.error || event.message || 'Processing error';
                console.warn('[NOVA Brain] Stream error:', errMsg);
                await callbacks.onError?.(errMsg);
                return false;
              }
        }
      }
      // Closing after partial output does not prove the action succeeded.
      if (done) return false;
    }

  } catch (err) {
    if (abort.signal.aborted) {
      console.log('[NOVA Brain] Stream aborted (interrupt)');
      return true; // intentional abort, not an error
    }
    console.warn('[NOVA Brain] Stream failed:', err.message);
    return false;
  } finally {
    reader?.cancel().catch(() => {});
    if (_activeAbort === abort) _activeAbort = null;
  }
}

/**
 * Classic (non-streaming) chat — full response in one request.
 * Used as fallback when streaming is unavailable.
 *
 * @param {string} message       - User's message
 * @param {string} sessionId     - Session ID for memory context
 * @returns {Promise<string|null>} - Reply text, or null if backend unavailable/local
 */
export async function askBrain(message, sessionId = 'default') {
  const available = await isBrainAvailable();
  if (!available) return null;

  // Abort any previous request
  abortBrainRequest();

  // Try up to 2 times with a short delay between retries
  for (let attempt = 0; attempt < 2; attempt++) {
    if (attempt > 0) {
      await new Promise(r => setTimeout(r, 500));
      console.log('[NOVA Brain] Retrying classic request...');
    }

    const abort = new AbortController();
    _activeAbort = abort;

    try {
      const res = await fetch(`${BACKEND}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, session_id: sessionId }),
        signal: abort.signal,
      });

      if (!res.ok) continue;

      const data = await res.json();

      // Store intelligence data for UI access
      if (data.emotion) {
        _lastEmotion = data.emotion;
      }
      if (data.context) {
        _lastContext = data.context;
        _lastSuggestion = data.context.suggestion || null;
      }

      // If the AI executed actions, log them
      if (data.actions && data.actions.length > 0) {
        console.log('[NOVA] AI executed actions:', data.actions);
      }

      _activeAbort = null;
      return data.reply || null;
    } catch (err) {
      if (err.name === 'AbortError') return null;
      console.warn(`[NOVA Brain] Classic attempt ${attempt + 1} failed:`, err.message);
      continue;
    }
  }

  _activeAbort = null;
  return null;
}

/**
 * Get the smart greeting from backend (personalized, time-aware).
 * Falls back to a local greeting if backend is unavailable.
 */
export async function getSmartGreeting() {
  try {
    const res = await fetch(`${BACKEND}/api/intelligence/greeting`, {
      signal: AbortSignal.timeout(3000),
    });
    if (!res.ok) return null;
    const data = await res.json();
    return data.greeting || null;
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
    const response = await fetch(`${BACKEND}/api/memory/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
      signal: AbortSignal.timeout(3000),
    });
    if (!response.ok) return false;
    // Reset local intelligence state
    _lastEmotion = null;
    _lastContext = null;
    _lastSuggestion = null;
    return true;
  } catch {
    return false;
  }
}

/**
 * Access last detected emotion from chat response.
 * @returns {{ detected: string, confidence: number, response_style: string } | null}
 */
export function getLastEmotion() { return _lastEmotion; }

/**
 * Access last context summary from chat response.
 * @returns {{ message_count: number, topic: string, suggestion: string } | null}
 */
export function getLastContext() { return _lastContext; }

/**
 * Access last proactive suggestion (if any).
 * @returns {string|null}
 */
export function getLastSuggestion() {
  const s = _lastSuggestion;
  _lastSuggestion = null; // consume once
  return s;
}
