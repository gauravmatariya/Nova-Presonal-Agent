/**
 * nova_voice_manager.cjs — Canonical Desktop Voice Controller (Electron / Node)
 * ═════════════════════════════════════════════════════════════════════════════
 * THE ONE AUTHORITATIVE VOICE CONTROLLER for Nova Desktop Runtime.
 *
 * Enforces:
 *   1. Nova voice identity is STRICTLY FEMALE.
 *   2. Zero male fallback — NEVER fall back to system default (Microsoft David).
 *   3. All desktop speech (commands, wake, search, apps, errors) routes here.
 *   4. Primary: Backend /api/tts (ElevenLabs or Edge-TTS SwaraNeural female voice).
 *   5. Fallback: Local Windows SAPI strictly verified FEMALE voice (Microsoft Zira).
 *   6. If no female voice exists: FAILS SAFELY with NO_VALID_FEMALE_VOICE_AVAILABLE.
 *   7. Coordinates with AEC (acoustic echo cancellation) to prevent self-listening.
 */

'use strict';

const http = require('http');
const { spawn } = require('child_process');

const BACKEND_URL = 'http://127.0.0.1:8000';

// Canonical female voice configuration
const VOICE_CONFIG = {
  assistant: 'Nova',
  gender: 'FEMALE',
  primaryBackendVoice: 'hi-IN-SwaraNeural',
  forbiddenVoices: [
    'david', 'male', 'mark', 'george', 'hemant', 'ravi',
    'sean', 'stefan', 'richard', 'james', 'echo', 'fable', 'onyx', 'p236'
  ]
};

/**
 * Checks if a voice name is strictly verified female and not in forbidden list.
 * @param {string} name
 * @returns {boolean}
 */
function isFemaleVoiceName(name) {
  if (!name || typeof name !== 'string') return false;
  const low = name.toLowerCase();

  for (const forbidden of VOICE_CONFIG.forbiddenVoices) {
    if (low.includes(forbidden)) return false;
  }

  const approvedFemaleVoiceIds = [
    '1odiwch5rqjteau7fgu0',
    'y42fdfiojisfhvvncqqy',
    '21m00tcm4tlvdq8ikwam',
    'exavitqu4vr4xnsdxmal',
    'nova',
    'shimmer',
    'alloy'
  ];
  if (approvedFemaleVoiceIds.includes(low)) return true;

  const femaleMarkers = [
    'female', 'zira', 'swara', 'heera', 'kalpana', 'neerja',
    'jenny', 'aria', 'samantha', 'hazel', 'karen', 'victoria'
  ];

  return femaleMarkers.some((m) => low.includes(m));
}

/**
 * Speaks text using canonical female voice pipeline.
 *
 * Tier 1: High-quality backend /api/tts (natural female ElevenLabs / Edge-TTS SwaraNeural)
 * Tier 2: Local Windows SAPI strictly verified FEMALE voice (Zira)
 * Fail-safe: Controlled error, zero male output.
 *
 * @param {string} text - Text to speak
 * @param {Function} [onDone] - Completion callback
 * @param {object} [options] - Options (overlayBridge, etc.)
 */
function speak(text, onDone, options = {}) {
  if (!text || typeof text !== 'string' || !text.trim()) {
    if (onDone) onDone();
    return;
  }

  const cleanText = text.trim();
  console.log(`[NOVA_VOICE_MANAGER] Speak requested (len=${cleanText.length}) | Gender: FEMALE`);

  // Activate AEC guard: notify wake background window that Nova is speaking
  try {
    const { notifySpeakingStart } = require('../window/wake_background.cjs');
    if (typeof notifySpeakingStart === 'function') notifySpeakingStart();
  } catch (_) {}

  // Update visual overlay state if bridge provided
  if (options.overlayBridge?.sendToOverlay) {
    options.overlayBridge.sendToOverlay('overlay:setState', { state: 'SPEAKING', command: cleanText });
  }

  const handleFinish = () => {
    // Release AEC guard
    try {
      const { notifySpeakingDone } = require('../window/wake_background.cjs');
      if (typeof notifySpeakingDone === 'function') notifySpeakingDone();
    } catch (_) {}

    if (onDone) onDone();
  };

  // ── Strategy 1: Primary Backend TTS (/api/tts) ───────────────────
  _speakViaBackend(cleanText)
    .then((success) => {
      if (success) {
        console.log('[NOVA_VOICE_MANAGER] Backend female TTS playback complete ✅');
        handleFinish();
      } else {
        console.warn('[NOVA_VOICE_MANAGER] Backend TTS unavailable — attempting verified female SAPI fallback...');
        _speakViaFemaleSapi(cleanText, handleFinish);
      }
    })
    .catch((err) => {
      console.warn('[NOVA_VOICE_MANAGER] Backend speak error:', err.message);
      _speakViaFemaleSapi(cleanText, handleFinish);
    });
}

