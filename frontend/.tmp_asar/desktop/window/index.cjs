const { BrowserWindow } = require('electron');
const path = require('path');
const fs = require('fs');
const { isDev } = require('../config/index.cjs');

const CONFIG_PATH = path.join(__dirname, '..', '..', 'windowBounds.json');

const loadConfig = () => {
  try {
    if (fs.existsSync(CONFIG_PATH)) {
      return JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
    }
  } catch (e) {
    console.error('[Nova] Failed to load window config:', e);
  }
  return {};
};

const saveConfig = (data) => {
  try {
    fs.writeFileSync(CONFIG_PATH, JSON.stringify(data, null, 2));
  } catch (e) {
    console.error('[Nova] Failed to save window config:', e);
  }
};

const createMainWindow = () => {
  const config = loadConfig();
  
  const defaultWidth = 1280;
  const defaultHeight = 720;
  
  const bounds = config.windowBounds || { width: defaultWidth, height: defaultHeight };
  const alwaysOnTop = config.alwaysOnTop ?? false;

  const mainWindow = new BrowserWindow({
    width: bounds.width,
    height: bounds.height,
    x: bounds.x,
    y: bounds.y,
    minWidth: 640,
    minHeight: 450,
    resizable: true,
    transparent: true,
    frame: false,
    hasShadow: true,
    alwaysOnTop: alwaysOnTop,
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'index.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false // Keep Web Speech API active when minimized
    }
  });

  // Save bounds on resize/move
  const saveBounds = () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      saveConfig({
        windowBounds: mainWindow.getBounds(),
        alwaysOnTop: mainWindow.isAlwaysOnTop()
      });
    }
  };
  mainWindow.on('resized', saveBounds);
  mainWindow.on('moved', saveBounds);

  // Real Close/Exit: when the main window is closed, cleanly quit the application
  mainWindow.on('close', () => {
    if (!global.isQuitting) {
      global.isQuitting = true;
      const { app } = require('electron');
      app.quit();
    }
  });

  // Start in Normal mode by default
  mainWindow.setIgnoreMouseEvents(false);

  if (isDev) {
    mainWindow.loadURL('http://localhost:5173');
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', '..', 'dist', 'index.html'));
  }

  return mainWindow;
};

module.exports = {
  createMainWindow
};
