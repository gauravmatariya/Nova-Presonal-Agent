const electron = require('electron');
const app = electron.app || electron.remote?.app;
const path = require('path');

const isDev = !app?.isPackaged;
const appDataPath = app?.getPath ? app.getPath('userData') : path.join(process.env.APPDATA || process.env.USERPROFILE || '.', 'NovaAppData');
const logsPath = path.join(appDataPath, 'logs');


// The Python backend is either in the project root (dev) or packaged in resources (prod)
const getBackendPath = () => {
  if (isDev) {
    return path.join(__dirname, '..', '..', '..', 'backend');
  } else {
    return path.join(process.resourcesPath, 'backend');
  }
};

const getPythonExecutable = () => {
  const base = getBackendPath();
  if (isDev) {
    return path.join(base, 'venv', 'Scripts', 'python.exe');
  } else {
    // In production, we use the PyInstaller compiled executable
    return path.join(base, 'nova_core.exe');
  }
};

module.exports = {
  isDev,
  appDataPath,
  logsPath,
  getBackendPath,
  getPythonExecutable
};
