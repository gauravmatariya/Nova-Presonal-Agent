/**
 * nova_voice_manager.cjs — Canonical Desktop Voice Controller (Electron / Node)
 * ═════════════════════════════════════════════════════════════════════════════
 * THE ONE AUTHORITATIVE VOICE CONTROLLER for Nova Desktop & Background Runtime.
 *
 * Architecture:
 *   Nova Master / User Command
 *       ↓
 *   Response Text
 *       ↓
 *   NovaVoiceManager (THIS FILE)
 *       ↓
 *   Selected TTS Provider (Puter.js | Backend Edge-TTS/ElevenLabs | SAPI Female)
 *       ↓
 *   Audio Element / Playback Stream
 *       ↓
 *   Playback Manager + Amplitude Metering
 *       ↓
 *   AEC / Output Suppression Guard
 *       ↓
 *   Speaker
 *
 * Requirements:
 *   1. Nova voice identity is STRICTLY FEMALE. Always. Non-negotiable.
 *   2. Zero male fallback — NEVER fall back to system default (Microsoft David).
 *   3. If configured female voice is unavailable: FAIL SAFELY.
 *      Log: "NOVA FEMALE VOICE UNAVAILABLE". Never speak male.
 *   4. Puter.js is integrated as an approved TTS provider adapter.
 *   5. Seamless natural delivery across English, Hindi, and Hinglish.
 *   6. Acoustic Echo Cancellation (AEC) guard prevents self-wake.
 *   7. Audio-reactive amplitude forwarded to HUD/Overlay.
 *   8. Full barge-in interrupt support.
 */

'use strict';

const fs = require('fs');
const path = require('path');
const http = require('http');
const { spawn } = require('child_process');

// ── Optional Dev Env Load (never expose backend/.env in managed/packaged runs) ──
function loadEnvConfig() {
  if (process.env.NOVA_LOAD_DEV_ENV !== '1' || process.env.NOVA_SESSION_TOKEN || process.env.NOVA_MANAGED_AI === '1') {
    return;
  }
  const envPath = path.resolve(__dirname, '../../../backend/.env');
  if (fs.existsSync(envPath)) {
    try {
      const content = fs.readFileSync(envPath, 'utf8');
      const lines = content.split('\n');
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith('#')) continue;
        const eqIdx = trimmed.indexOf('=');
        if (eqIdx > 0) {
          const key = trimmed.slice(0, eqIdx).trim();
          let val = trimmed.slice(eqIdx + 1).trim();
          if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
            val = val.slice(1, -1);
          }
          if (process.env[key] === undefined) {
            process.env[key] = val;
          }
        }
      }
    } catch (_) {}
  }
}
loadEnvConfig();

const backendOrigin = require('./local_endpoint.cjs').origin;

// ── Canonical Voice Configuration ──────────────────────────────────
const VOICE_CONFIG = {
  assistant: 'Nova',
  gender: 'FEMALE',
  provider: process.env.NOVA_TTS_PROVIDER || 'edge-tts',
  model: process.env.NOVA_TTS_MODEL || 'tts-1-hd',
  voice: process.env.NOVA_TTS_VOICE || 'hi-IN-SwaraNeural',
  language: process.env.NOVA_TTS_LANGUAGE || 'hi-IN',
  instructions: process.env.NOVA_TTS_INSTRUCTIONS ||
    'A young Indian woman with an incredibly sweet, soft, and cute voice. She speaks in a very calm, gentle, and affectionate tone, sounding warm, caring, natural and emotionally intelligent.',
  puterToken: process.env.PUTER_AUTH_TOKEN || '',
  forbiddenVoices: [
    'david', 'male', 'mark', 'george', 'hemant', 'ravi',
    'sean', 'stefan', 'richard', 'james', 'echo', 'fable', 'onyx', 'p236',
    'brian', 'russell', 'matthew', 'joey', 'justin', 'kevin', 'madhur'
  ],
  approvedFemaleVoices: [
    '1odiwch5rqjteau7fgu0',
    'y42fdfiojisfhvvncqqy',
    '21m00tcm4tlvdq8ikwam',
    'exavitqu4vr4xnsdxmal',
    'nova',
    'shimmer',
    'alloy',
    'swara',
    'ananya',
    'neerja',
    'jenny',
    'aria',
    'samantha',
    'zira',
    'heera',
    'kalpana',
    'hazel',
    'karen',
    'victoria',
    'aditi',
    'raveena',
    'veena',
    'female'
  ]
};

