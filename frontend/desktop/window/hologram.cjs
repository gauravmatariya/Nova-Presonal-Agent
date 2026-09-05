const { BrowserWindow, screen, app } = require('electron');
const path = require('path');
const fs = require('fs');
const { isDev } = require('../config/index.cjs');

const getHologramConfigPath = () => {
  const userData = app?.getPath ? app.getPath('userData') : path.join(process.env.APPDATA || '.', 'NovaAppData');
  return path.join(userData, 'hologramBounds.json');
};

const loadHologramConfig = () => {
  try {
    const configPath = getHologramConfigPath();
    if (fs.existsSync(configPath)) {
      return JSON.parse(fs.readFileSync(configPath, 'utf8'));
    }
  } catch (e) {
    console.warn('[Nova Hologram] Failed to load hologram config:', e.message);
  }
  return {};
};

const saveHologramConfig = (data) => {
  try {
    const configPath = getHologramConfigPath();
    fs.mkdirSync(path.dirname(configPath), { recursive: true });
    fs.writeFileSync(configPath, JSON.stringify(data, null, 2), 'utf8');
  } catch (e) {
    console.warn('[Nova Hologram] Failed to save hologram config:', e.message);
  }
};

const createHologramWindow = (callbacks = {}) => {
  const config = loadHologramConfig();
  
  const defaultWidth = 420;
  const defaultHeight = 640;
  
  let bounds = config.bounds || { width: defaultWidth, height: defaultHeight };
  const alwaysOnTop = config.alwaysOnTop ?? true;

  // Multi-monitor verification: ensure hologram starts on an active monitor
  try {
    const displays = screen.getAllDisplays();
    const primary = screen.getPrimaryDisplay();
    let isVisible = false;

    if (bounds.x !== undefined && bounds.y !== undefined) {
      isVisible = displays.some(display => {
        const { x, y, width, height } = display.bounds;
        return (
          bounds.x >= x - 30 &&
          bounds.y >= y - 30 &&
          bounds.x < x + width &&
          bounds.y < y + height
        );
      });
    }

    if (!isVisible) {
      // Default to lower-right corner of primary monitor
      const { x: pX, y: pY, width: pW, height: pH } = primary.workArea;
      bounds.width = defaultWidth;
      bounds.height = defaultHeight;
      bounds.x = pX + pW - defaultWidth - 30;
      bounds.y = pY + pH - defaultHeight - 30;
      console.log(`[Nova Hologram] Positioned hologram on primary monitor at (${bounds.x}, ${bounds.y})`);
    }
  } catch (err) {
    console.warn('[Nova Hologram] Monitor validation error:', err.message);
  }

  const hologramWindow = new BrowserWindow({
    width: bounds.width,
    height: bounds.height,
    x: bounds.x,
    y: bounds.y,
    minWidth: 280,
    minHeight: 420,
    maxWidth: 900,
    maxHeight: 1400,
    transparent: true,
    frame: false,
    hasShadow: false,
    resizable: true,
    alwaysOnTop: alwaysOnTop,
    skipTaskbar: true,
    show: false, // Starts strictly HIDDEN until user explicitly clicks Show Nova
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'index.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false
    }
  });

  // Lock aspect ratio to prevent avatar distortion during resize
  try {
    hologramWindow.setAspectRatio(defaultWidth / defaultHeight);
  } catch (_) {}

  // Bounds persistence
  const persistBounds = () => {
    if (hologramWindow && !hologramWindow.isDestroyed()) {
      saveHologramConfig({
        bounds: hologramWindow.getBounds(),
        alwaysOnTop: hologramWindow.isAlwaysOnTop()
      });
    }
  };
  hologramWindow.on('moved', persistBounds);
  hologramWindow.on('resized', persistBounds);

  // Crash isolation: if renderer crashes, notify main process without affecting Nova Core
  hologramWindow.webContents.on('render-process-gone', (event, details) => {
    console.error(`[Nova Hologram] Renderer process crashed: ${details.reason} (exitCode: ${details.exitCode})`);
    callbacks.onCrash?.(details);
  });

  hologramWindow.on('closed', () => {
    callbacks.onClosed?.();
  });

  // Load dedicated hologram mode (?mode=hologram)
  if (isDev) {
    hologramWindow.loadURL('http://localhost:5173/?mode=hologram');
  } else {
    hologramWindow.loadFile(path.join(__dirname, '..', '..', 'dist', 'index.html'), {
      query: { mode: 'hologram' }
    });
  }

  return hologramWindow;
};

module.exports = {
  createHologramWindow,
  loadHologramConfig,
  saveHologramConfig
};
