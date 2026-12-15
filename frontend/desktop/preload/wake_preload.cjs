/**
 * wake_preload.cjs — Preload for Nova Wake Background Window
 * ──────────────────────────────────────────────────────────
 * Exposes a minimal IPC bridge for the wake_background.html page.
 * The renderer communicates wake detections and state via this bridge.
 */

'use strict';

const { contextBridge, ipcRenderer } = require('electron');

// Expose wake IPC to the background page's global scope
contextBridge.exposeInMainWorld('__novaWakeIPC', {
  localPort: ipcRenderer.sendSync('nova:local-port'),
  /**
   * Send a message from the wake renderer to the main process.
   * @param {string} channel
   * @param {any} data
   */
  send: (channel, data) => {
    const allowed = [
      'wake:detected',
      'wake:error',
      'wake:runtime-ready',
      'wake:disabled',
      'wake:manual-test-overlay',
      'wake:command-captured',
      'wake:partial-transcript',
      'wake:audio-level',
      'wake:timeout',
      'wake:state-change',
      'wake:vad-state',
      'wake:barge-in',
      'wake:nova-speaking-start',
      'wake:nova-speaking-done',
      'tts:puter-speak-done',
      'tts:puter-speak-error',
      'tts:mp3-playback-done',
      'tts:mp3-playback-started',
      'tts:mp3-playback-error',
      'tts:list-voices-result',
      'tts:audio-amplitude',
    ];
    if (allowed.includes(channel)) {
      ipcRenderer.send(channel, data);
    }
  },

  /**
   * Listen for messages from the main process to the wake renderer.
   * @param {string} channel
   * @param {Function} callback
   */
  on: (channel, callback) => {
    const allowed = [
      'wake:disable',
      'wake:enable',
      'wake:system-resume',
      'wake:nova-speaking-start',
      'wake:nova-speaking-done',
      'wake:set-live-mode',
      'wake:reset-to-standby',
      'tts:puter-speak',
      'tts:play-mp3',
      'tts:stop',
      'tts:list-voices',
    ];
    if (allowed.includes(channel)) {
      ipcRenderer.on(channel, (event, data) => callback(data));
    }
  },
  sttTranscribe: (payload) => ipcRenderer.invoke('wake:stt-transcribe', payload),
});