/**
 * Checks if a voice name is strictly verified female and not in forbidden list.
 * @param {string} name
 * @returns {boolean}
 */
function isFemaleVoiceName(name) {
  if (!name || typeof name !== 'string') return false;
  const low = name.toLowerCase().trim();

  // Reject any voice containing forbidden male identifiers
  for (const forbidden of VOICE_CONFIG.forbiddenVoices) {
    if (low.includes(forbidden)) return false;
  }

  // Accept if matches approved identifiers or female markers
  for (const approved of VOICE_CONFIG.approvedFemaleVoices) {
    if (low.includes(approved)) return true;
  }

  return false;
}

// ── Global Playback & Interruption State ────────────────────────────
let _isSpeaking = false;
let _visibilityTimer = null;
let _speechGeneration = 0;
let _cancelSpeechCallback = null;
const _synthesisRequests = new Set();
let _activePlayChild = null;
const _pendingPuterRequests = new Map(); // id -> { resolve, timeoutId }
const _pendingMp3Requests = new Map();   // id -> { resolve, timeoutId }

// ── TTS Provider Adapters ──────────────────────────────────────────

/**
 * Puter.js TTS Adapter
 * Bridges speech request to the hidden background window hosting Puter.js and HTMLAudioElement.
 */
const PuterTTSAdapter = {
  name: 'puter',

  async speak(text, options = {}) {
    if (options.isCurrent && !options.isCurrent()) return false;
    const { getWakeBackgroundWindow, sendPuterSpeak } = require('../window/wake_background.cjs');
    const win = getWakeBackgroundWindow();
    if (!win) {
      console.warn('[PUTER_TTS_ADAPTER] Wake background window unavailable for Puter audio hosting');
      return false;
    }

    const voice = options.voice || VOICE_CONFIG.voice || 'nova';
    if (!isFemaleVoiceName(voice)) {
      console.error(`[PUTER_TTS_ADAPTER] NOVA FEMALE VOICE UNAVAILABLE: voice '${voice}' rejected by strict female policy`);
      return false;
    }

    const requestId = `puter_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;
    console.log(`[PUTER_TTS_ADAPTER] Requesting speech (id=${requestId}, voice=${voice}, model=${options.model || VOICE_CONFIG.model})`);

    return new Promise((resolve) => {
      // 25s timeout cap for network fetch + audio duration
      const timeoutId = setTimeout(() => {
        if (_pendingPuterRequests.has(requestId)) {
          console.warn(`[PUTER_TTS_ADAPTER] Request ${requestId} timed out`);
          _pendingPuterRequests.delete(requestId);
          resolve(false);
        }
      }, 25000);

      _pendingPuterRequests.set(requestId, { resolve, timeoutId });

      try {
        sendPuterSpeak({
          id: requestId,
          text,
          voice,
          model: options.model || VOICE_CONFIG.model,
          language: options.language || VOICE_CONFIG.language,
          instructions: options.instructions || VOICE_CONFIG.instructions,
          token: VOICE_CONFIG.puterToken
        });
      } catch (err) {
        clearTimeout(timeoutId);
        _pendingPuterRequests.delete(requestId);
        console.warn('[PUTER_TTS_ADAPTER] sendPuterSpeak error:', err.message);
        resolve(false);
      }
    });
  }
};

/**
 * Backend TTS Adapter (/api/tts)
 * Edge-TTS SwaraNeural / ElevenLabs Canonical Female Voice.
 * Plays returned MP3 buffer via hidden PowerShell MediaPlayer.
 */
const BackendTTSAdapter = {
  name: 'backend',

  async speak(text, options = {}) {
    return new Promise((resolve) => {
      if (options.isCurrent && !options.isCurrent()) { resolve(false); return; }
      const voice = options.voice || 'hi-IN-SwaraNeural';
      if (!isFemaleVoiceName(voice)) {
        console.error(`[BACKEND_TTS_ADAPTER] NOVA FEMALE VOICE UNAVAILABLE: voice '${voice}' rejected`);
        resolve(false);
        return;
      }

      const postData = JSON.stringify({
        text: text.slice(0, 800),
        voice: voice,
        model: options.model || VOICE_CONFIG.model || 'tts-1-hd',
      });

      console.log(`[BACKEND_TTS_ADAPTER] Requesting /api/tts (len=${text.length}, voice=${voice})`);

      const req = http.request(
        `${backendOrigin()}/api/tts`,
        {
          method: 'POST',
          headers: {...(globalThis.process?.env?.NOVA_SESSION_TOKEN ? {'X-Nova-Session':globalThis.process.env.NOVA_SESSION_TOKEN} : {}),
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(postData),
          },
          timeout: 90000,
        },
        (res) => {
          if (res.statusCode !== 200) {
            console.warn(`[BACKEND_TTS_ADAPTER] /api/tts HTTP ${res.statusCode}`);
            resolve(false);
            res.resume();
            return;
          }

          const chunks = [];
          res.on('data', (chunk) => chunks.push(chunk));
          res.on('end', () => {
            if (options.isCurrent && !options.isCurrent()) { resolve(false); return; }
            const buffer = Buffer.concat(chunks);
            if (buffer.length < 100) {
              console.warn('[BACKEND_TTS_ADAPTER] Received empty audio buffer');
              resolve(false);
              return;
            }

            // Check if wake background window is available for native Chromium audio playback
            let bgWin = null;
            try {
              const { getWakeBackgroundWindow } = require('../window/wake_background.cjs');
              bgWin = getWakeBackgroundWindow();
            } catch (_) {}

            if (bgWin) {
              const requestId = `mp3_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;
              console.log(`[BACKEND_TTS_ADAPTER] Dispatching native audio playback to background window (id=${requestId}, bytes=${buffer.length})`);

              // Local Kokoro emits mono 24 kHz PCM16. Allow long research
              // replies to finish before treating an acknowledgement as lost.
              const playbackTimeout = res.headers?.['content-type']?.startsWith('audio/wav')
                ? Math.max(45000, Math.ceil(buffer.length / 48) + 10000) : 90000;
              const timeoutId = setTimeout(() => {
                if (_pendingMp3Requests.has(requestId)) {
                  console.warn(`[BACKEND_TTS_ADAPTER] Playback acknowledgement timed out for ${requestId}`);
                  _pendingMp3Requests.delete(requestId);
                  require('../window/wake_background.cjs').sendTtsStop();
                  resolve(false);
                }
              }, playbackTimeout);

              _pendingMp3Requests.set(requestId, { resolve, timeoutId, onStart: options.onAudioStart });

              try {
                const { sendPlayMp3 } = require('../window/wake_background.cjs');
                sendPlayMp3({
                  id: requestId,
                  base64: buffer.toString('base64'),
                  mimeType: res.headers?.['content-type']?.split(';')[0] === 'audio/wav' ? 'audio/wav' : 'audio/mpeg',
                  sessionId: options.sessionId,
                });
              } catch (sendErr) {
                clearTimeout(timeoutId);
                _pendingMp3Requests.delete(requestId);
                console.warn('[BACKEND_TTS_ADAPTER] Failed to send MP3 to background window:', sendErr.message);
                _playMp3Buffer(buffer, () => resolve(true));
              }
            } else {
              // Fallback for CLI unit tests outside Electron runtime
              _playMp3Buffer(buffer, () => resolve(true));
            }
          });
        }
      );

      req.on('error', (err) => {
        console.warn('[BACKEND_TTS_ADAPTER] Request error:', err.message);
        resolve(false);
      });

      req.on('timeout', () => {
        req.destroy();
        console.warn('[BACKEND_TTS_ADAPTER] Request timeout');
        resolve(false);
      });

      _synthesisRequests.add(req);
      req.on('close', () => _synthesisRequests.delete(req));

      req.write(postData);
      req.end();
    });
  }
};

