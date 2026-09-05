const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('novaDesktop', {
  setIgnoreMouseEvents: (ignore, options) => ipcRenderer.send('set-ignore-mouse-events', ignore, options),
  minimize: () => ipcRenderer.send('window-minimize'),
  maximize: () => ipcRenderer.send('window-maximize'),
  close: () => ipcRenderer.send('window-close'),
  onFloatingModeChanged: (callback) => {
    ipcRenderer.on('set-floating-mode', (event, isFloating) => callback(isFloating));
  },
  onWindowHidden: (callback) => {
    ipcRenderer.on('window-hidden', () => callback(true));
    ipcRenderer.on('window-shown', () => callback(false));
  },
  onVoicePause: (callback) => {
    ipcRenderer.on('pause-voice', () => callback(true));
    ipcRenderer.on('resume-voice', () => callback(false));
  },
  getSettings: () => ipcRenderer.invoke('get-settings'),
  saveSettings: (settings) => ipcRenderer.invoke('save-settings', settings),
  wakeUp: () => ipcRenderer.send('window-wake'),
  hide: () => ipcRenderer.send('window-hide'),
  exitApp: () => ipcRenderer.send('app-exit'),
  notifyStateChange: (stateData) => ipcRenderer.send('runtime:stateChange', stateData),
  onOpenChat: (callback) => {
    ipcRenderer.on('open-chat', () => callback());
  },
  onStartLiveVoice: (callback) => {
    ipcRenderer.on('start-live-voice', () => callback());
  },
  onStopLiveVoice: (callback) => {
    ipcRenderer.on('stop-live-voice', () => callback());
  },
  onRestartVoiceEngine: (callback) => {
    ipcRenderer.on('restart-voice-engine', () => callback());
  },
  onTriggerWake: (callback) => {
    ipcRenderer.on('trigger-wake', () => callback());
  },
  onSystemResume: (callback) => ipcRenderer.on('system-resume', () => callback()),

  // ── Step 9: Hologram Presentation Layer APIs ──────────────────────
  showHologram: () => ipcRenderer.invoke('hologram:show'),
  hideHologram: () => ipcRenderer.invoke('hologram:hide'),
  toggleHologram: () => ipcRenderer.invoke('hologram:toggle'),
  getHologramState: () => ipcRenderer.invoke('hologram:getState'),
  onHologramStateChanged: (callback) => {
    ipcRenderer.on('hologram:stateChanged', (event, visible) => callback(visible));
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
  onAvatarState: (callback) => ipcRenderer.on('avatar:setState', (e, state) => callback(state)),
  onAvatarEmotion: (callback) => ipcRenderer.on('avatar:setEmotion', (e, emotion) => callback(emotion)),
  onAvatarMouth: (callback) => ipcRenderer.on('avatar:setMouth', (e, val) => callback(val))
});


