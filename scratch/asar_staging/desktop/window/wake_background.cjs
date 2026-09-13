/**
 * wake_background.cjs — Nova Wake Background Window
 * ──────────────────────────────────────────────────
 * Creates an invisible 1×1px Electron BrowserWindow that continuously
 * runs the Web Speech API wake word detection engine (wake_background.html).
 *
 * Design principles:
 *  - Invisible to user (no frame, no taskbar, no shadow, opacity 0)
 *  - backgroundThrottling: false — JS keeps running even when unfocused
 *  - Crash-isolated from the overlay and main windows
 *  - Single owner of microphone during standby
 *  - Cleanly stopped via IPC without restarting the whole runtime
 */

'use strict';

const { BrowserWindow, app, ipcMain } = require('electron');
const path = require('path');
const { isDev } = require('../config/index.cjs');

let _wakeBackgroundWindow = null;
let _crashCallback        = null;
let _readyCallback        = null;

/**
 * Creates the hidden wake background window.
 * Must be called ONCE after app.whenReady().
 *
 * @param {{ onCrash?: Function, onReady?: Function, onWakeDetected?: Function }} callbacks
 * @returns {BrowserWindow}
 */
function createWakeBackgroundWindow(callbacks = {}) {
  if (_wakeBackgroundWindow && !_wakeBackgroundWindow.isDestroyed()) {
    console.warn('[Nova Wake BG Window] Already created — returning existing instance');
    return _wakeBackgroundWindow;
  }

  _crashCallback = callbacks.onCrash;
  _readyCallback = callbacks.onReady;

  const win = new BrowserWindow({
    width:  1,
    height: 1,
    x: -100,  // Off-screen, just in case
    y: -100,
    show:         false,
    frame:        false,
    transparent:  true,
    hasShadow:    false,
    skipTaskbar:  true,
    alwaysOnTop:  false,
    focusable:    false,
    resizable:    false,
    movable:      false,
    minimizable:  false,
    maximizable:  false,
    closable:     false,  // Prevent accidental close; only main process can destroy it
    webPreferences: {
      preload:              path.join(__dirname, '..', 'preload', 'wake_preload.cjs'),
      contextIsolation:     true,
      nodeIntegration:      false,
      sandbox:              false,            // Need IPC access via preload
      backgroundThrottling: false,           // CRITICAL: keep wake detection running
      audioMuted:           false,           // Allow chime audio if needed
      webSecurity:          false,           // Allow CORS-free API calls to Groq and backend
    },
  });

  // Never show this window visually
  win.setOpacity(0);

  // Crash isolation: renderer crash must not kill Nova Core
  win.webContents.on('render-process-gone', (event, details) => {
    console.error('[Nova Wake BG] Renderer crashed:', details.reason, '— isolated, recovering');
    _wakeBackgroundWindow = null;
    _crashCallback?.(details);
  });

  // Console message handler: Electron's console-message event signature is
  // (event, level: number, message: string, line: number, sourceId: string)
  win.webContents.on('console-message', (_event, level, message, _line, _sourceId) => {
    // Always print wake background messages for debugging wake pipeline
    const prefix = level >= 2 ? '[Wake BG ⚠]' : '[Wake BG]';
    console.log(`${prefix} ${message}`);
  });

  win.on('closed', () => {
    _wakeBackgroundWindow = null;
  });

  // Load the minimal wake detection page
  if (isDev) {
    // In dev, load from the public/ directory via file: protocol
    const htmlPath = path.join(__dirname, '..', '..', 'public', 'wake_background.html');
    win.loadFile(htmlPath).catch((err) => {
      console.error('[Nova Wake BG] Failed to load wake_background.html:', err.message);
    });
  } else {
    // In production, load from dist/
    const htmlPath = path.join(__dirname, '..', '..', 'dist', 'wake_background.html');
    win.loadFile(htmlPath).catch(() => {
      // Fallback: try public/
      const fallback = path.join(__dirname, '..', '..', 'public', 'wake_background.html');
      win.loadFile(fallback).catch((err) => {
        console.error('[Nova Wake BG] Critical: Failed to load wake page:', err.message);
      });
    });
  }

  _wakeBackgroundWindow = win;
  return win;
}

