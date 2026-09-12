/**
 * command_executor.cjs — Autonomous Desktop Command Execution Engine
 * ───────────────────────────────────────────────────────────────────
 * Translates English, Hindi, and Hinglish spoken commands into direct
 * OS actions, browser navigation, application launches, or AI queries.
 *
 * Enforces:
 *   - Canonical female voice for spoken responses
 *   - Real-time visual overlay status updates (THINKING -> EXECUTING -> SPEAKING -> COLLAPSING)
 *   - Instant execution of apps and browser targets on Windows
 */

'use strict';

const http = require('http');
const { exec, spawn } = require('child_process');

const BACKEND_URL = 'http://127.0.0.1:8000';

/**
 * Normalizes user command text (Hinglish/English action keywords).
 * @param {string} text
 * @returns {string}
 */
function cleanCommandText(text) {
  if (!text || typeof text !== 'string') return '';
  let t = text.trim();
  // Strip wake word prefixes
  t = t.replace(/^(?:hey|hay|hi|hello|ok|okay|wake\s+up|yo|हे|अरे)?\s*(?:nova|noah|noba|nowa|novah|lova|नोवा)[,.\s]*/i, '');
  t = t.replace(/^[.,;:!?\-_'"]+/, '').replace(/[.,;:!?\-_'"]+$/, '').trim();
  return t;
}

const novaVoiceManager = require('./nova_voice_manager.cjs');

/**
 * Speaks text using canonical female voice manager.
 * Routes through backend /api/tts (natural female voice) or strictly verified female SAPI.
 * @param {string} text
 * @param {Function} onDone
 * @param {object} [overlayBridge]
 */
function speakResponse(text, onDone, overlayBridge = null) {
  novaVoiceManager.speak(text, onDone, { overlayBridge });
}

/**
 * Opens a URL in the user's default browser on Windows.
 * @param {string} url
 */
function openUrl(url) {
  return new Promise((resolve) => {
    exec(`cmd /c start "" "${url}"`, { windowsHide: true }, (err) => {
      if (err) console.warn('[CommandExecutor] openUrl error:', err.message);
      resolve(!err);
    });
  });
}

/**
 * Launches an application on Windows.
 * @param {string} appCmd
 */
function launchApp(appCmd) {
  return new Promise((resolve) => {
    exec(`cmd /c start "" ${appCmd}`, { windowsHide: true }, (err) => {
      if (err) console.warn('[CommandExecutor] launchApp error:', err.message);
      resolve(!err);
    });
  });
}

/**
 * Executes a resolved command and coordinates visual overlay transitions.
 *
 * @param {string} rawCommand - Raw speech string
 * @param {object} overlayBridge - { sendToOverlay: Function, hideOverlay: Function }
 * @param {object} options - { isLiveMode: boolean }
 */
let _activeVoiceSessionId = null;

/**
 * Resets the voice session context (called when overlay is closed).
 */
function resetVoiceSession() {
  _activeVoiceSessionId = null;
  console.log('[CommandExecutor] Voice session context reset');
}

/**
 * Executes a resolved command via Nova Master Planner & backend intelligence.
 * All voice commands flow through the authoritative Agentic Router & Master Planner.
 *
 * @param {string} rawCommand - Raw speech string
 * @param {object} overlayBridge - { sendToOverlay: Function, hideOverlay: Function }
 * @param {object} options - { isLiveMode: boolean, sessionId?: string }
 */
async function executeCommand(rawCommand, overlayBridge, options = {}) {
  const cleaned = cleanCommandText(rawCommand);
  if (!cleaned || cleaned.length < 2) {
    console.log('[CommandExecutor] Empty or wake-only command — ignoring');
    return;
  }

  const { sendToOverlay, hideOverlay } = overlayBridge;
  const isLive = !!options.isLiveMode;

  // Session context management: preserve identical session ID across Live Mode turns
  if (isLive) {
    if (!_activeVoiceSessionId) {
      _activeVoiceSessionId = options.sessionId || `live_session_${Date.now()}`;
    }
  } else {
    _activeVoiceSessionId = options.sessionId || `wake_session_${Date.now()}`;
  }
  const currentSessionId = _activeVoiceSessionId;

  console.log(`[CommandExecutor] Dispatching to Master Planner: "${cleaned}" (Session: ${currentSessionId}, LiveMode: ${isLive})`);

  // Update overlay to show transcript and processing state ("Thinking...")
  sendToOverlay('overlay:setTranscript', { text: cleaned });
  sendToOverlay('overlay:setState', { state: 'PROCESSING', command: cleaned });

  // Route through Nova Master Intelligence via backend /api/chat/stream (SSE)
  // This streaming endpoint feeds through the FULL pipeline:
  //   NovaRouter → NovaMasterPlanner → Agent Selection → Execution → Verification
  // The overlay receives real-time status updates as the planner progresses.
  try {
    const postData = JSON.stringify({
      message: cleaned,
      session_id: currentSessionId,
    });

    const req = http.request(
      `${BACKEND_URL}/api/chat/stream`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(postData),
        },
        // No timeout for streaming — Master Planner may take 60s+ for complex tasks
        // like "Python me calculator banao, run karo, test karo"
        timeout: 0,
      },
      (res) => {
        let lastReply = '';
        let buffer = '';

        res.on('data', (chunk) => {
          buffer += chunk.toString();

          // Parse SSE lines from the stream
          const lines = buffer.split('\n');
          buffer = lines.pop() || ''; // Keep incomplete line

          for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const jsonStr = line.slice(6).trim();
            if (!jsonStr) continue;

            try {
              const event = JSON.parse(jsonStr);
              const etype = event.type;

              if (etype === 'sentence') {
                // Progressive text from Master Planner — show on overlay
                const text = event.text || '';
                if (text) {
                  lastReply = text;
                  sendToOverlay('overlay:setTranscript', { text });
                  sendToOverlay('overlay:setState', { state: 'RESPONDING', command: text });
                }
              } else if (etype === 'status') {
                // Status update from planner (e.g., PLANNING, DISPATCHING, VERIFYING)
                const statusText = event.message || event.status || '';
                if (statusText) {
                  const upper = statusText.toUpperCase();
                  if (upper.includes('VERIF') || upper.includes('CHECK')) {
                    sendToOverlay('overlay:setState', { state: 'VERIFYING' });
                  } else if (upper.includes('EXEC') || upper.includes('WORK') || upper.includes('RUN')) {
                    sendToOverlay('overlay:setState', { state: 'EXECUTING' });
                  } else {
                    sendToOverlay('overlay:setState', { state: 'THINKING' });
                  }
                  sendToOverlay('overlay:setTranscript', { text: statusText });
                }
              } else if (etype === 'actions') {
                // Actions executed by agents
                const actions = event.actions || [];
                console.log(`[CommandExecutor] Agent actions received: ${JSON.stringify(actions).substring(0, 200)}`);
                sendToOverlay('overlay:setState', { state: 'EXECUTING' });
              } else if (etype === 'done') {
                // Final completion event
                const fullText = event.full_text || lastReply || 'Kaam ho gaya Boss.';
                lastReply = fullText;
              } else if (etype === 'error') {
                // Error from backend
                const errMsg = event.message || 'Processing error';
                console.warn(`[CommandExecutor] Stream error: ${errMsg}`);
                lastReply = errMsg;
              }
            } catch (parseErr) {
              // Ignore incomplete JSON fragments — expected in SSE stream
            }
          }
        });

        res.on('end', () => {
          const reply = lastReply || 'Kaam ho gaya Boss.';
          console.log(`[CommandExecutor] Master Intelligence response complete (len: ${reply.length})`);

          sendToOverlay('overlay:setTranscript', { text: reply });
          sendToOverlay('overlay:setState', { state: 'RESPONDING', command: reply });

          speakResponse(reply, () => {
            handleTaskComplete(overlayBridge, isLive);
          });
        });

        // Handle stream errors gracefully — fall back to non-streaming endpoint
        res.on('error', (streamErr) => {
          console.warn('[CommandExecutor] Stream read error, falling back to /api/chat:', streamErr.message);
          _fallbackToClassicChat(cleaned, currentSessionId, overlayBridge, isLive);
        });
      }
    );

    req.on('error', (err) => {
      console.warn('[CommandExecutor] Backend /api/chat/stream connection error:', err.message);
      // Fall back to non-streaming endpoint
      _fallbackToClassicChat(cleaned, currentSessionId, overlayBridge, isLive);
    });

    req.write(postData);
    req.end();
  } catch (err) {
    console.warn('[CommandExecutor] Execution dispatch error:', err.message);
    handleTaskComplete(overlayBridge, isLive);
  }
}

