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

const backendOrigin = require('./local_endpoint.cjs').origin;

/**
 * Normalizes user command text (Hinglish/English action keywords).
 * @param {string} text
 * @returns {string}
 */
function cleanCommandText(text) {
  if (!text || typeof text !== 'string') return '';
  let t = text.trim();
  // Strip wake word prefixes
  t = t.replace(/^(?:hey|hay|hi|hello|ok|okay|wake\s+up|wack\s+up|wakeup|woke\s+up|yo|हे|अरे|वेक\s*अप)?\s*(?:novah|nova|noah|noba|nowa|lova|nava|नोवा)(?=$|[,!.?\s])[,!.?\s]*/i, '');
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
function speakResponse(text, onDone, overlayBridge = null, options = {}) {
  novaVoiceManager.speak(text, onDone, { overlayBridge, ...options });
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
let _voiceGeneration = 0;
const _activeRequests = new Set();

/**
 * Resets the voice session context (called when overlay is closed).
 */
function resetVoiceSession() {
  _voiceGeneration++;
  const endedSession = _activeVoiceSessionId;
  _activeVoiceSessionId = null;
  if (endedSession) {
    const closeReq = http.request(`${backendOrigin()}/api/voice/interaction/${encodeURIComponent(endedSession)}/close`,
      { method: 'POST', headers: {...(globalThis.process?.env?.NOVA_SESSION_TOKEN ? {'X-Nova-Session':globalThis.process.env.NOVA_SESSION_TOKEN} : {}),}, timeout: 3000 }, res => res.resume());
    closeReq.on('error', err => console.warn('[CommandExecutor] Backend pause notification failed:', err.message));
    closeReq.on('timeout', () => closeReq.destroy());
    closeReq.end();
  }
  for (const req of _activeRequests) req.destroy();
  _activeRequests.clear();
  novaVoiceManager.stopCurrentSpeech();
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
  const { wakeLifecycle } = require('./wake_lifecycle.cjs');
  if (!options.sessionId || !wakeLifecycle.isSessionActive(options.sessionId)) return;
  const generation = _voiceGeneration;
  const isCurrent = () => generation === _voiceGeneration && wakeLifecycle.isSessionActive(options.sessionId);
  const rawBridge = overlayBridge;
  overlayBridge = {
    ...rawBridge,
    sendToOverlay: (...args) => { if (isCurrent()) rawBridge.sendToOverlay?.(...args); },
    hideOverlay: (...args) => { if (isCurrent()) rawBridge.hideOverlay?.(...args); },
    isCurrent,
    sessionId: options.sessionId,
  };
  const { sendToOverlay, hideOverlay } = overlayBridge;
  const isLive = !!options.isLiveMode;
  const cleaned = cleanCommandText(rawCommand);
  if (!cleaned || cleaned.length < 2) {
    const isWakePhrase = /^(?:(?:hey|hay|hi|hello|ok|okay|wake\s*up|wack\s*up|wakeup|woke\s*up|yo|हे|अरे|वेक\s*अप)\s*)?(?:nova|noah|noba|nowa|novah|lova|nava|नोवा)?$/i.test(rawCommand.trim()) ||
                         /^(?:wake\s*up|wack\s*up|wakeup|uth\s*jao|jaag\s*jao|jaago)$/i.test(rawCommand.trim());
    if (isWakePhrase) {
      console.log(`[CommandExecutor] Wake command detected: "${rawCommand}" — providing active verbal acknowledgement`);
      const wakeGreeting = "Ji Boss! Main jaag gayi hoon aur sun rahi hoon. Boliye, kya help karoon?";
      sendToOverlay('overlay:setTranscript', { text: "Listening: " + rawCommand });
      sendToOverlay('overlay:setState', { state: 'THINKING', command: rawCommand });
      speakResponse(wakeGreeting, () => {
        if (wakeLifecycle && typeof wakeLifecycle.onSpeakingDone === 'function') {
          wakeLifecycle.onSpeakingDone({ isLive: false });
        }
      }, overlayBridge, { isLiveMode: isLive });
      return;
    }
    console.log('[CommandExecutor] Empty or wake-only command — ignoring');
    return;
  }

  // Clear idle session watchdog since command execution is actively starting
  try {
    const { wakeLifecycle } = require('./wake_lifecycle.cjs');
    if (wakeLifecycle && typeof wakeLifecycle.clearSessionWatchdog === 'function') {
      wakeLifecycle.clearSessionWatchdog();
    }
  } catch (_) {}

  // Session context management: preserve identical session ID across Live Mode turns
  if (isLive) {
    if (!_activeVoiceSessionId) {
      _activeVoiceSessionId = options.sessionId || `live_session_${Date.now()}`;
    }
  } else {
    _activeVoiceSessionId = options.sessionId || `wake_session_${Date.now()}`;
  }
  const currentSessionId = _activeVoiceSessionId;
  const chatId = globalThis.novaConversationId || currentSessionId;

  console.log(`[CommandExecutor] Dispatching to Master Planner: "${cleaned}" (Session: ${currentSessionId}, LiveMode: ${isLive})`);

  // Update overlay to show transcript and authoritative processing state
  overlayBridge.commandToken = wakeLifecycle.beginCommand();
  const simpleControl = /^(?:(?:please|zara)\s+)?(?:(?:turn |switch )?(?:on |off )?(?:blue\s*tooth|wi-?fi|ब्लूटूथ|वाईफाई)(?:\s+\S+){0,5}|(?:open|launch|start|खोलो)\s+\S+(?:\s+\S+)?|(?:\S+\s+){1,2}(?:kholo|open karo|खोलो)|(?:volume|awaaz)(?:\s+(?:up|down|badhao|kam(?:\s+karo)?|full|100(?:\s+percent)?))|battery(?:\s+(?:status|kitni hai|percent(?:age)?))?|full\s*screen|fullscreen|scroll(?: down| up| upar| neeche| niche)?|pause|resume|mute|unmute|(?:pehla|doosra|dusra|teesra|chautha|panchwa|first|second|third|fourth|fifth)\s+(?:wala|wali|video|result)(?:\s+(?:play|open|kholo|chalao))?)[.!?]*$/i.test(cleaned);
  const thinkingState = simpleControl ? (isLive ? 'LIVE_EXECUTING' : 'EXECUTING')
    : (isLive ? 'LIVE_THINKING' : 'THINKING');
  let terminalHandled = false;
  function reportInterrupted() {
    if (terminalHandled || !isCurrent()) return;
    terminalHandled = true;
    const text = 'Task ka final result nahi mila. Nova ka connection aur task status check karna hoga.';
    sendToOverlay('overlay:setTranscript', { text });
    speakResponse(text, playback => handleTaskComplete(overlayBridge, isLive, playback), overlayBridge,
      { isLiveMode: isLive, sessionId: options.sessionId, isCurrent });
  }
  sendToOverlay('overlay:setTranscript', { text: cleaned, newTurn: true });
  sendToOverlay('overlay:setState', { state: thinkingState, command: cleaned });

  // Route through Nova Master Intelligence via backend /api/chat/stream (SSE)
  // This streaming endpoint feeds through the FULL pipeline:
  //   NovaRouter → NovaMasterPlanner → Agent Selection → Execution → Verification
  // The overlay receives real-time status updates as the planner progresses.
  try {
    const postData = JSON.stringify({
      message: cleaned,
      session_id: chatId,
      interaction_id: currentSessionId,
    });

    const req = http.request(
      `${backendOrigin()}/api/chat/stream`,
      {
        method: 'POST',
        headers: {...(globalThis.process?.env?.NOVA_SESSION_TOKEN ? {'X-Nova-Session':globalThis.process.env.NOVA_SESSION_TOKEN} : {}),
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(postData),
        },
        timeout: 180000,
      },
      (res) => {
        if (!isCurrent()) { res.destroy(); return; }
        // Only an explicit unsupported endpoint is safe to replay. A broken
        // stream may already have changed the computer.
        if (res.statusCode === 404 || res.statusCode === 405) {
          res.resume();
          _fallbackToClassicChat(cleaned, currentSessionId, overlayBridge, isLive, chatId);
          return;
        }
        if (res.statusCode >= 400) {
          let errBody = '';
          res.setEncoding?.('utf8');
          res.on('data', (c) => { errBody += c; });
          res.on('end', () => {
            if (!isCurrent() || terminalHandled) return;
            terminalHandled = true;
            let detail = `Backend error (${res.statusCode})`;
            try {
              const parsed = JSON.parse(errBody);
              detail = parsed.detail || parsed.message || parsed.error || detail;
            } catch (_) {
              if (errBody && errBody.trim().length < 240) detail = errBody.trim();
            }
            sendToOverlay('overlay:setTranscript', { text: detail, finalAnswer: true });
            sendToOverlay('overlay:setState', { state: 'ERROR', command: detail });
            speakResponse(detail, (playback) => handleTaskComplete(overlayBridge, isLive, { ...(playback || {}), taskSuccess: false }), overlayBridge,
              { isLiveMode: isLive, sessionId: options.sessionId, isCurrent });
          });
          return;
        }
        let lastReply = '';
        let resultItems = [];
        let receivedResult = false;
        let resultSuccess = true;
        let skipTts = false;
        let progressTimer;
        let progressStarted = false;
        let streamEnded = false;
        function finishProgress() {
          streamEnded = true;
          if (progressTimer) clearTimeout(progressTimer);
          if (progressStarted && isCurrent()) novaVoiceManager.stopCurrentSpeech();
          progressStarted = false;
        }
        res.once('close', finishProgress);

        let buffer = '';
        res.setEncoding?.('utf8'); // Hindi characters can span SSE network chunks.

        res.on('data', (chunk) => {
          if (!isCurrent()) return;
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

              if (etype === 'task_progress' && event.text && !progressTimer) {
                sendToOverlay('overlay:setTranscript', {text:event.text});
                // Let quick commands finish silently. A long-running worker continues
                // independently while the visible overlay speaks one progress update.
                progressTimer = setTimeout(() => {
                  if (streamEnded || !isCurrent()) return;
                  progressStarted = true;
                  speakResponse(event.text, () => {
                    progressStarted = false;
                    if (!streamEnded && isCurrent())
                      sendToOverlay('overlay:setState', { state: isLive ? 'LIVE_EXECUTING' : 'EXECUTING' });
                  }, overlayBridge, { isLiveMode:isLive, sessionId:options.sessionId, isCurrent, progressOnly:true });
                }, 900);
              } else if (etype === 'sentence') {
                // Progressive text from Master Planner — show on overlay
                const text = event.text || '';
                if (text) {
                  lastReply = text;
                  sendToOverlay('overlay:setTranscript', { text });
                  sendToOverlay('overlay:setState', { state: thinkingState, command: text });
                }
              } else if (etype === 'status') {
                // Status update from planner (e.g., PLANNING, DISPATCHING, VERIFYING)
                const statusText = event.message || event.status || '';
                if (statusText) {
                  const upper = statusText.toUpperCase();
                  if (upper.includes('VERIF') || upper.includes('CHECK')) {
                    sendToOverlay('overlay:setState', { state: isLive ? 'LIVE_VERIFYING' : 'VERIFYING' });
                  } else if (upper.includes('PLAN') || upper.includes('GRAPH') || upper.includes('DAG')) {
                    sendToOverlay('overlay:setState', { state: 'PLANNING' });
                  } else if (upper.includes('EXEC') || upper.includes('WORK') || upper.includes('RUN') || upper.includes('AGENT')) {
                    sendToOverlay('overlay:setState', { state: isLive ? 'LIVE_EXECUTING' : 'EXECUTING' });
                  } else {
                    sendToOverlay('overlay:setState', { state: thinkingState });
                  }
                  sendToOverlay('overlay:setTranscript', { text: statusText });
                }
              } else if (etype === 'actions') {
                // Actions executed by agents
                const actions = event.actions || [];
                console.log(`[CommandExecutor] Agent actions received: ${JSON.stringify(actions).substring(0, 200)}`);
                sendToOverlay('overlay:setState', { state: isLive ? 'LIVE_EXECUTING' : 'EXECUTING' });
              } else if (etype === 'progress' && event.text) {
                sendToOverlay('overlay:setTranscript', { text: event.text });
              } else if (etype === 'needs_user') {
                const promptText = event.message || event.question || event.prompt || '';
                if (promptText) {
                  lastReply = promptText;
                  sendToOverlay('overlay:setTranscript', { text: promptText });
                  sendToOverlay('overlay:setState', { state: isLive ? 'LIVE_LISTENING' : 'LISTENING' });
                }
              } else if (etype === 'certificate' && event.certificate) {
                overlayBridge.certificate = event.certificate;
              } else if (etype === 'event' && (event.event === 'TASK_FAILED' || event.type_name === 'TASK_FAILED')) {
                resultSuccess = false;
              } else if (etype === 'result_card') {
                resultItems = Array.isArray(event.items) ? event.items.slice(0, 5) : [];
              } else if (etype === 'done') {
                receivedResult = true;
                skipTts = event.skip_tts === true;
                resultSuccess = event.success !== false;
                // Final completion event
                const fullText = event.full_text || lastReply || '';
                if (fullText) lastReply = fullText;
              } else if (etype === 'error') {
                receivedResult = true;
                resultSuccess = false;
                // Error from backend
                const errMsg = event.message || event.error || 'Processing error';
                console.warn(`[CommandExecutor] Stream error: ${errMsg}`);
                lastReply = errMsg;
              }
            } catch (parseErr) {
              // Ignore incomplete JSON fragments — expected in SSE stream
            }
          }
        });

        res.on('end', () => {
          finishProgress();
          if (!isCurrent()) {
            console.warn(`[CommandExecutor] Session ${currentSessionId} expired before stream completion. Discarding stale response.`);
            return;
          }
          const reply = (lastReply || '').trim();
          if (!receivedResult || !reply || terminalHandled) {
            reportInterrupted();
            return;
          }
          terminalHandled = true;
          console.log(`[CommandExecutor] Master Intelligence response complete (len: ${reply.length})`);

          globalThis.novaTurn?.({sessionId:chatId, user:cleaned, assistant:reply, items:resultItems});
          sendToOverlay('overlay:setTranscript', { text: reply, items: resultItems, finalAnswer:true });
          overlayBridge.researchResult = resultItems.some(item => item.url);
          const replyState = resultSuccess ? (isLive ? 'LIVE_SPEAKING' : 'RESPONDING') : 'ERROR';
          if (skipTts && !overlayBridge.researchResult) {
            sendToOverlay('overlay:setState', { state: resultSuccess ? (overlayBridge.researchResult ? 'READING' : replyState) : 'ERROR', command: reply });
            handleTaskComplete(overlayBridge, isLive, { success: resultSuccess, taskSuccess: resultSuccess });
            return;
          }
          sendToOverlay('overlay:setState', { state: replyState, command: reply });
          speakResponse(reply, (playback) => {
            handleTaskComplete(overlayBridge, isLive, { ...(playback || {}), taskSuccess: resultSuccess });
          }, overlayBridge, { isLiveMode: isLive, sessionId: options.sessionId, isCurrent });
        });

        // Handle stream errors gracefully — fall back to non-streaming endpoint
        res.on('error', (streamErr) => {
          finishProgress();
          console.warn('[CommandExecutor] Stream interrupted; action will not be replayed:', streamErr.message);
          reportInterrupted();
        });
      }
    );

    req.on('timeout', () => {
      console.warn('[CommandExecutor] Backend /api/chat/stream request timed out after 180s');
      req.destroy();
      reportInterrupted();
    });

    req.on('error', (err) => {
      console.warn('[CommandExecutor] Backend /api/chat/stream connection error:', err.message);
      // Fall back to non-streaming endpoint
      reportInterrupted();
    });

    _activeRequests.add(req);
    req.on('close', () => _activeRequests.delete(req));

    req.write(postData);
    req.end();
  } catch (err) {
    console.warn('[CommandExecutor] Execution dispatch error:', err.message);
    reportInterrupted();
  }
}