/**
 * Windows SAPI Female Fallback Adapter
 * Strictly filters installed Windows voices for verified female voices (Zira).
 * Exits with code 2 and speaks NOTHING if no female voice exists.
 */
const SapiFemaleFallbackAdapter = {
  name: 'sapi',

  async speak(text, options = {}) {
    return new Promise((resolve) => {
      const psCommand = getSapiFemaleFallbackScript(text);
      const child = spawn('powershell.exe', ['-NoProfile', '-Command', psCommand], { windowsHide: true });
      _activePlayChild = child;

      child.stdout.on('data', (d) => {
        console.log('[NOVA_VOICE_MANAGER SAPI]', d.toString().trim());
        if (d.toString().includes('[VOICE AUDIT]')) options.onAudioStart?.();
      });

      child.stderr.on('data', (e) => {
        console.warn('[NOVA_VOICE_MANAGER SAPI Warning]', e.toString().trim());
      });

      child.on('close', (code) => {
        _activePlayChild = null;
        if (code === 0) {
          console.log('[NOVA_VOICE_MANAGER] Female SAPI speech completed successfully ✅');
          resolve(true);
        } else {
          console.warn(`[NOVA_VOICE_MANAGER] Female SAPI speech exited with code ${code} (safe refusal, no male voice)`);
          resolve(false);
        }
      });

      child.on('error', (err) => {
        _activePlayChild = null;
        console.warn('[NOVA_VOICE_MANAGER] PowerShell SAPI error:', err.message);
        resolve(false);
      });
    });
  }
};

