const { app, BrowserWindow, Tray, Menu, globalShortcut, protocol, net, powerMonitor } = require('electron');
const path = require('path');
const { startPythonBackend, stopPythonBackend, waitForBackendReady } = require('../services/python_backend.cjs');
const { createMainWindow } = require('../window/index.cjs');
const { createHologramWindow } = require('../window/hologram.cjs');
const { createWakeBackgroundWindow, destroyWakeBackgroundWindow, disableWake, enableWake } = require('../window/wake_background.cjs');
const { createWakeOverlayWindow, destroyWakeOverlayWindow } = require('../window/wake_overlay.cjs');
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
  let isShuttingDown = false;

  const requestFullShutdown = (reason = 'USER_EXIT') => {
    if (isShuttingDown) return;
    isShuttingDown = true;
    global.isQuitting = true;
    console.log(`[Nova Shutdown] Authoritative full shutdown initiated. Reason: ${reason}`);

    // 1. Notify all renderer windows to immediately stop live voice, microphone capture, and pending operations
    try {
      BrowserWindow.getAllWindows().forEach((win) => {
        if (!win.isDestroyed()) {
          win.webContents.send('stop-live-voice');
          win.webContents.send('pause-voice');
          win.webContents.send('app-quitting');
        }
      });
    } catch (e) {
      console.warn('[Nova Shutdown] Error notifying renderers:', e.message);
    }

    // 2. Unregister all global shortcuts
    try {
      globalShortcut.unregisterAll();
    } catch (e) {
      console.warn('[Nova Shutdown] Error unregistering shortcuts:', e.message);
    }

    // 3. Destroy Wake Windows (background + overlay) — prevents zombie mic listeners
    try {
      destroyWakeBackgroundWindow();
      console.log('[Nova Shutdown] Wake background window destroyed');
    } catch (e) {
      console.warn('[Nova Shutdown] Error destroying wake background:', e.message);
    }
    try {
      destroyWakeOverlayWindow();
      console.log('[Nova Shutdown] Wake overlay window destroyed');
    } catch (e) {
      console.warn('[Nova Shutdown] Error destroying wake overlay:', e.message);
    }

    // 4. Destroy Tray icon immediately to prevent ghost tray icon
    try {
      if (tray && !tray.isDestroyed()) {
        tray.destroy();
        tray = null;
      }
    } catch (e) {
      console.warn('[Nova Shutdown] Error destroying tray:', e.message);
    }

    // 5. Terminate Python backend sidecar process tree cleanly (nova_core.exe / python.exe)
    try {
      stopPythonBackend();
    } catch (e) {
      console.warn('[Nova Shutdown] Error stopping python backend:', e.message);
    }

    // 6. Destroy Hologram auxiliary window and all other browser windows
    try {
      if (app.__novaHologram) {
        const hw = app.__novaHologram.getWindow();
        if (hw && !hw.isDestroyed()) {
          hw.removeAllListeners('close');
          hw.destroy();
        }
      }
    } catch (e) {
      console.warn('[Nova Shutdown] Error destroying hologram window:', e.message);
    }

    try {
      BrowserWindow.getAllWindows().forEach((win) => {
        if (!win.isDestroyed()) {
          win.removeAllListeners('close');
          win.destroy();
        }
      });
      mainWindow = null;
    } catch (e) {
      console.warn('[Nova Shutdown] Error destroying main/other windows:', e.message);
    }

    // 7. Release single instance lock explicitly so immediate restarts never report "already running"
    try {
      app.releaseSingleInstanceLock();
    } catch (e) {
      console.warn('[Nova Shutdown] Error releasing single instance lock:', e.message);
    }

    // 8. Complete Electron termination
    try {
      app.quit();
    } catch (_) {}

    // 9. Controlled bounded fallback: guarantee process tree exits within 300ms
    setTimeout(() => {
      try {
        app.exit(0);
      } catch (_) {
        process.exit(0);
      }
    }, 300);
  };


  app.__requestFullShutdown = requestFullShutdown;

  app.on('second-instance', (event, commandLine, workingDirectory) => {
    console.log('[Nova] Second instance activation received with args:', commandLine);
    const hasCloseArg = commandLine.some(arg => /--close|-q|--exit/i.test(arg));
    if (hasCloseArg) {
      console.log('[Nova] Second instance requested close/exit via CLI.');
      requestFullShutdown('CLI_SECOND_INSTANCE_CLOSE');
      return;
    }

    const hasTestOverlayArg = commandLine.some(arg => /--test-overlay|-to/i.test(arg));
    if (hasTestOverlayArg) {
      console.log('[MANUAL_VISUAL_TEST] Second instance requested --test-overlay — showing overlay');
      const { showWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
      showWakeOverlay();
      setTimeout(() => {
        sendToOverlay('overlay:setState', {
          state: 'LISTENING',
          sessionId: `MANUAL_TEST_${Date.now()}`,
          wakePhrase: 'Manual Test',
          rawText: 'Manual Visual Test',
        });
      }, 60);
      return;
    }

    if (mainWindow && !mainWindow.isDestroyed()) {
      const hasChatArg = commandLine.some(arg => arg === '--open-chat' || arg === '-c');
      const hasLiveArg = commandLine.some(arg => arg === '--start-live' || arg === '-l');
      const hasWakeArg = commandLine.some(arg => arg === '--wake' || arg === '-w');

      if (hasChatArg) {
        mainWindow.setOpacity(1);
        mainWindow.setIgnoreMouseEvents(false);
        mainWindow.webContents.send('window-shown');
        mainWindow.webContents.send('open-chat');
        if (mainWindow.isMinimized()) mainWindow.restore();
        mainWindow.focus();
      } else if (hasLiveArg) {
        mainWindow.webContents.send('start-live-voice');
      } else if (hasWakeArg) {
        mainWindow.webContents.send('trigger-wake');
      } else {
        // Standard activation: restore and focus existing window without duplicate process
        mainWindow.setOpacity(1);
        mainWindow.setIgnoreMouseEvents(false);
        mainWindow.webContents.send('window-shown');
        if (mainWindow.isMinimized()) mainWindow.restore();
        mainWindow.focus();
      }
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

    // 1. Start backend sidecar (async — wake can start before it's ready)
    startPythonBackend();

    // 2. Create Wake Background Window (hidden 1×1 — BEFORE main window)
    //    The wake engine starts immediately without waiting for backend.
    //    Backend-dependent features activate when backend becomes ready.
    const wakeBackground = createWakeBackgroundWindow({
      onCrash: (details) => {
        console.error('[Nova] Wake background window crashed:', details.reason, '— attempting recovery');
        // Don't restart automatically if crash loops — will be reinit on next wake if needed
      },
      onReady: () => {
        console.log('[Nova] Wake background runtime confirmed ready');
      },
    });
    console.log('[Nova] Wake background window created (hidden, 1x1px)');

    // 3. Create Wake Overlay Window (compact, transparent, starts hidden)
    createWakeOverlayWindow({
      onCrash: (details) => {
        console.warn('[Nova] Wake overlay renderer crashed:', details.reason, '— audio/task system unaffected');
      },
      onClosed: () => {
        console.log('[Nova] Wake overlay window closed');
      },
    });
    console.log('[Nova] Wake overlay window created (hidden, ready for first wake)');

    // Direct developer test on launch: --test-overlay or TEST_OVERLAY=true
    const hasInitialTestOverlay = process.argv.some(arg => /--test-overlay|-to/i.test(arg)) || process.env.TEST_OVERLAY === 'true';
    if (hasInitialTestOverlay) {
      console.log('[MANUAL_VISUAL_TEST] Initial startup requested --test-overlay — triggering SHOW_NOVA_WAKE_OVERLAY in 1200ms');
      setTimeout(() => {
        const { showWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
        showWakeOverlay();
        setTimeout(() => {
          sendToOverlay('overlay:setState', {
            state: 'LISTENING',
            sessionId: `MANUAL_TEST_${Date.now()}`,
            wakePhrase: 'Manual Test',
            rawText: 'Nova Assistant Online (Test Mode)',
          });
        }, 80);
      }, 1200);
    }

    // 3b. Health check runs async — wake already listening
    waitForBackendReady().then((isReady) => {
      if (!isReady) {
        console.error('[Nova] CRITICAL: Backend health check failed. Voice commands requiring AI will be degraded.');
      } else {
        console.log('[Nova] Backend ready — full capabilities available');
      }
    });

    // ── Lazy Main Window Factory ─────────────────────────────────────
    // The main window (full Nova UI) is NOT shown at startup.
    // It's created/shown only when the user explicitly requests it,
    // e.g. via "Nova software kholo" or tray "Open Nova".
    const openMainWindow = () => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        // Already created — just show it
        mainWindow.setOpacity(1);
        mainWindow.setIgnoreMouseEvents(false);
        mainWindow.webContents.send('window-shown');
        if (mainWindow.isMinimized()) mainWindow.restore();
        mainWindow.focus();
        updateTray();
        return;
      }

      // Lazy creation of main window
      console.log('[Nova] Lazily creating main window on user request');
      mainWindow = createMainWindow();

      mainWindow.webContents.on('console-message', (event, level, message) => {
        console.log(`[Renderer] ${message}`);
      });

      // Sync hologram state when main window is created late
      mainWindow.webContents.on('did-finish-load', () => {
        if (hologramVisible && mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('hologram:stateChanged', hologramVisible);
        }
      });
    };

    // Expose lazy main window opener globally for IPC handler
    app.__novaOpenMainWindow = openMainWindow;

    // 3b. Setup Authoritative Hologram Presentation Manager
    let hologramWindow = null;
    let hologramVisible = false;
    let isHologramToggling = false;

    const notifyHologramState = (visible) => {
      hologramVisible = visible;
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send('hologram:stateChanged', visible);
      }
      if (tray && !tray.isDestroyed()) {
        tray.setContextMenu(buildContextMenu());
      }
    };

    const getOrCreateHologramWindow = () => {
      if (hologramWindow && !hologramWindow.isDestroyed()) {
        return hologramWindow;
      }
      hologramWindow = createHologramWindow({
        onCrash: (details) => {
          console.warn('[Nova] Hologram renderer process crashed (isolated from Nova Core):', details);
          hologramWindow = null;
          notifyHologramState(false);
        },
        onClosed: () => {
          console.log('[Nova] Hologram window closed');
          hologramWindow = null;
          notifyHologramState(false);
        }
      });
      return hologramWindow;
    };

    const hologramManager = {
      getState: () => ({
        visible: hologramVisible && hologramWindow && !hologramWindow.isDestroyed() && hologramWindow.isVisible()
      }),
      show: async () => {
        if (isHologramToggling) return hologramVisible;
        isHologramToggling = true;
        try {
          const hw = getOrCreateHologramWindow();
          hw.show();
          notifyHologramState(true);
          try {
            hw.webContents.send('hologram:visibilityChanged', true);
          } catch (_) {}
          return true;
        } catch (err) {
          console.error('[Nova] Failed to show hologram:', err);
          notifyHologramState(false);
          return false;
        } finally {
          isHologramToggling = false;
        }
      },
      hide: async () => {
        if (isHologramToggling) return hologramVisible;
        isHologramToggling = true;
        try {
          if (hologramWindow && !hologramWindow.isDestroyed()) {
            try {
              hologramWindow.webContents.send('hologram:visibilityChanged', false);
            } catch (_) {}
            hologramWindow.hide();
          }
          notifyHologramState(false);
          return true;
        } catch (err) {
          console.error('[Nova] Failed to hide hologram:', err);
          return false;
        } finally {
          isHologramToggling = false;
        }
      },
      toggle: async () => {
        if (isHologramToggling) return hologramVisible;
        if (hologramVisible && hologramWindow && !hologramWindow.isDestroyed() && hologramWindow.isVisible()) {
          const ok = await hologramManager.hide();
          return !ok;
        } else {
          return await hologramManager.show();
        }
      },
      setAlwaysOnTop: (flag) => {
        if (hologramWindow && !hologramWindow.isDestroyed()) {
          hologramWindow.setAlwaysOnTop(flag);
        }
      },
      getWindow: () => {
        return (hologramWindow && !hologramWindow.isDestroyed()) ? hologramWindow : null;
      }
    };

    app.__novaHologram = hologramManager;

    // 4. Register IPC Handlers (pass null — main window is lazy now)
    registerIpcHandlers(mainWindow);

    // Forward system resume events (Windows sleep/wake recovery)
    powerMonitor.on('resume', () => {
      console.log('[Nova] Windows resumed from sleep — notifying renderers');
      // Notify main window if it exists
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send('system-resume');
      }
      // Always notify wake background to resume listening
      const { sendToWakeBackground } = require('../window/wake_background.cjs');
      sendToWakeBackground('wake:enable', {});
    });

    // 5. Setup Tray with Real-Time Authoritative State
    const { nativeImage } = require('electron');
    const iconPath = path.join(__dirname, '..', '..', 'public', 'favicon.svg');
    let trayIcon = nativeImage.createFromPath(iconPath);
    if (trayIcon.isEmpty()) {
      trayIcon = nativeImage.createEmpty();
    }
    tray = new Tray(trayIcon);
    let isFloating = false;
    let isVoicePaused = false;
    let runtimeState = {
      statusLabel: 'Ready',
      isLive: false,
      isSpeaking: false,
      isRecording: false,
      taskState: 'READY'
    };

    const updateTray = (stateData) => {
      if (stateData) {
        if (stateData.voiceState) {
          switch (stateData.voiceState) {
            case 'LIVE_LISTENING':
            case 'LIVE_USER_SPEAKING':
            case 'LIVE_WAITING_FOR_SILENCE':
              runtimeState.statusLabel = 'Listening';
              break;
            case 'LIVE_PROCESSING':
              runtimeState.statusLabel = 'Processing';
              break;
            case 'LIVE_NOVA_SPEAKING':
              runtimeState.statusLabel = 'Speaking';
              break;
            case 'LIVE_ERROR':
              runtimeState.statusLabel = 'Error';
              break;
            case 'LIVE_STOPPING':
            case 'LIVE_OFF':
              runtimeState.statusLabel = isVoicePaused ? 'Paused' : 'Ready';
              break;
            default:
              runtimeState.statusLabel = 'Ready';
          }
        }
        if (stateData.isLive !== undefined) runtimeState.isLive = stateData.isLive;
        if (stateData.isSpeaking !== undefined) runtimeState.isSpeaking = stateData.isSpeaking;
        if (stateData.isRecording !== undefined) runtimeState.isRecording = stateData.isRecording;
        if (stateData.taskState) {
          runtimeState.taskState = stateData.taskState;
          if (stateData.taskState === 'WORKING') runtimeState.statusLabel = 'Working';
        }
      }

      if (tray && !tray.isDestroyed()) {
        tray.setToolTip(`Nova — ${runtimeState.statusLabel}`);
        tray.setContextMenu(buildContextMenu());
      }
    };
    app.__novaUpdateTray = updateTray;

    let isWakeEnabled = true;  // tracks wake enable state for tray display

    const buildContextMenu = () => {
      const isMainWindowOpen = mainWindow && !mainWindow.isDestroyed();
      const isVisible = isMainWindowOpen && mainWindow.getOpacity() === 1;
      const isTop = isMainWindowOpen && mainWindow.isAlwaysOnTop();
      const loginSettings = app.getLoginItemSettings();
      const autoStart = loginSettings.openAtLogin;

      return Menu.buildFromTemplate([
        {
          label: `Nova — ${runtimeState.statusLabel}`,
          enabled: false
        },
        { type: 'separator' },
        {
          // Open Nova UI (lazy window creation if needed)
          label: 'Open Nova',
          click: () => {
            openMainWindow();
          }
        },
        {
          label: isVisible ? 'Hide Nova' : 'Show Nova',
          enabled: isMainWindowOpen,
          click: () => {
            if (!isMainWindowOpen) { openMainWindow(); return; }
            if (isVisible) {
              mainWindow.setOpacity(0);
              mainWindow.setIgnoreMouseEvents(true, { forward: true });
              mainWindow.webContents.send('window-hidden');
            } else {
              mainWindow.setOpacity(1);
              mainWindow.setIgnoreMouseEvents(false);
              mainWindow.webContents.send('window-shown');
              mainWindow.focus();
            }
            updateTray();
          }
        },
        {
          label: 'Open Chat',
          click: () => {
            openMainWindow();
            // After window is ready, open chat
            if (mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.setOpacity(1);
              mainWindow.setIgnoreMouseEvents(false);
              setTimeout(() => {
                if (mainWindow && !mainWindow.isDestroyed()) {
                  mainWindow.webContents.send('window-shown');
                  mainWindow.webContents.send('open-chat');
                  mainWindow.focus();
                }
              }, 300);
              updateTray();
            }
          }
        },
        { type: 'separator' },
        {
          // Wake Word toggle — enables/disables wake detection without full restart
          label: isWakeEnabled ? '🎤 Wake Detection: ON' : '🔇 Wake Detection: OFF',
          type: 'checkbox',
          checked: isWakeEnabled,
          click: (item) => {
            isWakeEnabled = item.checked;
            if (isWakeEnabled) {
              enableWake();
              runtimeState.statusLabel = 'Ready';
            } else {
              disableWake();
              runtimeState.statusLabel = 'Wake Disabled';
            }
            updateTray();
          }
        },
        { type: 'separator' },
        {
          label: hologramVisible ? 'Hide Nova Hologram' : 'Show Nova Hologram',
          click: async () => {
            await hologramManager.toggle();
          }
        },
        {
          label: '⚡ Test Nova Wake Visual (Ctrl+Shift+O)',
          click: () => {
            console.log('[MANUAL_VISUAL_TEST] Tray test clicked — showing overlay');
            const { showWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
            showWakeOverlay();
            setTimeout(() => {
              sendToOverlay('overlay:setState', {
                state: 'LISTENING',
                sessionId: `MANUAL_TEST_${Date.now()}`,
                wakePhrase: 'Manual Test',
                rawText: 'Manual Visual Test',
              });
            }, 60);
          }
        },
        { type: 'separator' },
        {
          label: 'Always on Top',
          type: 'checkbox',
          checked: isTop,
          enabled: isMainWindowOpen,
          click: (item) => {
            if (mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.setAlwaysOnTop(item.checked);
              updateTray();
            }
          }
        },
        {
          label: 'Start with Windows',
          type: 'checkbox',
          checked: autoStart,
          click: (item) => {
            app.setLoginItemSettings({
              openAtLogin: item.checked,
              path: app.getPath('exe')
            });
            updateTray();
          }
        },
        { type: 'separator' },
        {
          label: 'Exit Nova',
          click: () => {
            requestFullShutdown('TRAY_EXIT');
          }
        }
      ]);
    };
    
    tray.setToolTip('Nova — Ready');
    tray.setContextMenu(buildContextMenu());

    // Register Global Hotkeys
    // 1. Toggle Show / Hide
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
        updateTray();
      }
    });

    // 2. Toggle Live Voice Mode
    globalShortcut.register('CommandOrControl+Shift+V', () => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send(runtimeState.isLive ? 'stop-live-voice' : 'start-live-voice');
      }
    });

    // 3. Manual Wake Visual Test (Ctrl+Shift+O) — SHOW_NOVA_WAKE_OVERLAY
    globalShortcut.register('CommandOrControl+Shift+O', () => {
      console.log('[MANUAL_VISUAL_TEST] Shortcut Ctrl+Shift+O pressed — showing overlay');
      const { showWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
      showWakeOverlay();
      setTimeout(() => {
        sendToOverlay('overlay:setState', {
          state: 'LISTENING',
          sessionId: `MANUAL_TEST_${Date.now()}`,
          wakePhrase: 'Manual Test',
          rawText: 'Manual Visual Test',
        });
      }, 60);
    });

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        mainWindow = createMainWindow();
        registerIpcHandlers(mainWindow);
      }
    });
  });

  // Cleanup on exit
  app.on('before-quit', (e) => {
    if (!isShuttingDown) {
      requestFullShutdown('ELECTRON_BEFORE_QUIT');
    }
  });

  app.on('window-all-closed', () => {
    requestFullShutdown('WINDOW_ALL_CLOSED');
  });

  app.on('will-quit', () => {
    if (!isShuttingDown) {
      requestFullShutdown('ELECTRON_WILL_QUIT');
    }
  });
}

