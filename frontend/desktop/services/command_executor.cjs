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

/**
 * Speaks text using canonical female voice.
 * Tries Python backend TTS first, falls back to Windows PowerShell SpeechSynthesizer.
 * @param {string} text
 * @param {Function} onDone
 */
function speakResponse(text, onDone) {
  if (!text || typeof text !== 'string') {
    if (onDone) onDone();
    return;
  }

  // Windows SAPI fallback / female voice selection
  // Zira is the standard Windows female English voice
  const psCommand = `Add-Type -AssemblyName System.Speech; $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; $v = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Gender -eq 'Female' } | Select-Object -First 1; if ($v) { $synth.SelectVoice($v.VoiceInfo.Name) }; $synth.Speak('${text.replace(/'/g, "''")}');`;

  const child = spawn('powershell.exe', ['-NoProfile', '-Command', psCommand], { windowsHide: true });

  child.on('close', () => {
    if (onDone) onDone();
  });

  child.on('error', (err) => {
    console.warn('[CommandExecutor] Speech error:', err.message);
    if (onDone) onDone();
  });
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
async function executeCommand(rawCommand, overlayBridge, options = {}) {
  const cleaned = cleanCommandText(rawCommand);
  if (!cleaned || cleaned.length < 2) {
    console.log('[CommandExecutor] Empty or invalid command — ignoring');
    return;
  }

  const { sendToOverlay, hideOverlay } = overlayBridge;
  const isLive = !!options.isLiveMode;
  const lower = cleaned.toLowerCase();

  console.log(`[CommandExecutor] Executing: "${cleaned}" (LiveMode: ${isLive})`);

  // Update overlay to show transcript and processing state
  sendToOverlay('overlay:setTranscript', { text: cleaned });
  sendToOverlay('overlay:setState', { state: 'PROCESSING', command: cleaned });

  // 1. YouTube open or search
  if (lower.includes('youtube')) {
    if (lower.includes('search') || lower.includes('dhundo') || lower.includes('khojo')) {
      // e.g. "YouTube par Jethalal search karo"
      let query = cleaned
        .replace(/\b(?:youtube|par|pe|me|search|karo|kholdo|kholo|chalao|in|on|for)\b/gi, '')
        .trim();
      if (!query) query = 'trending';
      const url = `https://www.youtube.com/results?search_query=${encodeURIComponent(query)}`;
      sendToOverlay('overlay:setState', { state: 'EXECUTING', command: `Searching "${query}" on YouTube` });
      await openUrl(url);
      sendToOverlay('overlay:setState', { state: 'SPEAKING', command: `Searching ${query} on YouTube` });
      speakResponse(`Searching ${query} on YouTube`, () => {
        handleTaskComplete(overlayBridge, isLive);
      });
      return;
    } else {
      // e.g. "YouTube kholo" / "open YouTube"
      sendToOverlay('overlay:setState', { state: 'EXECUTING', command: 'Opening YouTube' });
      await openUrl('https://www.youtube.com');
      sendToOverlay('overlay:setState', { state: 'SPEAKING', command: 'Opening YouTube' });
      speakResponse('YouTube khol rahi hoon', () => {
        handleTaskComplete(overlayBridge, isLive);
      });
      return;
    }
  }

  // 2. Search query (e.g. "Jethalal search karo")
  if (lower.includes('search karo') || lower.includes('search') || lower.includes('google karo')) {
    let query = cleaned
      .replace(/\b(?:google|search|karo|kholdo|kholo|in|on|par|pe|me)\b/gi, '')
      .trim();
    if (!query) query = cleaned;
    const url = `https://www.google.com/search?q=${encodeURIComponent(query)}`;
    sendToOverlay('overlay:setState', { state: 'EXECUTING', command: `Searching "${query}"` });
    await openUrl(url);
    sendToOverlay('overlay:setState', { state: 'SPEAKING', command: `Searching ${query}` });
    speakResponse(`Searching for ${query}`, () => {
      handleTaskComplete(overlayBridge, isLive);
    });
    return;
  }

  // 3. Calculator
  if (lower.includes('calculator') || lower.includes('calc') || lower.includes('calcy') || lower.includes('कैलकुलेटर')) {
    sendToOverlay('overlay:setState', { state: 'EXECUTING', command: 'Opening Calculator' });
    await launchApp('calc:');
    sendToOverlay('overlay:setState', { state: 'SPEAKING', command: 'Opening Calculator' });
    speakResponse('Calculator open kar rahi hoon', () => {
      handleTaskComplete(overlayBridge, isLive);
    });
    return;
  }

  // 4. Chrome
  if (lower.includes('chrome')) {
    sendToOverlay('overlay:setState', { state: 'EXECUTING', command: 'Opening Google Chrome' });
    await launchApp('chrome');
    sendToOverlay('overlay:setState', { state: 'SPEAKING', command: 'Opening Google Chrome' });
    speakResponse('Google Chrome open kar rahi hoon', () => {
      handleTaskComplete(overlayBridge, isLive);
    });
    return;
  }

  // 5. VS Code
  if (lower.includes('vs code') || lower.includes('vscode') || lower.includes('code kholo')) {
    sendToOverlay('overlay:setState', { state: 'EXECUTING', command: 'Opening VS Code' });
    await launchApp('code');
    sendToOverlay('overlay:setState', { state: 'SPEAKING', command: 'Opening VS Code' });
    speakResponse('VS Code open kar rahi hoon', () => {
      handleTaskComplete(overlayBridge, isLive);
    });
    return;
  }

  // 6. Notepad
  if (lower.includes('notepad')) {
    sendToOverlay('overlay:setState', { state: 'EXECUTING', command: 'Opening Notepad' });
    await launchApp('notepad');
    sendToOverlay('overlay:setState', { state: 'SPEAKING', command: 'Opening Notepad' });
    speakResponse('Notepad open kar rahi hoon', () => {
      handleTaskComplete(overlayBridge, isLive);
    });
    return;
  }

  // 7. Generic query — Forward to Python Brain
  sendToOverlay('overlay:setState', { state: 'PROCESSING', command: cleaned });
  try {
    const postData = JSON.stringify({
      message: cleaned,
      session_id: `wake_cmd_${Date.now()}`,
    });

    const req = http.request(
      `${BACKEND_URL}/api/chat`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(postData),
        },
        timeout: 6000,
      },
      (res) => {
        let body = '';
        res.on('data', (c) => (body += c));
        res.on('end', () => {
          try {
            const data = JSON.parse(body);
            const reply = data.reply || data.response || 'Kaam ho gaya.';
            sendToOverlay('overlay:setState', { state: 'SPEAKING', command: reply });
            speakResponse(reply, () => {
              handleTaskComplete(overlayBridge, isLive);
            });
          } catch (_) {
            speakResponse('Done.', () => handleTaskComplete(overlayBridge, isLive));
          }
        });
      }
    );

    req.on('error', (err) => {
      console.warn('[CommandExecutor] Backend /api/chat error:', err.message);
      speakResponse('Ho gaya.', () => handleTaskComplete(overlayBridge, isLive));
    });

    req.write(postData);
    req.end();
  } catch (err) {
    console.warn('[CommandExecutor] Request error:', err.message);
    handleTaskComplete(overlayBridge, isLive);
  }
}

/**
 * Handles post-execution lifecycle: collapse if normal, or return to listening if Live Mode.
 * @param {object} overlayBridge
 * @param {boolean} isLive
 */
function handleTaskComplete(overlayBridge, isLive) {
  const { sendToOverlay, hideOverlay } = overlayBridge;
  if (isLive) {
    setTimeout(() => {
      sendToOverlay('overlay:setState', { state: 'LISTENING' });
    }, 600);
  } else {
    setTimeout(() => {
      sendToOverlay('overlay:setState', { state: 'COLLAPSING' });
      setTimeout(() => {
        hideOverlay();
        try {
          const { enableWake } = require('../window/wake_background.cjs');
          enableWake();
        } catch (_) {}
      }, 700);
    }, 1800);
  }
}

module.exports = {
  executeCommand,
  cleanCommandText,
  speakResponse,
  openUrl,
  launchApp,
};