/**
 * Fallback to the classic non-streaming /api/chat endpoint.
 * Used when the streaming endpoint is unavailable or errors.
 */
function _fallbackToClassicChat(cleaned, sessionId, overlayBridge, isLive, chatId=sessionId) {
  if (!overlayBridge.isCurrent?.()) return;
  const { sendToOverlay } = overlayBridge;

  const postData = JSON.stringify({
    message: cleaned,
    session_id: chatId,
  });

  const req = http.request(
    `${backendOrigin()}/api/chat`,
    {
      method: 'POST',
      headers: {...(globalThis.process?.env?.NOVA_SESSION_TOKEN ? {'X-Nova-Session':globalThis.process.env.NOVA_SESSION_TOKEN} : {}),
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(postData),
      },
      timeout: 60000, // 60s timeout for complex Master Planner tasks
    },
    (res) => {
      let body = '';
      res.on('data', (c) => (body += c));
      res.on('end', () => {
        if (!overlayBridge.isCurrent()) {
          console.warn(`[CommandExecutor] Session ${sessionId} expired during fallback. Discarding.`);
          return;
        }
        try {
          const data = JSON.parse(body);
          const reply = (data.reply || data.response || '').trim();
          const provider = data.provider || 'nova_router';
          const fallbackItems = Array.isArray(data.items) ? data.items.slice(0, 5) : (Array.isArray(data.sources) ? data.sources.slice(0, 5).map(s => ({ title: s.title || s.domain, url: s.url })) : []);
          const taskSuccess = data.success !== false;
          if (!reply) {
            console.log('[CommandExecutor] Classic chat returned empty reply. Returning silently.');
            handleTaskComplete(overlayBridge, isLive);
            return;
          }
          console.log(`[CommandExecutor] Classic chat response (provider: ${provider}, len: ${reply.length})`);

          globalThis.novaTurn?.({sessionId:chatId, user:cleaned, assistant:reply, items:fallbackItems});
          sendToOverlay('overlay:setTranscript', { text: reply, items: fallbackItems, finalAnswer:true });
          overlayBridge.researchResult = fallbackItems.some(item => item.url);
          sendToOverlay('overlay:setState', { state: taskSuccess ? (isLive ? 'LIVE_SPEAKING' : 'RESPONDING') : 'ERROR', command: reply });

          speakResponse(reply, (playback) => {
            handleTaskComplete(overlayBridge, isLive, { ...(playback || {}), taskSuccess });
          }, overlayBridge, { isLiveMode: isLive, sessionId, isCurrent: overlayBridge.isCurrent });
        } catch (parseErr) {
          console.warn('[CommandExecutor] Classic response parse error:', parseErr.message);
          handleTaskComplete(overlayBridge, isLive);
        }
      });
    }
  );

  req.on('timeout', () => {
    console.warn('[CommandExecutor] Classic /api/chat request timed out after 60s');
    req.destroy();
    handleTaskComplete(overlayBridge, isLive);
  });

  req.on('error', (err) => {
    if (!overlayBridge.isCurrent()) return;
    console.warn('[CommandExecutor] Classic /api/chat fallback also failed:', err.message);
    const errReply = 'Server se connect nahi ho paya, please check kijiye.';
    sendToOverlay('overlay:setState', { state: 'ERROR', command: errReply });
    speakResponse(errReply, () => handleTaskComplete(overlayBridge, isLive), overlayBridge, { isLiveMode: isLive, sessionId, isCurrent: overlayBridge.isCurrent });
  });

  _activeRequests.add(req);
  req.on('close', () => _activeRequests.delete(req));

  req.write(postData);
  req.end();
}