/**
 * Sends an IPC message to the wake background window's renderer.
 * @param {string} channel
 * @param {any} data
 */
function sendToWakeBackground(channel, data) {
  try {
    if (_wakeBackgroundWindow && !_wakeBackgroundWindow.isDestroyed()) {
      _wakeBackgroundWindow.webContents.send(channel, data);
    }
  } catch (e) {
    console.warn('[Nova Wake BG] Failed to send IPC:', channel, e.message);
  }
}

/**
 * Disables wake detection — stops microphone without destroying window.
 */
function disableWake() {
  sendToWakeBackground('wake:disable', {});
}

/**
 * Re-enables wake detection.
 */
function enableWake() {
  sendToWakeBackground('wake:enable', {});
}

/**
 * Notifies the wake background window that Nova TTS is speaking.
 * This activates AEC guard — prevents Nova's own voice from triggering wake.
 */
function notifySpeakingStart() {
  sendToWakeBackground('wake:nova-speaking-start', {});
}

/**
 * Notifies the wake background window that Nova TTS has finished speaking.
 * Resumes wake detection after acoustic settling period.
 */
function notifySpeakingDone() {
  sendToWakeBackground('wake:nova-speaking-done', {});
}

/**
 * Destroys the wake background window completely.
 * Called during full shutdown only.
 */
function destroyWakeBackgroundWindow() {
  if (_wakeBackgroundWindow && !_wakeBackgroundWindow.isDestroyed()) {
    try {
      _wakeBackgroundWindow.webContents.send('wake:disable', {});
      _wakeBackgroundWindow.removeAllListeners('closed');
      _wakeBackgroundWindow.destroy();
    } catch (e) {
      console.warn('[Nova Wake BG] Error during destroy:', e.message);
    }
    _wakeBackgroundWindow = null;
  }
}

/**
 * Returns the wake background window instance, or null if not created.
 */
function getWakeBackgroundWindow() {
  return (_wakeBackgroundWindow && !_wakeBackgroundWindow.isDestroyed())
    ? _wakeBackgroundWindow
    : null;
}

/**
 * Resets the wake background window to clean standby listening.
 * Cancels any active utterance capture, clears timers, and re-arms wake word detection.
 */
function resetWakeToStandby() {
  sendToWakeBackground('wake:reset-to-standby', {});
}

/**
 * Sends a Puter TTS speech synthesis request to the background audio host.
 * @param {object} payload - { id, text, voice, model, language, instructions, token }
 */
function sendPuterSpeak(payload) {
  sendToWakeBackground('tts:puter-speak', payload);
}

/**
 * Sends a native MP3 audio playback request to the background audio host.
 * @param {object} payload - { id, base64 }
 */
function sendPlayMp3(payload) {
  sendToWakeBackground('tts:play-mp3', payload);
}

/**
 * Stops active TTS speech playback across the background window.
 */
function sendTtsStop() {
  sendToWakeBackground('tts:stop', {});
}

/**
 * Queries voice discovery from Puter in the background window.
 * @param {object} payload
 */
function sendTtsListVoices(payload = {}) {
  sendToWakeBackground('tts:list-voices', payload);
}

module.exports = {
  createWakeBackgroundWindow,
  destroyWakeBackgroundWindow,
  sendToWakeBackground,
  disableWake,
  enableWake,
  resetWakeToStandby,
  notifySpeakingStart,
  notifySpeakingDone,
  getWakeBackgroundWindow,
  sendPuterSpeak,
  sendPlayMp3,
  sendTtsStop,
  sendTtsListVoices,
};