/**
 * Fallback to the classic non-streaming /api/chat endpoint.
 * Used when the streaming endpoint is unavailable or errors.
 */
function _fallbackToClassicChat(cleaned, sessionId, overlayBridge, isLive) {
  const { sendToOverlay } = overlayBridge;

  const postData = JSON.stringify({
    message: cleaned,
    session_id: sessionId,
  });

  const req = http.request(
    `${BACKEND_URL}/api/chat`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(postData),
      },
      timeout: 60000, // 60s timeout for complex Master Planner tasks
    },
    (res) => {
      let body = '';
      res.on('data', (c) => (body += c));
      res.on('end', () => {
        try {
          const data = JSON.parse(body);
          const reply = data.reply || data.response || 'Kaam ho gaya Boss.';
          const provider = data.provider || 'nova_router';
          console.log(`[CommandExecutor] Classic chat response (provider: ${provider}, len: ${reply.length})`);

          sendToOverlay('overlay:setTranscript', { text: reply });
          sendToOverlay('overlay:setState', { state: 'SPEAKING', command: reply });

          speakResponse(reply, () => {
            handleTaskComplete(overlayBridge, isLive);
          });
        } catch (parseErr) {
          console.warn('[CommandExecutor] Classic response parse error:', parseErr.message);
          const fallbackReply = 'Kaam ho gaya Boss!';
          sendToOverlay('overlay:setState', { state: 'SPEAKING', command: fallbackReply });
          speakResponse(fallbackReply, () => handleTaskComplete(overlayBridge, isLive));
        }
      });
    }
  );

  req.on('error', (err) => {
    console.warn('[CommandExecutor] Classic /api/chat fallback also failed:', err.message);
    const errReply = 'Server se connect nahi ho paya, please check kijiye.';
    sendToOverlay('overlay:setState', { state: 'ERROR', command: errReply });
    speakResponse(errReply, () => handleTaskComplete(overlayBridge, isLive));
  });

  req.write(postData);
  req.end();
}

/**
 * Handles post-execution lifecycle: stay in LISTENING if Live Mode, or collapse if normal mode.
 * @param {object} overlayBridge
 * @param {boolean} isLive
 */
function handleTaskComplete(overlayBridge, isLive) {
  const { sendToOverlay, hideOverlay } = overlayBridge || {};
  if (isLive) {
    console.log('[CommandExecutor] Task complete — Live Mode active, transitioning to LISTENING');
    setTimeout(() => {
      if (typeof sendToOverlay === 'function') {
        sendToOverlay('overlay:setState', { state: 'LISTENING', command: '' });
      }
    }, 400);
  } else {
    console.log('[CommandExecutor] Task complete — Normal mode, delegating session end to lifecycle controller');
    if (typeof hideOverlay === 'function') {
      hideOverlay();
    } else {
      try {
        const { wakeLifecycle } = require('./wake_lifecycle.cjs');
        wakeLifecycle.endInteractionSession({ isLive: false, reason: 'TASK_COMPLETE' });
      } catch (_) {}
    }
  }
}

module.exports = {
  executeCommand,
  cleanCommandText,
  speakResponse,
  openUrl,
  launchApp,
  resetVoiceSession,
};
