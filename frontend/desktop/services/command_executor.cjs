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

  // Route directly to Nova Master Planner / Router via backend /api/chat
  try {
    const postData = JSON.stringify({
      message: cleaned,
      session_id: currentSessionId,
    });

    const req = http.request(
      `${BACKEND_URL}/api/chat`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(postData),
        },
        timeout: 25000, // Generous timeout for multi-agent / developer / web planner execution
      },
      (res) => {
        let body = '';
        res.on('data', (c) => (body += c));
        res.on('end', () => {
          try {
            const data = JSON.parse(body);
            const reply = data.reply || data.response || 'Kaam ho gaya Boss.';
            const provider = data.provider || 'nova_router';
            console.log(`[CommandExecutor] Master Planner response received (provider: ${provider}, len: ${reply.length})`);

            sendToOverlay('overlay:setTranscript', { text: reply });
            sendToOverlay('overlay:setState', { state: 'SPEAKING', command: reply });

            speakResponse(reply, () => {
              handleTaskComplete(overlayBridge, isLive);
            });
          } catch (parseErr) {
            console.warn('[CommandExecutor] Response parse error:', parseErr.message);
            const fallbackReply = 'Kaam ho gaya Boss!';
            sendToOverlay('overlay:setState', { state: 'SPEAKING', command: fallbackReply });
            speakResponse(fallbackReply, () => handleTaskComplete(overlayBridge, isLive));
          }
        });
      }
    );

    req.on('error', (err) => {
      console.warn('[CommandExecutor] Backend /api/chat connection error:', err.message);
      const errReply = 'Server se connect nahi ho paya, please check kijiye.';
      sendToOverlay('overlay:setState', { state: 'ERROR', command: errReply });
      speakResponse(errReply, () => handleTaskComplete(overlayBridge, isLive));
    });

    req.write(postData);
    req.end();
  } catch (err) {
    console.warn('[CommandExecutor] Execution dispatch error:', err.message);
    handleTaskComplete(overlayBridge, isLive);
  }
}

/**
 * Handles post-execution lifecycle: stay in LISTENING if Live Mode, or collapse if normal mode.
 * @param {object} overlayBridge
 * @param {boolean} isLive
 */
function handleTaskComplete(overlayBridge, isLive) {
  const { sendToOverlay, hideOverlay } = overlayBridge;
  if (isLive) {
    console.log('[CommandExecutor] Task complete — Live Mode active, transitioning to LISTENING');
    setTimeout(() => {
      sendToOverlay('overlay:setState', { state: 'LISTENING', command: '' });
    }, 400);
  } else {
    console.log('[CommandExecutor] Task complete — Normal mode, collapsing overlay and returning to standby');
    setTimeout(() => {
      sendToOverlay('overlay:setState', { state: 'COLLAPSING' });
      setTimeout(() => {
        if (typeof hideOverlay === 'function') {
          hideOverlay();
        }
        try {
          const { enableWake } = require('../window/wake_background.cjs');
          enableWake();
        } catch (_) {}
      }, 400);
    }, 600);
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
