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
  onSystemResume: (callback) => ipcRenderer.on('system-resume', () => callback())
});
