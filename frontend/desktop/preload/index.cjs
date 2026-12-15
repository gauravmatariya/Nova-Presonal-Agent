const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('novaDesktop', {
  localPort: ipcRenderer.sendSync('nova:local-port'),
  repairService: () => ipcRenderer.invoke('nova:local-repair'),
  deviceCheck: () => ipcRenderer.invoke('nova:device-check'),
  updates: action => ipcRenderer.invoke('nova:updates', action),
  onUpdateState: callback => {
    const listener = (_, status) => callback(status);
    ipcRenderer.on('nova:update-state', listener);
    return () => ipcRenderer.removeListener('nova:update-state', listener);
  },
  account: (action, payload) => ipcRenderer.invoke('nova:account', action, payload),
  onConversationTurn: (callback) => {
    const handler = (_, turn) => callback(turn);
    ipcRenderer.on('nova:turn', handler);
    return () => ipcRenderer.removeListener('nova:turn', handler);
  },
  setIgnoreMouseEvents: (ignore, options) => ipcRenderer.send('set-ignore-mouse-events', ignore, options),
  minimize: () => ipcRenderer.send('window-minimize'),
  maximize: () => ipcRenderer.send('window-maximize'),
  close: () => ipcRenderer.send('window-close'),
  isMaximized: () => ipcRenderer.invoke('window-is-maximized'),
  onMaximizeChanged: (callback) => {
    const handler = (_, isMax) => callback(Boolean(isMax));
    ipcRenderer.on('window:maximized', handler);
    return () => ipcRenderer.removeListener('window:maximized', handler);
  },
  isMaximized: () => ipcRenderer.invoke('window-is-maximized'),
  onMaximizeChanged: (callback) => {
    const handler = (_, isMax) => callback(Boolean(isMax));
    ipcRenderer.on('window:maximized', handler);
    return () => ipcRenderer.removeListener('window:maximized', handler);
  },
  onFloatingModeChanged: (callback) => {
    const handler = (event, isFloating) => callback(isFloating);
    ipcRenderer.on('set-floating-mode', handler);
    return () => ipcRenderer.removeListener('set-floating-mode', handler);
  },
  onWindowHidden: (callback) => {
    const onHide = () => callback(true);
    const onShow = () => callback(false);
    ipcRenderer.on('window-hidden', onHide);
    ipcRenderer.on('window-shown', onShow);
    return () => {
      ipcRenderer.removeListener('window-hidden', onHide);
      ipcRenderer.removeListener('window-shown', onShow);
    };
  },
  onVoicePause: (callback) => {
    const onPause = () => callback(true);
    const onResume = () => callback(false);
    ipcRenderer.on('pause-voice', onPause);
    ipcRenderer.on('resume-voice', onResume);
    return () => {
      ipcRenderer.removeListener('pause-voice', onPause);
      ipcRenderer.removeListener('resume-voice', onResume);
    };
  },
  getSettings: () => ipcRenderer.invoke('get-settings'),
  saveSettings: (settings) => ipcRenderer.invoke('save-settings', settings),
  wakeUp: () => ipcRenderer.send('window-wake'),
  hide: () => ipcRenderer.send('window-hide'),
  exitApp: () => ipcRenderer.send('app-exit'),
  notifyStateChange: (stateData) => ipcRenderer.send('runtime:stateChange', stateData),
  onOpenChat: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('open-chat', handler);
    return () => ipcRenderer.removeListener('open-chat', handler);
  },
  onStartLiveVoice: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('start-live-voice', handler);
    return () => ipcRenderer.removeListener('start-live-voice', handler);
  },
  onStopLiveVoice: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('stop-live-voice', handler);
    return () => ipcRenderer.removeListener('stop-live-voice', handler);
  },
  onRestartVoiceEngine: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('restart-voice-engine', handler);
    return () => ipcRenderer.removeListener('restart-voice-engine', handler);
  },
  onTriggerWake: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('trigger-wake', handler);
    return () => ipcRenderer.removeListener('trigger-wake', handler);
  },
  onSystemResume: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('system-resume', handler);
    return () => ipcRenderer.removeListener('system-resume', handler);
  },

  // ── Step 9: Hologram Presentation Layer APIs ──────────────────────
  showHologram: () => ipcRenderer.invoke('hologram:show'),
  hideHologram: () => ipcRenderer.invoke('hologram:hide'),
  toggleHologram: () => ipcRenderer.invoke('hologram:toggle'),
  getHologramState: () => ipcRenderer.invoke('hologram:getState'),
  onHologramStateChanged: (callback) => {
    const handler = (event, visible) => callback(visible);
    ipcRenderer.on('hologram:stateChanged', handler);
    return () => ipcRenderer.removeListener('hologram:stateChanged', handler);
  },
  onHologramVisibilityChanged: (callback) => {
    const handler = (event, visible) => callback(visible);
    ipcRenderer.on('hologram:visibilityChanged', handler);
    return () => ipcRenderer.removeListener('hologram:visibilityChanged', handler);
  },
  setHologramAlwaysOnTop: (flag) => ipcRenderer.send('hologram:setAlwaysOnTop', flag),
  getHologramBounds: () => ipcRenderer.invoke('hologram:getBounds'),
  setHologramSize: (size) => ipcRenderer.send('hologram:setSize', size),
  setHologramBounds: (bounds) => ipcRenderer.send('hologram:setBounds', bounds),
  resolveVrmPath: () => ipcRenderer.invoke('vrm:resolvePath'),

  // ── Avatar State Bridge (Main Window <-> Hologram Window) ──────────
  sendAvatarState: (state) => ipcRenderer.send('avatar:syncState', state),
  sendAvatarEmotion: (emotion) => ipcRenderer.send('avatar:syncEmotion', emotion),
  sendAvatarMouth: (val) => ipcRenderer.send('avatar:syncMouth', val),
  onAvatarState: (callback) => {
    const handler = (e, state) => callback(state);
    ipcRenderer.on('avatar:setState', handler);
    return () => ipcRenderer.removeListener('avatar:setState', handler);
  },
  onAvatarEmotion: (callback) => {
    const handler = (e, emotion) => callback(emotion);
    ipcRenderer.on('avatar:setEmotion', handler);
    return () => ipcRenderer.removeListener('avatar:setEmotion', handler);
  },
  onAvatarMouth: (callback) => {
    const handler = (e, val) => callback(val);
    ipcRenderer.on('avatar:setMouth', handler);
    return () => ipcRenderer.removeListener('avatar:setMouth', handler);
  },

  // ── Wake Layer APIs ───────────────────────────────────────────────

  /** Called by renderer (overlay or main) when Nova TTS starts speaking.
   *  Triggers AEC guard in the wake background window. */
  notifyWakeSpeakingStart: () => ipcRenderer.send('wake:tts-speaking-start'),

  /** Called by renderer when Nova TTS finishes speaking. */
  notifyWakeSpeakingDone: () => ipcRenderer.send('wake:tts-speaking-done'),

  /** Disable wake detection (tray or settings). */
  disableWake: () => ipcRenderer.send('wake:disable-request'),

  /** Enable wake detection. */
  enableWake: () => ipcRenderer.send('wake:enable-request'),

  /** Request main window to be shown (lazy creation if needed). */
  openMainWindow: () => ipcRenderer.send('wake:open-main-window'),

  /** Notify main process of wake overlay state for tray updates. */
  notifyWakeState: (state, data) => ipcRenderer.send('wake:state-change', { state, ...data }),

  /** Listen for wake overlay show event. */
  onWakeOverlayShow: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('wake-overlay:show', handler);
    return () => ipcRenderer.removeListener('wake-overlay:show', handler);
  },

  /** Listen for wake overlay hide event. */
  onWakeOverlayHide: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('wake-overlay:hide', handler);
    return () => ipcRenderer.removeListener('wake-overlay:hide', handler);
  },

  // ── Canonical Nova Voice Manager API (Electron <-> Main) ───────────
  speak: (text, options) => ipcRenderer.invoke('tts:speak', { text, options }),
  stopSpeech: () => ipcRenderer.send('tts:stop'),

  /** Listen for overlay state updates from main process. */
  onOverlayStateUpdate: (callback) => {
    const handler = (e, data) => callback(data);
    ipcRenderer.on('overlay:setState', handler);
    return () => ipcRenderer.removeListener('overlay:setState', handler);
  },

  /** Listen for overlay transcript updates from main process. */
  onOverlayTranscriptUpdate: (callback) => {
    const handler = (e, data) => callback(data);
    ipcRenderer.on('overlay:setTranscript', handler);
    return () => ipcRenderer.removeListener('overlay:setTranscript', handler);
  },

  /** Listen for live audio volume level updates. */
  onOverlayVolumeUpdate: (callback) => {
    const handler = (e, data) => callback(data);
    ipcRenderer.on('overlay:setVolume', handler);
    return () => ipcRenderer.removeListener('overlay:setVolume', handler);
  },

  /** Listen for live mode status updates from main process. */
  onOverlayLiveModeUpdate: (callback) => {
    const handler = (e, data) => callback(data);
    ipcRenderer.on('overlay:setLiveMode', handler);
    return () => ipcRenderer.removeListener('overlay:setLiveMode', handler);
  },

  /** Listen for real-time VAD state & silence countdown updates. */
  onOverlayVadUpdate: (callback) => {
    const handler = (e, data) => callback(data);
    ipcRenderer.on('overlay:setVadState', handler);
    return () => ipcRenderer.removeListener('overlay:setVadState', handler);
  },

  /** Toggles continuous live conversation mode from overlay button. */
  toggleLiveMode: (isLive) => ipcRenderer.send('wake:toggle-live-mode', { isLive }),

  /** Explicitly hides the wake overlay window. */
  hideWakeOverlay: () => ipcRenderer.send('wake:hide-overlay'),

  /** Closes current wake session and returns to standby cleanly. */
  closeWakeSession: () => ipcRenderer.send('wake:close-session'),

  /** Shows the wake overlay window. */
  showWakeOverlay: () => ipcRenderer.send('wake:show-overlay'),

  /** Triggers developer manual visual test SHOW_NOVA_WAKE_UI. */
  triggerManualWakeUI: () => ipcRenderer.send('wake:manual-test-overlay'),
});