/**
 * Handles post-execution lifecycle: stay in LISTENING if Live Mode, or collapse if normal mode.
 * @param {object} overlayBridge
 * @param {boolean} isLive
 */
function handleTaskComplete(overlayBridge, isLive, playback) {
  if (!overlayBridge?.isCurrent?.()) return;
  const { sendToOverlay, hideOverlay } = overlayBridge || {};
  const { wakeLifecycle } = require('./wake_lifecycle.cjs');
  if (!wakeLifecycle.finishCommand(overlayBridge.commandToken)) return;
  if (overlayBridge.researchResult && !wakeLifecycle.isLiveMode && playback?.success !== false) {
    sendToOverlay?.('overlay:setState', {state:'READING'});
    wakeLifecycle.resetSessionWatchdog(60000);
    return;
  }
  if (playback?.cancelled && !wakeLifecycle.isLiveMode) {
    sendToOverlay?.('overlay:setState', { state: 'LISTENING', command: '' });
    wakeLifecycle.resetSessionWatchdog(10000);
    return;
  }
  if ((playback?.success === false || playback?.taskSuccess === false) && !wakeLifecycle.isLiveMode) {
    sendToOverlay?.('overlay:setState', { state: 'ERROR' });
    // Keep the delivered transcript readable when synthesis or playback fails.
    wakeLifecycle.resetSessionWatchdog(30000);
    return;
  }
  isLive = wakeLifecycle.isLiveMode;
  if (isLive) {
    console.log('[CommandExecutor] Task complete — Live Mode active, transitioning to LIVE_LISTENING');
    sendToOverlay?.('overlay:setState', { state: 'LIVE_LISTENING', command: '' });
  } else {
    console.log('[CommandExecutor] Task complete — Normal mode, transitioning to RETURNING_TO_STANDBY');
    if (typeof sendToOverlay === 'function') {
      sendToOverlay('overlay:setState', { state: 'RETURNING_TO_STANDBY', command: '' });
    }
    setTimeout(() => {
      if (!overlayBridge.isCurrent() || wakeLifecycle.commandInFlight || wakeLifecycle.isLiveMode) return;
      if (typeof hideOverlay === 'function') {
        hideOverlay();
      } else {
        try {
          const { wakeLifecycle } = require('./wake_lifecycle.cjs');
          wakeLifecycle.endInteractionSession({ isLive: false, reason: 'SPEAKING_COMPLETE' });
        } catch (_) {}
      }
    }, 550);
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
