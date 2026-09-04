const { app, BrowserWindow, Tray, Menu, globalShortcut, protocol, net, powerMonitor } = require('electron');
const path = require('path');
const { startPythonBackend, stopPythonBackend, waitForBackendReady } = require('../services/python_backend.cjs');
const { createMainWindow } = require('../window/index.cjs');
const { registerIpcHandlers } = require('../ipc/index.cjs');

// Register custom protocol for local asset loading
protocol.registerSchemesAsPrivileged([
  { scheme: 'nova', privileges: { secure: true, standard: true, supportFetchAPI: true, corsEnabled: true, stream: true } }
]);

// Single Instance Lock
const gotTheLock = app.requestSingleInstanceLock();

if (!gotTheLock) {
  console.log('[Nova] Second instance detected. Quitting.');
  app.quit();
} else {
  let mainWindow = null;
  let tray = null;

  app.on('second-instance', (event, commandLine, workingDirectory) => {
    // Focus the existing window
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    console.log('[Nova] Starting application...');

    // Pass UserData to backend
    process.env.NOVA_USER_DATA = app.getPath('userData');

    // Register nova:// handler — serves static assets including nova.vrm
    // In dev: serves from public/ directory
    // In prod: serves from app.asar.unpacked/ (asarUnpack extracts large binaries to disk)
    //          with fallback to the ASAR-embedded dist/ path
    protocol.handle('nova', async (request) => {
      const { pathToFileURL } = require('url');
      const fs = require('fs');
      const url = request.url.replace(/^nova:\/\//, '').replace(/^\/+/, '').split('?')[0];
      const { isDev } = require('../config/index.cjs');

      if (isDev) {
        const devPath = path.join(__dirname, '..', '..', 'public', url);
        return net.fetch(pathToFileURL(devPath).toString());
      }

      // Production: check app.asar.unpacked first (dist or public)
      const unpackedDist = path.join(process.resourcesPath, 'app.asar.unpacked', 'dist', url);
      if (fs.existsSync(unpackedDist)) {
        return net.fetch(pathToFileURL(unpackedDist).toString());
      }
      const unpackedPublic = path.join(process.resourcesPath, 'app.asar.unpacked', 'public', url);
      if (fs.existsSync(unpackedPublic)) {
        return net.fetch(pathToFileURL(unpackedPublic).toString());
      }

      // Fallback: inside ASAR
      const asarPath = path.join(__dirname, '..', '..', 'dist', url);
      return net.fetch(pathToFileURL(asarPath).toString());
    });
    
    // Enable speech and media capabilities
    app.commandLine.appendSwitch('enable-speech-dispatcher');

    // Grant media / microphone permissions in packaged Electron
    const { session } = require('electron');
    session.defaultSession.setPermissionCheckHandler((webContents, permission) => {
      if (permission === 'media' || permission === 'audio-capture') return true;
      return true;
    });
    session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
      if (permission === 'media' || permission === 'audio-capture') return callback(true);
      return callback(true);
    });

    // 1. Start backend sidecar
    startPythonBackend();

    // 2. Wait for Health Check
    const isReady = await waitForBackendReady();
    if (!isReady) {
      console.error('[Nova] CRITICAL ERROR: Core services failed health check. UI may not function correctly.');
    }

    // 3. Create Main Window
    mainWindow = createMainWindow();

    // Forward renderer console logs to terminal for diagnostic tracking
    mainWindow.webContents.on('console-message', (event, level, message) => {
      console.log(`[Renderer] ${message}`);
    });

    // 4. Register IPC Handlers
    registerIpcHandlers(mainWindow);

    // Forward system resume events (Windows sleep/wake recovery)
    powerMonitor.on('resume', () => {
      console.log('[Nova] Windows resumed from sleep — notifying renderer');
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send('system-resume');
      }
    });

    // 5. Setup Tray
    const { nativeImage } = require('electron');
    const iconPath = path.join(__dirname, '..', '..', 'public', 'favicon.svg');
    let trayIcon = nativeImage.createFromPath(iconPath);
    if (trayIcon.isEmpty()) {
      trayIcon = nativeImage.createEmpty();
    }
    tray = new Tray(trayIcon);
    let isFloating = false;
    let isVoicePaused = false;
    
    const buildContextMenu = () => {
      const isVisible = mainWindow && !mainWindow.isDestroyed() && mainWindow.getOpacity() === 1;
      const isTop = mainWindow && !mainWindow.isDestroyed() && mainWindow.isAlwaysOnTop();
      const loginSettings = app.getLoginItemSettings();
      const autoStart = loginSettings.openAtLogin;

      return Menu.buildFromTemplate([
        {
          label: isVisible ? 'Hide Nova' : 'Show Nova',
          click: () => {
            if (mainWindow && !mainWindow.isDestroyed()) {
              if (isVisible) {
                mainWindow.setOpacity(0);
                mainWindow.setIgnoreMouseEvents(true, { forward: true });
                mainWindow.webContents.send('window-hidden');
              } else {
                mainWindow.setOpacity(1);
                // If not in floating mode, we might need to restore pointer events
                // But React handles pointer events on its side via IPC or Hover anyway,
                // so we can just restore basic access and let React sync.
                mainWindow.setIgnoreMouseEvents(false);
                mainWindow.webContents.send('window-shown');
                mainWindow.focus();
              }
              tray.setContextMenu(buildContextMenu());
            }
          }
        },
        { type: 'separator' },
        {
          label: 'Start with Windows',
          type: 'checkbox',
          checked: autoStart,
          click: (item) => {
            app.setLoginItemSettings({
              openAtLogin: item.checked,
              path: app.getPath('exe')
            });
            tray.setContextMenu(buildContextMenu());
          }
        },
        { type: 'separator' },
        {
          label: 'Pause Voice',
          type: 'checkbox',
          checked: isVoicePaused,
          click: (item) => {
            isVoicePaused = item.checked;
            if (mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.webContents.send(isVoicePaused ? 'pause-voice' : 'resume-voice');
            }
          }
        },
        {
          label: 'Floating Hologram Mode',
          type: 'checkbox',
          checked: isFloating,
          click: (item) => {
            isFloating = item.checked;
            if (mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.webContents.send('set-floating-mode', isFloating);
            }
          }
        },
        {
          label: 'Always on Top',
          type: 'checkbox',
          checked: isTop,
          click: (item) => {
            if (mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.setAlwaysOnTop(item.checked);
              tray.setContextMenu(buildContextMenu());
            }
          }
        },
        { type: 'separator' },
        { label: 'Quit Nova', click: () => { 
            global.isQuitting = true;
            app.quit(); 
          } 
        }
      ]);
    };
    
    tray.setToolTip('Nova AI Desktop Shell');
    tray.setContextMenu(buildContextMenu());

    // Register Global Hotkey
    globalShortcut.register('CommandOrControl+Shift+N', () => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        if (mainWindow.getOpacity() === 0) {
          mainWindow.setOpacity(1);
          mainWindow.setIgnoreMouseEvents(false);
          mainWindow.webContents.send('window-shown');
          mainWindow.focus();
        } else {
          mainWindow.setOpacity(0);
          mainWindow.setIgnoreMouseEvents(true, { forward: true });
          mainWindow.webContents.send('window-hidden');
        }
        tray.setContextMenu(buildContextMenu());
      }
    });

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        mainWindow = createMainWindow();
        registerIpcHandlers(mainWindow);
      }
    });
  });

  // Cleanup on exit
  app.on('before-quit', () => {
    global.isQuitting = true;
    console.log('[Nova] Preparing to quit — terminating child services...');
    stopPythonBackend();
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });

  app.on('will-quit', () => {
    console.log('[Nova] Cleaning up services...');
    globalShortcut.unregisterAll();
    if (tray && !tray.isDestroyed()) {
      try { tray.destroy(); } catch (_) {}
      tray = null;
    }
    stopPythonBackend();
  });
}