/**
 * Plays MP3 buffer using a hidden PowerShell Windows Media Player component.
 * Exposes audio playback with AEC guard.
 * @param {Buffer} buffer
 * @param {Function} onFinished
 */
function _playMp3Buffer(buffer, onFinished) {
  try {
    const os = require('os');
    const tempPath = path.join(os.tmpdir(), `nova_speech_${Date.now()}.mp3`);
    fs.writeFileSync(tempPath, buffer);

    const psPlayScript = `
      Add-Type -AssemblyName presentationCore;
      $player = New-Object System.Windows.Media.MediaPlayer;
      $player.Open([System.Uri]'${tempPath.replace(/'/g, "''")}');
      $player.Play();
      $timeout = 0;
      while (!$player.NaturalDuration.HasTimeSpan -and $timeout -lt 60) {
        Start-Sleep -Milliseconds 50;
        $timeout++;
      }
      if ($player.NaturalDuration.HasTimeSpan) {
        $dur = $player.NaturalDuration.TimeSpan.TotalSeconds;
        Start-Sleep -Milliseconds ([int]($dur * 1000 + 200));
      } else {
        Start-Sleep -Seconds 4;
      }
      $player.Close();
    `;

    const child = spawn('powershell.exe', ['-NoProfile', '-Command', psPlayScript], { windowsHide: true });
    _activePlayChild = child;

    const cleanup = () => {
      _activePlayChild = null;
      try { fs.unlinkSync(tempPath); } catch (_) {}
      onFinished();
    };

    child.on('close', cleanup);
    child.on('error', cleanup);
  } catch (err) {
    console.warn('[NOVA_VOICE_MANAGER] _playMp3Buffer error:', err.message);
    _activePlayChild = null;
    onFinished();
  }
}

/**
 * Generates PowerShell script for SAPI speech strictly selecting female voice.
 * Exits with code 2 and does NOT speak if no verified female voice is available.
 * @param {string} text
 * @returns {string}
 */