/**
 * Requests backend /api/tts and plays MP3 bytes via PowerShell Windows.Media player.
 * @param {string} text
 * @returns {Promise<boolean>}
 */
function _speakViaBackend(text) {
  return new Promise((resolve) => {
    const postData = JSON.stringify({
      text: text.slice(0, 800),
      voice: 'swara',
      model: 'tts-1-hd',
    });

    const req = http.request(
      `${BACKEND_URL}/api/tts`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(postData),
        },
        timeout: 4000,
      },
      (res) => {
        if (res.statusCode !== 200) {
          resolve(false);
          return;
        }

        const chunks = [];
        res.on('data', (chunk) => chunks.push(chunk));
        res.on('end', () => {
          const buffer = Buffer.concat(chunks);
          if (buffer.length < 100) {
            resolve(false);
            return;
          }

          // Play MP3 audio in background without blocking UI
          _playMp3Buffer(buffer, () => resolve(true));
        });
      }
    );

    req.on('error', () => resolve(false));
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });

    req.write(postData);
    req.end();
  });
}

/**
 * Plays MP3 buffer using a hidden PowerShell Windows Media Player component.
 * @param {Buffer} buffer
 * @param {Function} onFinished
 */
function _playMp3Buffer(buffer, onFinished) {
  try {
    const os = require('os');
    const path = require('path');
    const fs = require('fs');

    const tempPath = path.join(os.tmpdir(), `nova_speech_${Date.now()}.mp3`);
    fs.writeFileSync(tempPath, buffer);

    const psPlayScript = `
      Add-Type -AssemblyName presentationCore;
      $player = New-Object System.Windows.Media.MediaPlayer;
      $player.Open([System.Uri]'${tempPath.replace(/'/g, "''")}');
      $player.Play();
      Start-Sleep -Milliseconds 350;
      $dur = $player.NaturalDuration.TimeSpan.TotalSeconds;
      if ($dur -gt 0) { Start-Sleep -Seconds ($dur + 0.3) } else { Start-Sleep -Seconds 3 };
      $player.Close();
    `;

    const child = spawn('powershell.exe', ['-NoProfile', '-Command', psPlayScript], { windowsHide: true });
    child.on('close', () => {
      try { fs.unlinkSync(tempPath); } catch (_) {}
      onFinished();
    });
    child.on('error', () => {
      try { fs.unlinkSync(tempPath); } catch (_) {}
      onFinished();
    });
  } catch (err) {
    console.warn('[NOVA_VOICE_MANAGER] _playMp3Buffer error:', err.message);
    onFinished();
  }
}

/**
 * Strategy 2: Local Windows SAPI strictly verified FEMALE voice.
 * HARD REJECTION of male voices or system defaults.
 * If no verified female voice exists, fails safely without speaking.
 *
 * @param {string} text
 * @param {Function} onDone
 */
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
      Write-Error '[VOICE_MANAGER] NO_VALID_FEMALE_VOICE_AVAILABLE — Refusing to speak with male default voice';
      exit 2;
    }
  `;
}

/**
 * Strategy 2: Local Windows SAPI strictly verified FEMALE voice.
 * HARD REJECTION of male voices or system defaults.
 * If no verified female voice exists, fails safely without speaking.
 *
 * @param {string} text
 * @param {Function} onDone
 */
function _speakViaFemaleSapi(text, onDone) {
  const psCommand = getSapiFemaleFallbackScript(text);
  const child = spawn('powershell.exe', ['-NoProfile', '-Command', psCommand], { windowsHide: true });

  child.stdout.on('data', (d) => {
    console.log('[NOVA_VOICE_MANAGER SAPI]', d.toString().trim());
  });

  child.stderr.on('data', (e) => {
    console.warn('[NOVA_VOICE_MANAGER SAPI Warning]', e.toString().trim());
  });

  child.on('close', (code) => {
    if (code === 0) {
      console.log('[NOVA_VOICE_MANAGER] Female SAPI speech completed successfully ✅');
    } else {
      console.warn(`[NOVA_VOICE_MANAGER] Female SAPI speech exited with code ${code} (no male voice used)`);
    }
    if (onDone) onDone();
  });

  child.on('error', (err) => {
    console.warn('[NOVA_VOICE_MANAGER] PowerShell SAPI error:', err.message);
    if (onDone) onDone();
  });
}

module.exports = {
  speak,
  isFemaleVoice: isFemaleVoiceName,
  isFemaleVoiceName,
  getSapiFemaleFallbackScript,
  GENDER: VOICE_CONFIG.gender,
  VOICE_CONFIG,
};
