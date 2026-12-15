const { BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');
const { isDev } = require('../config/index.cjs');

const CONFIG_PATH = path.join(require('electron').app.getPath('userData'), 'windowBounds.json');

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
  
  let bounds = config.windowBounds || { width: defaultWidth, height: defaultHeight };
  const alwaysOnTop = config.alwaysOnTop ?? false;

  // Multi-monitor bounds validation: ensure window is visible on an active display
  try {
    if (bounds.x !== undefined && bounds.y !== undefined) {
      const displays = screen.getAllDisplays();
      const isVisibleOnAnyDisplay = displays.some(display => {
        const { x, y, width, height } = display.bounds;
        return (
          bounds.x >= x - 20 &&
          bounds.y >= y - 20 &&
          bounds.x < x + width &&
          bounds.y < y + height
        );
      });
      
      if (!isVisibleOnAnyDisplay) {
        console.log('[Nova] Saved window coordinates are off-screen or monitor disconnected. Centering on primary display.');
        const primary = screen.getPrimaryDisplay();
        const { width: pWidth, height: pHeight, x: pX, y: pY } = primary.workArea;
        bounds.x = pX + Math.round((pWidth - bounds.width) / 2);
        bounds.y = pY + Math.round((pHeight - bounds.height) / 2);
      }
    }
  } catch (err) {
    console.warn('[Nova] Multi-monitor validation error:', err.message);
  }

  const mainWindow = new BrowserWindow({
    width: bounds.width,
    height: bounds.height,
    x: bounds.x,
    y: bounds.y,
    minWidth: 640,
    minHeight: 450,
    resizable: true,
    minimizable: true,
    maximizable: true,
    closable: true,
    transparent: true,
    frame: false,
    hasShadow: true,
    alwaysOnTop: alwaysOnTop,
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'index.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: true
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
  mainWindow.on('maximize', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('window:maximized', true);
  });
  mainWindow.on('unmaximize', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('window:maximized', false);
  });

  // Close Lifecycle:
  // Window Close [X] triggers authoritative full shutdown (Terminates all Nova processes)
  mainWindow.on('close', (event) => {
    if (!global.isQuitting) {
      event.preventDefault();
      console.log('[Nova] Window [X] closed — executing authoritative full shutdown');
      mainWindow.removeAllListeners('close');
      const { app } = require('electron');
      setImmediate(() => {
        if (app.__requestFullShutdown) {
          app.__requestFullShutdown('WINDOW_CLOSE_BTN');
        } else {
          global.isQuitting = true;
          app.quit();
        }
      });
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