function getSapiFemaleFallbackScript(text) {
  const safeText = (text || '').replace(/'/g, "''").replace(/[\r\n]+/g, ' ');
  return `
    Add-Type -AssemblyName System.Speech;
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer;
    $femaleVoice = $synth.GetInstalledVoices() | Where-Object {
      $_.Enabled -and (
        $_.VoiceInfo.Gender -eq 'Female' -or
        $_.VoiceInfo.Name -like '*Zira*' -or
        $_.VoiceInfo.Name -like '*Swara*' -or
        $_.VoiceInfo.Name -like '*Heera*' -or
        $_.VoiceInfo.Name -like '*Neerja*' -or
        $_.VoiceInfo.Name -like '*Jenny*'
      ) -and
      $_.VoiceInfo.Name -notlike '*David*' -and
      $_.VoiceInfo.Name -notlike '*Mark*' -and
      $_.VoiceInfo.Name -notlike '*George*' -and
      $_.VoiceInfo.Name -notlike '*Hemant*' -and
      $_.VoiceInfo.Name -notlike '*Ravi*'
    } | Select-Object -First 1;

    if ($femaleVoice) {
      $synth.SelectVoice($femaleVoice.VoiceInfo.Name);
      $synth.Rate = 0;
      $synth.Volume = 100;
      Write-Host ('[VOICE AUDIT] SAPI selected verified female voice: ' + $femaleVoice.VoiceInfo.Name);
      $synth.Speak('${safeText}');
      exit 0;
    } else {
      Write-Error '[VOICE_MANAGER] NOVA FEMALE VOICE UNAVAILABLE — Refusing to speak with male default voice';
      exit 2;
    }
  `;
}

// ── Master Canonical Speak Function ─────────────────────────────────

/**
 * Speaks text using the canonical Nova female voice pipeline.
 *
 * Provider Fallback Chain:
 *   Configured Provider (Puter / Edge-TTS)
 *       ↓ (if unavailable or failed)
 *   Secondary Female Provider (Backend Edge-TTS SwaraNeural)
 *       ↓ (if unavailable or failed)
 *   Local Windows SAPI Verified Female (Zira)
 *       ↓ (if unavailable or failed)
 *   SAFE FAILURE: Log "NOVA FEMALE VOICE UNAVAILABLE" — ZERO male voice output.
 *
 * @param {string} text - Text to speak
 * @param {Function} [onDone] - Completion callback
 * @param {object} [options] - Options ({ provider, voice, model, overlayBridge })
 */
function hasVisibleNovaWindow() {
  try {
    const { BrowserWindow } = require('electron');
    return BrowserWindow.getAllWindows().some(win =>
      !win.isDestroyed() && win.isVisible() && !win.isMinimized() &&
      !win.webContents.getURL().includes('wake_background.html'));
  } catch (_) { return false; }
}

async function speak(text, onDone, options = {}) {
  if (!hasVisibleNovaWindow()) {
    onDone?.({ success: false, cancelled: true, reason: 'nova_hidden' });
    return;
  }
  if (options.isCurrent && !options.isCurrent()) return;
  const { wakeLifecycle } = require('./wake_lifecycle.cjs');
  if (options.sessionId && !wakeLifecycle.isSessionActive(options.sessionId)) return;
  if (!text || typeof text !== 'string' || !text.trim()) {
    if (onDone) onDone();
    return;
  }

  const cleanText = text.trim();
  console.log(`[NOVA_VOICE_MANAGER] Speak requested (len=${cleanText.length}) | Gender: FEMALE`);

  // Halt any current speech to prevent overlapping audio
  stopCurrentSpeech();
  const generation = _speechGeneration;
  const callerIsCurrent = options.isCurrent;
  const isCurrent = () => generation === _speechGeneration && (!callerIsCurrent || callerIsCurrent());
  options = { ...options, isCurrent };
  _cancelSpeechCallback = () => onDone?.({ success: false, cancelled: true });

  _isSpeaking = true;
  _visibilityTimer = setInterval(() => {
    if (!hasVisibleNovaWindow()) stopCurrentSpeech();
  }, 100);
  _visibilityTimer.unref?.();

  // Activate AEC guard: notify wake background window that Nova is speaking
  try {
    const { notifySpeakingStart } = require('../window/wake_background.cjs');
    if (typeof notifySpeakingStart === 'function') notifySpeakingStart();
  } catch (_) {}

  // Synthesis is preparation, not audible playback. Keep the echo guard active,
  // but only show Speaking after the renderer reports its audio playing event.
  let audioStarted = false;
  options.onAudioStart = () => {
    if (audioStarted || !isCurrent() || !hasVisibleNovaWindow()) return;
    audioStarted = true;
    options.overlayBridge?.sendToOverlay?.('overlay:setState', {
      state: options.isLiveMode ? 'LIVE_SPEAKING' : 'SPEAKING', command: cleanText
    });
    if (options.sessionId && !options.progressOnly) wakeLifecycle.onSpeakingStart?.();
  };
  options.overlayBridge?.sendToOverlay?.('overlay:setState', {
    state: options.isLiveMode ? 'LIVE_SPEAKING' : 'RESPONDING', command: cleanText
  });

  const handleFinish = (success = true) => {
    if (!isCurrent() || !_isSpeaking) return;
    _isSpeaking = false;
    clearInterval(_visibilityTimer);
    _visibilityTimer = null;
    _cancelSpeechCallback = null;

    // Release AEC guard
    try {
      const { notifySpeakingDone } = require('../window/wake_background.cjs');
      if (typeof notifySpeakingDone === 'function') notifySpeakingDone();
    } catch (_) {}

    // Authoritatively notify wakeLifecycle that speaking has completed
    try {
      const { wakeLifecycle } = require('./wake_lifecycle.cjs');
      if (wakeLifecycle && typeof wakeLifecycle.onSpeakingDone === 'function') {
        const isLive = options.overlayBridge?.isLiveMode !== undefined
          ? options.overlayBridge.isLiveMode
          : (options.isLiveMode !== undefined ? options.isLiveMode : wakeLifecycle.isLiveMode);
        if (options.sessionId && !options.progressOnly) wakeLifecycle.onSpeakingDone({ isLive });
      }
    } catch (_) {}

    if (onDone) onDone({ success, status: success ? 'HEALTHY' : 'DEGRADED' });
  };

  // The backend resolves the configured identity. A different provider/voice
  // is not a valid recovery for unavailable canonical speech.
  let remaining = cleanText;
  let success = false;
  do {
    let length = remaining.length;
    if (options.overlayBridge?.researchResult && length > 440) {
      const prefix = remaining.slice(0, 440);
      const boundary = Math.max(...Array.from(prefix.matchAll(/[.!?।](?:\s|$)/g), m => m.index + 1), 0);
      length = boundary || (prefix.lastIndexOf(' ') > 0 ? prefix.lastIndexOf(' ') : 440);
    }
    success = await BackendTTSAdapter.speak(remaining.slice(0, length), options);
    remaining = remaining.slice(length).trimStart();
  } while (success && remaining && isCurrent());
  if (!isCurrent()) return;
  if (success) { handleFinish(); return; }

  // Explicit user preference; the original provider remains first choice.
  let allowFemaleFallback = false;
  try {
    const { getBackendPath } = require('../config/index.cjs');
    const config = JSON.parse(fs.readFileSync(path.join(getBackendPath(), '..', 'nova.config.json'), 'utf8'));
    allowFemaleFallback = config.voice?.tts?.allow_female_fallback === true;
  } catch (_) {}
  if (allowFemaleFallback && isCurrent() && hasVisibleNovaWindow()) {
    console.warn('[NOVA_VOICE_MANAGER] Using user-approved temporary offline female voice');
    const recovered = await SapiFemaleFallbackAdapter.speak(cleanText, options);
    if (!isCurrent()) return;
    handleFinish(recovered);
    return;
  }

  // If canonical female providers fail, TRIGGER SAFE FAILURE (Zero SAPI / robotic Zira / male speech)
  console.error('[NOVA_VOICE_MANAGER] NOVA FEMALE VOICE UNAVAILABLE — Canonical female voice unavailable. Safe silence maintained (zero alternate/robotic/male voice output).');
  handleFinish(false);
}

/**
 * Instantly halts all active audio playback (Barge-in interrupt).
 * Clears pending requests, kills child players, and resets AEC guard.
 */
function stopCurrentSpeech() {
  clearInterval(_visibilityTimer);
  _visibilityTimer = null;
  _speechGeneration++;
  const cancelled = _cancelSpeechCallback;
  _cancelSpeechCallback = null;
  if (cancelled) cancelled();
  for (const req of _synthesisRequests) req.destroy();
  _synthesisRequests.clear();
  // 1. Cancel active Puter playback
  try {
    const { sendTtsStop } = require('../window/wake_background.cjs');
    if (typeof sendTtsStop === 'function') sendTtsStop();
  } catch (_) {}

  // 2. Clear all pending Puter promises
  for (const [id, req] of _pendingPuterRequests.entries()) {
    clearTimeout(req.timeoutId);
    req.resolve(false);
  }
  _pendingPuterRequests.clear();

  // 3. Kill any active PowerShell playback process
  if (_activePlayChild) {
    try {
      _activePlayChild.kill();
    } catch (_) {}
    _activePlayChild = null;
  }

  // Clear any pending MP3 promises
  for (const [id, req] of _pendingMp3Requests.entries()) {
    if (req.timeoutId) clearTimeout(req.timeoutId);
    req.resolve(false);
  }
  _pendingMp3Requests.clear();

  _isSpeaking = false;

  // 4. Release AEC guard
  try {
    const { notifySpeakingDone } = require('../window/wake_background.cjs');
    if (typeof notifySpeakingDone === 'function') notifySpeakingDone();
  } catch (_) {}
}

/**
 * Receives IPC callback when Puter audio element completes playback.
 * @param {object} data - { id, duration }
 */
function handlePuterSpeakDone(data) {
  const id = data?.id;
  if (id && _pendingPuterRequests.has(id)) {
    const req = _pendingPuterRequests.get(id);
    clearTimeout(req.timeoutId);
    _pendingPuterRequests.delete(id);
    req.resolve(true);
  }
}

/**
 * Receives IPC callback when Puter speech synthesis encounters an error.
 * @param {object} data - { id, error }
 */
function handlePuterSpeakError(data) {
  const id = data?.id;
  console.warn(`[NOVA_VOICE_MANAGER] Puter speak error reported: ${data?.error}`);
  if (id && _pendingPuterRequests.has(id)) {
    const req = _pendingPuterRequests.get(id);
    clearTimeout(req.timeoutId);
    _pendingPuterRequests.delete(id);
    req.resolve(false);
  }
}

/**
 * Receives IPC callback when native MP3 audio element completes playback (.onended).
 * @param {object} data - { id, duration }
 */
function handleMp3PlaybackDone(data) {
  const id = data?.id;
  if (id && _pendingMp3Requests.has(id)) {
    const req = _pendingMp3Requests.get(id);
    clearTimeout(req.timeoutId);
    _pendingMp3Requests.delete(id);
    console.log(`[NOVA_VOICE_MANAGER] Native MP3 playback ended naturally (.onended) duration=${data?.duration}s ✅`);
    req.resolve(true);
  }
}

function handleMp3PlaybackStarted(data) {
  const pending = _pendingMp3Requests.get(data?.id);
  if (pending) pending.onStart?.();
}

/**
 * Receives IPC callback when native MP3 playback encounters an error.
 * @param {object} data - { id, error }
 */
function handleMp3PlaybackError(data) {
  const id = data?.id;
  console.warn(`[NOVA_VOICE_MANAGER] Native MP3 playback error reported: ${data?.error}`);
  if (id && _pendingMp3Requests.has(id)) {
    const req = _pendingMp3Requests.get(id);
    clearTimeout(req.timeoutId);
    _pendingMp3Requests.delete(id);
    req.resolve(false);
  }
}

/**
 * Voice Discovery API
 * Discovers available voices from Puter, filtering strictly for female voices.
 */
function listVoices(options = {}) {
  const { sendTtsListVoices } = require('../window/wake_background.cjs');
  if (typeof sendTtsListVoices === 'function') {
    sendTtsListVoices(options);
  }
}

module.exports = {
  speak,
  stopCurrentSpeech,
  handlePuterSpeakDone,
  handlePuterSpeakError,
  handleMp3PlaybackDone,
  handleMp3PlaybackStarted,
  handleMp3PlaybackError,
  listVoices,
  isSpeaking: () => _isSpeaking,
  isFemaleVoice: isFemaleVoiceName,
  isFemaleVoiceName,
  getSapiFemaleFallbackScript,
  GENDER: VOICE_CONFIG.gender,
  VOICE_CONFIG,
};
