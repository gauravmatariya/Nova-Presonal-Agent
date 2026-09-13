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

// ── Load Environment Configuration from backend/.env if needed ─────
function loadEnvConfig() {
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

const BACKEND_URL = 'http://127.0.0.1:8000';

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
        `${BACKEND_URL}/api/tts`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(postData),
          },
          timeout: 15000,
        },
        (res) => {
          if (res.statusCode !== 200) {
            console.warn(`[BACKEND_TTS_ADAPTER] /api/tts HTTP ${res.statusCode}`);
            resolve(false);
            return;
          }

          const chunks = [];
          res.on('data', (chunk) => chunks.push(chunk));
          res.on('end', () => {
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

              // Safety timeout: 45s cap so promise never hangs indefinitely
              const timeoutId = setTimeout(() => {
                if (_pendingMp3Requests.has(requestId)) {
                  console.warn(`[BACKEND_TTS_ADAPTER] Native playback safety timeout reached (45s cap) for ${requestId}`);
                  _pendingMp3Requests.delete(requestId);
                  resolve(true);
                }
              }, 45000);

              _pendingMp3Requests.set(requestId, { resolve, timeoutId });

              try {
                const { sendPlayMp3 } = require('../window/wake_background.cjs');
                sendPlayMp3({
                  id: requestId,
                  base64: buffer.toString('base64'),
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

  async speak(text) {
    return new Promise((resolve) => {
      const psCommand = getSapiFemaleFallbackScript(text);
      const child = spawn('powershell.exe', ['-NoProfile', '-Command', psCommand], { windowsHide: true });
      _activePlayChild = child;

      child.stdout.on('data', (d) => {
        console.log('[NOVA_VOICE_MANAGER SAPI]', d.toString().trim());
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
async function speak(text, onDone, options = {}) {
  if (!text || typeof text !== 'string' || !text.trim()) {
    if (onDone) onDone();
    return;
  }

  const cleanText = text.trim();
  console.log(`[NOVA_VOICE_MANAGER] Speak requested (len=${cleanText.length}) | Gender: FEMALE`);

  // Halt any current speech to prevent overlapping audio
  stopCurrentSpeech();

  _isSpeaking = true;

  // Activate AEC guard: notify wake background window that Nova is speaking
  try {
    const { notifySpeakingStart } = require('../window/wake_background.cjs');
    if (typeof notifySpeakingStart === 'function') notifySpeakingStart();
  } catch (_) {}

  // Update visual overlay state if bridge provided
  if (options.overlayBridge?.sendToOverlay) {
    options.overlayBridge.sendToOverlay('overlay:setState', { state: 'SPEAKING', command: cleanText });
  }

  // Authoritatively notify wakeLifecycle that speaking has started
  try {
    const { wakeLifecycle } = require('./wake_lifecycle.cjs');
    if (wakeLifecycle && typeof wakeLifecycle.onSpeakingStart === 'function') {
      wakeLifecycle.onSpeakingStart();
    }
  } catch (_) {}

  const handleFinish = () => {
    if (!_isSpeaking) return;
    _isSpeaking = false;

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
        wakeLifecycle.onSpeakingDone({ isLive });
      }
    } catch (_) {}

    if (onDone) onDone();
  };

  const requestedProvider = (options.provider || VOICE_CONFIG.provider || 'edge-tts').toLowerCase();

  let success = false;

  if (requestedProvider === 'puter') {
    // 1. Try Puter TTS
    console.log('[NOVA_VOICE_MANAGER] Attempting Puter TTS provider...');
    success = await PuterTTSAdapter.speak(cleanText, options);
    if (success) {
      console.log('[NOVA_VOICE_MANAGER] Puter female TTS playback complete ✅');
      handleFinish();
      return;
    }

    // 2. Fallback strictly to Canonical Backend Edge-TTS SwaraNeural
    console.warn('[NOVA_VOICE_MANAGER] Puter TTS unavailable or failed — falling back to Canonical Backend female TTS...');
    success = await BackendTTSAdapter.speak(cleanText, options);
    if (success) {
      console.log('[NOVA_VOICE_MANAGER] Backend female TTS playback complete ✅');
      handleFinish();
      return;
    }

  } else {
    // Primary: Canonical Backend Edge-TTS / ElevenLabs SwaraNeural
    console.log('[NOVA_VOICE_MANAGER] Attempting Backend TTS provider...');
    success = await BackendTTSAdapter.speak(cleanText, options);
    if (success) {
      console.log('[NOVA_VOICE_MANAGER] Backend female TTS playback complete ✅');
      handleFinish();
      return;
    }

    // Fallback: Puter TTS if available and configured
    console.warn('[NOVA_VOICE_MANAGER] Backend TTS unavailable — attempting Puter female TTS...');
    success = await PuterTTSAdapter.speak(cleanText, options);
    if (success) {
      console.log('[NOVA_VOICE_MANAGER] Puter female TTS playback complete ✅');
      handleFinish();
      return;
    }
  }

  // If canonical female providers fail, TRIGGER SAFE FAILURE (Zero SAPI / robotic Zira / male speech)
  console.error('[NOVA_VOICE_MANAGER] NOVA FEMALE VOICE UNAVAILABLE — Canonical female voice unavailable. Safe silence maintained (zero alternate/robotic/male voice output).');
  handleFinish();
}

/**
 * Instantly halts all active audio playback (Barge-in interrupt).
 * Clears pending requests, kills child players, and resets AEC guard.
 */
function stopCurrentSpeech() {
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
  handleMp3PlaybackError,
  listVoices,
  isSpeaking: () => _isSpeaking,
  isFemaleVoice: isFemaleVoiceName,
  isFemaleVoiceName,
  getSapiFemaleFallbackScript,
  GENDER: VOICE_CONFIG.gender,
  VOICE_CONFIG,
};
