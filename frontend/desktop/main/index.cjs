const { app, BrowserWindow, Tray, Menu, globalShortcut, protocol, net, powerMonitor } = require('electron');
const path = require('path');
const { startPythonBackend, stopPythonBackend, waitForBackendReady } = require('../services/python_backend.cjs');
const { createMainWindow } = require('../window/index.cjs');
const { createHologramWindow } = require('../window/hologram.cjs');
const { createWakeBackgroundWindow, destroyWakeBackgroundWindow, disableWake, enableWake, resetWakeToStandby } = require('../window/wake_background.cjs');
const { createWakeOverlayWindow, destroyWakeOverlayWindow, hideWakeOverlay } = require('../window/wake_overlay.cjs');
const {createWakeVisibility,mainIsVisible} = require('../services/wake_visibility.cjs');
const { registerIpcHandlers } = require('../ipc/index.cjs');



// Register custom protocol for local asset loading
protocol.registerSchemesAsPrivileged([
  { scheme: 'nova', privileges: { secure: true, standard: true, supportFetchAPI: true, corsEnabled: true, stream: true } }
]);

// Keep the previous installation's Chromium profile untouched.
if (app.isPackaged) {
  const runtime = path.join(app.getPath('appData'),'NovaAccounts','runtime');
  require('node:fs').mkdirSync(runtime,{recursive:true});
  app.setPath('userData',runtime);
  app.setPath('sessionData',runtime);
}
// Single Instance Lock
const isCloseFlag = process.argv.some(arg => /^(--close|-q|--exit)$/i.test(arg));
const gotTheLock = app.requestSingleInstanceLock();

if (!gotTheLock) {
  console.log('[Nova] Second instance detected. Quitting.');
  app.quit();
} else if (isCloseFlag) {
  console.log('[Nova] Close flag received with no active instance. Exiting cleanly.');
  app.releaseSingleInstanceLock();
  app.exit(0);
} else {
  let mainWindow = null;
  let active = null, activationTimer;
  let readyFinished = false;
  let pendingColdCommandLine = null;
  let coldStartWakeDeadline = 0;
  const activate = () => {
    if (!active?.microphone || !active?.background || activationTimer) {
      clearTimeout(activationTimer);
      activationTimer = null;
      app.__novaOpenMainWindow?.();
      return;
    }
    if (Date.now() <= coldStartWakeDeadline) {
      coldStartWakeDeadline = 0;
      clearTimeout(activationTimer);
      activationTimer = null;
      app.__novaOpenMainWindow?.();
      return;
    }
    activationTimer = setTimeout(() => {
      activationTimer = null;
      if (!mainIsVisible(mainWindow)) app.__novaWakeVisibility?.sync(true);
    }, 550);
  };
  app.on('web-contents-created', (_, wc) => {
    wc.setWindowOpenHandler(() => ({action:'deny'}));
    wc.on('will-navigate', event => event.preventDefault());
    wc.on('will-attach-webview', event => event.preventDefault());
  });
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

    // 8. Complete Electron termination — let app.once('quit') update handlers run before bounded exit fallback
    let quitDispatched = false;
    try {
      app.once('quit', () => { quitDispatched = true; });
      app.quit();
    } catch (_) {}

    // 9. Controlled bounded fallback: guarantee process tree exits even if quit stalls
    const exitTimer = setTimeout(() => {
      if (quitDispatched) return;
      try {
        app.exit(0);
      } catch (_) {
        process.exit(0);
      }
    }, 1500);
    exitTimer.unref();
  };


  app.__requestFullShutdown = requestFullShutdown;

  const handleSecondInstance = (commandLine = []) => {
    console.log('[Nova] Second instance activation received with args:', commandLine);
    const hasCloseArg = commandLine.some(arg => /--close|-q|--exit/i.test(arg));
    if (hasCloseArg) {
      console.log('[Nova] Second instance requested close/exit via CLI.');
      requestFullShutdown('CLI_SECOND_INSTANCE_CLOSE');
      return;
    }

    if (!active || !commandLine.some(a => ['--open-chat','--start-live','--wake','--test-overlay','--show-wake-ui','-w','-c','-l'].includes(a))) return activate();
    const hasTestOverlayArg = commandLine.some(arg => /--test-overlay|-to|--show-wake-ui|SHOW_NOVA_WAKE_UI/i.test(arg));
    if (hasTestOverlayArg) {
      console.log('[MANUAL_VISUAL_TEST] Second instance requested SHOW_NOVA_WAKE_UI — showing overlay');
      const { showManualTestOverlay } = require('../window/wake_overlay.cjs');
      showManualTestOverlay();
      return;
    }

    // Startup is intentionally background-only. Explicit relaunch must create
    // the lazy main window too, not silently require one to exist already.
    if (!mainWindow || mainWindow.isDestroyed()) {
      app.__novaOpenMainWindow?.();
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      const hasChatArg = commandLine.some(arg => arg === '--open-chat' || arg === '-c');
      const hasLiveArg = commandLine.some(arg => arg === '--start-live' || arg === '-l');
      const hasWakeArg = commandLine.some(arg => arg === '--wake' || arg === '-w');

      if (hasChatArg) {
        app.__novaOpenMainWindow();
        mainWindow.webContents.send('open-chat');
      } else if (hasLiveArg) {
        mainWindow.webContents.send('start-live-voice');
      } else if (hasWakeArg) {
        mainWindow.webContents.send('trigger-wake');
      } else {
        // Standard activation: restore and focus existing window without duplicate process
        app.__novaOpenMainWindow();
      }
    }
  };

  app.on('second-instance', (event, commandLine) => {
    if (!readyFinished) {
      if (commandLine.some(arg => /--close|-q|--exit/i.test(arg))) {
        requestFullShutdown('CLI_SECOND_INSTANCE_CLOSE');
        return;
      }
      pendingColdCommandLine = commandLine;
      return;
    }
    handleSecondInstance(commandLine);
  });

  app.whenReady().then(async () => {
    console.log('[Nova] Starting application...');

    // Pass UserData to backend
    delete process.env.NOVA_USER_DATA;

    // Register nova:// handler — serves static assets including nova.vrm
    // In dev: serves from public/ directory
    // In prod: serves from app.asar.unpacked/ (asarUnpack extracts large binaries to disk)
    //          with fallback to the ASAR-embedded dist/ path
    protocol.handle('nova', async (request) => {
      const { pathToFileURL } = require('url');
      const fs = require('fs');
      const url = request.url.replace(/^nova:\/\//, '').replace(/^\/+/, '').split('?')[0];
      const { isDev } = require('../config/index.cjs');

      if (!/^[a-z0-9_./-]+$/i.test(url) || url.includes('..')) return new Response(null,{status:403});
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

    const { session, safeStorage, ipcMain } = require('electron');
    const fs = require('node:fs');
    const dir = path.join(app.getPath('appData'), 'NovaAccounts');
    const accounts = require('../services/accounts.cjs').createAccounts({dir,safeStorage});
    const ses = session.defaultSession;
    const local = require('../services/local_endpoint.cjs');
    await local.selectPort();
    ipcMain.on('nova:local-port', event => { event.returnValue = local.port(); });
    await ses.clearStorageData({storages:['localstorage','indexdb','serviceworkers','cachestorage','cookies']});
    const trusted = wc => {
      if (!wc || wc.isDestroyed()) return false;
      const url = wc.getURL();
      return url.startsWith('file:///') || (!app.isPackaged && url.startsWith('http://localhost:5173/'));
    };
    const allowed = (wc, key, types) => {
      if (!active || !trusted(wc)) return false;
      if (key === 'notifications') return active.notifications;
      if (key === 'audio-capture') return active.microphone;
      return key === 'media' && active.microphone && !types.includes('video');
    };
    ses.setPermissionCheckHandler((wc,key,origin,d) => allowed(wc,key,[d.mediaType]));
    ses.setPermissionRequestHandler((wc,key,cb,d) => cb(allowed(wc,key,d.mediaTypes || [])));
    ses.webRequest.onBeforeSendHeaders({urls:['http://127.0.0.1/*','ws://127.0.0.1/*','http://localhost/*','ws://localhost/*']}, (d,cb) => {
      const url = new URL(d.url);
      if (url.hostname !== '127.0.0.1' || url.port !== String(local.port())) {
        return cb({cancel: app.isPackaged});
      }
      if (!active || !trusted(d.webContents)) return cb({cancel:true});
      cb({requestHeaders:{...d.requestHeaders,'X-Nova-Session':process.env.NOVA_SESSION_TOKEN}});
    });
    const {
      isValidHistorySchema,
      loadEncryptedHistory,
      recoverHistoryFromSqlite,
      writeEncryptedJsonVerified,
    } = require('../services/history_recovery.cjs');
    let isWakeEnabled = false;
    const wakeVisibility = createWakeVisibility({
      main: () => mainWindow,
      enabled: () => Boolean(!isShuttingDown && isWakeEnabled && active?.microphone && active.background),
      pause: disableWake,
      resume: () => {
        if (require('../services/wake_lifecycle.cjs').wakeLifecycle.isSessionActive()) return;
        if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('stop-live-voice');
        resetWakeToStandby();
        enableWake();
      },
      hideOverlay: () => hideWakeOverlay(true),
      releaseCapture: () => app.__novaReleaseCapture?.(),
    });
    app.__novaWakeVisibility = wakeVisibility;
    const stopWorkspace = () => {
      mainWindow?.webContents.send('stop-live-voice');
      isWakeEnabled = false;
      wakeVisibility.sync(true);
      require('../services/wake_lifecycle.cjs').wakeLifecycle.clearWorkspace();
      require('../services/command_executor.cjs').resetVoiceSession();
      active = null;
      clearTimeout(activationTimer);
      activationTimer = null;
      destroyWakeBackgroundWindow();
      destroyWakeOverlayWindow();
      stopPythonBackend();
      delete process.env.NOVA_SESSION_TOKEN;
      delete process.env.NOVA_USER_DATA;
      global.novaConversationId = null;
    };
    const startWorkspace = user => {
      if (active || !user?.permissions) return;
      active = user.permissions;
      isWakeEnabled = Boolean(active.microphone && active.background);
      const home = path.join(dir,'profiles',user.id);
      fs.mkdirSync(home,{recursive:true});
      process.env.NOVA_USER_DATA = home;
      process.env.NOVA_SESSION_TOKEN = require('node:crypto').randomBytes(32).toString('hex');
      process.env.NOVA_PERMISSIONS = JSON.stringify(active);
      process.env.NOVA_WARM_VOICE = active.microphone && active.background ? '1' : '0';
      startPythonBackend();
      if (active.microphone && active.background) {
        // Start the wake listener only after explicit consent.
        //    The wake engine starts immediately without waiting for backend.
        //    Backend-dependent features activate when backend becomes ready.
        createWakeBackgroundWindow({
          onReady: () => wakeVisibility.sync(true),
          onCrash: (details) => {
            console.error('[Nova] Wake background window crashed:', details.reason, '— attempting recovery');
            app.__novaReleaseCapture?.();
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

        // Direct developer test on launch: --show-wake-ui, --test-overlay or TEST_OVERLAY=true
        const hasInitialTestOverlay = process.argv.some(arg => /--test-overlay|-to|--show-wake-ui|SHOW_NOVA_WAKE_UI/i.test(arg)) || process.env.TEST_OVERLAY === 'true';
        if (hasInitialTestOverlay) {
          console.log('[MANUAL_VISUAL_TEST] Initial startup requested SHOW_NOVA_WAKE_UI — triggering overlay');
          setTimeout(() => {
            const { showManualTestOverlay } = require('../window/wake_overlay.cjs');
            showManualTestOverlay();
          }, 500);
        }
      }
    // 3b. Health check runs async — wake already listening
    const sessionAtStart = process.env.NOVA_SESSION_TOKEN;
    waitForBackendReady().then((isReady) => {
      if (!active || process.env.NOVA_SESSION_TOKEN !== sessionAtStart) return;
      if (!isReady) {
        console.error('[Nova] CRITICAL: Backend health check failed. Voice commands requiring AI will be degraded.');
      } else {
        console.log('[Nova] Backend ready — full capabilities available');
        if (wakeVisibility.allowed()) wakeVisibility.sync(true);
      }
    });

    };
    global.novaTurn = turn => {
      if (active && mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('nova:turn',turn);
    };
    let sequence = Promise.resolve();
    async function handleAccount(action, data) {
      if (action === 'providersStatus' || action === 'providersSave') {
        throw Error('AI access is managed by Nova.');
      }
      if (['historyLoad','historySave','historyRecover','conversation'].includes(action)) {
        const user = await accounts.request('session');
        if (!active || !user) throw Error('Sign in first.');
        const profileDir = path.join(dir,'profiles',user.id);
        const file = path.join(profileDir,'history.bin');
        const dbPath = path.join(profileDir,'nova_memory.db');
        if (action === 'conversation') {
          if (!/^[A-Za-z0-9_-]{1,100}$/.test(data?.sessionId || '')) throw Error('Invalid conversation.');
          global.novaConversationId = data.sessionId;
          return true;
        }
        if (action === 'historyLoad') {
          return await loadEncryptedHistory({ file, dbPath, safeStorage });
        }
        if (action === 'historyRecover') {
          const recovered = recoverHistoryFromSqlite({ file, dbPath, backupDir: profileDir, safeStorage });
          return {
            recovered: true,
            sessionCount: recovered.sessionCount,
            messageCount: recovered.messageCount,
            data: recovered.data,
          };
        }
        const json = JSON.stringify(data);
        if (!isValidHistorySchema(data) || Buffer.byteLength(json)>16000000) throw Error('Check history size.');
        writeEncryptedJsonVerified(file, data, safeStorage);
        return true;
      }
      const result = await accounts.request(action,data);
      if (action === 'deleteAccount' && result?.deleted && result?.id) {
        const deletedProfileDir = path.join(dir, 'profiles', result.id);
        stopWorkspace();
        try { fs.rmSync(deletedProfileDir, { recursive: true, force: true }); } catch {}
        for (const win of BrowserWindow.getAllWindows()) if (win !== mainWindow) win.destroy();
        await ses.clearStorageData();
        await ses.clearCache();
        isWakeEnabled = false;
        updateTray();
        setTimeout(()=>mainWindow?.webContents.reload(),50);
      }
      if (action === 'logout') {
        if (active?.startup && app.isPackaged) app.setLoginItemSettings({openAtLogin:false,path:app.getPath('exe')});
        stopWorkspace();
        for (const win of BrowserWindow.getAllWindows()) if (win !== mainWindow) win.destroy();
        await ses.clearStorageData();
        await ses.clearCache();
        setTimeout(()=>mainWindow?.webContents.reload(),50);
      }
      if (action === 'permissions') {
        if (active) {
          const id = global.novaConversationId;
          stopWorkspace();
          global.novaConversationId = id;
          setTimeout(()=>mainWindow?.webContents.reload(),100);
        }
        if (app.isPackaged && app.getLoginItemSettings().openAtLogin !== result.permissions.startup) app.setLoginItemSettings({openAtLogin:result.permissions.startup,path:app.getPath('exe')});
      }
      if (['login','permissions','session'].includes(action)) startWorkspace(result);
      if (['logout','login','permissions','session'].includes(action)) {
        wakeVisibility.sync();
        updateTray();
      }
      return result;
    }
    ipcMain.handle('nova:local-repair', async event => {
      if (!active || event.sender !== mainWindow?.webContents || event.senderFrame !== event.sender.mainFrame || !trusted(event.sender)) throw Error('Access denied.');
      const session = process.env.NOVA_SESSION_TOKEN;
      const backend = require('../services/python_backend.cjs');
      const ready = await backend.checkHealth();
      if (!active || isShuttingDown || session !== process.env.NOVA_SESSION_TOKEN) return false;
      if (ready) return true;
      if (!backend.getSupervisorStatus().isRunning) await backend.startPythonBackend();
      return (await backend.waitForBackendReady()) && session === process.env.NOVA_SESSION_TOKEN;
    });
    ipcMain.handle('nova:device-check', async event => {
      if (!active || event.sender !== mainWindow?.webContents || event.senderFrame !== event.sender.mainFrame || !trusted(event.sender)) throw Error('Access denied.');
      let gateway = 'Unreachable';
      try {
        const r = await fetch('https://nova-ai-blond-pi.vercel.app/api/ai/chat', {
          signal: AbortSignal.timeout(6000), redirect: 'error',
        });
        const info = r.ok && await r.json();
        gateway = !info?.configured ? 'Service unavailable' : info.requiresDeviceApproval
          ? 'Device approval enabled' : info.requiresClientToken ? 'Service unavailable' : 'Configured';
      } catch {}
      return { gateway, version: app.getVersion(), wakeEnabled: isWakeEnabled,
        mic: require('electron').systemPreferences.getMediaAccessStatus('microphone') };
    });
    ipcMain.handle('nova:account',(event, action, data) => {
      if (isShuttingDown) {
        if (action === 'session') return null;
        throw Error('Application shutting down.');
      }
      if (active && event.sender === hologramWindow?.webContents && trusted(event.sender)) {
        if (action === 'session') return accounts.request('session');
      }
      if (event.sender !== mainWindow?.webContents || event.senderFrame !== event.sender.mainFrame || !trusted(event.sender)) throw Error('Access denied.');
      const result = sequence.then(()=>handleAccount(action,data));
      sequence = result.catch(()=>{});
      return result;
    });
    // Reuse one main window across sign-in and account switches.
    const openMainWindow = () => {
      coldStartWakeDeadline = 0;
      if (mainWindow && !mainWindow.isDestroyed()) {
        // Already created — just show it
        mainWindow.setOpacity(1);
        mainWindow.setIgnoreMouseEvents(false);
        mainWindow.webContents.send('window-shown');
        if (mainWindow.isMinimized()) mainWindow.restore();
        if (!mainWindow.isVisible()) mainWindow.show();
        wakeVisibility.sync();
        mainWindow.focus();
        updateTray();
        return;
      }

      // Lazy creation of main window
      console.log('[Nova] Lazily creating main window on user request');
      mainWindow = createMainWindow();
      wakeVisibility.watch(mainWindow);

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

    // Expose lazy main window opener & getter globally for IPC handlers
    app.__novaOpenMainWindow = openMainWindow;
    app.__novaGetMainWindow = () => mainWindow;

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
        if (!active) return false;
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


    // Forward system resume events (Windows sleep/wake recovery)
    powerMonitor.on('resume', () => {
      console.log('[Nova] Windows resumed from sleep — notifying renderers');
      // Notify main window if it exists
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send('system-resume');
      }
      try {
        const { sendToWakeBackground } = require('../window/wake_background.cjs');
        sendToWakeBackground('wake:system-resume', { timestamp: Date.now() });
      } catch (_) {}
      wakeVisibility.sync(true);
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
      isVoicePaused = !isWakeEnabled;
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
              runtimeState.statusLabel = isVoicePaused ? 'Paused' : (stateData.statusLabel || 'Ready');
              break;
            default:
              runtimeState.statusLabel = stateData.statusLabel || (isVoicePaused ? 'Paused' : 'Ready');
          }
        } else if (stateData.statusLabel) {
          runtimeState.statusLabel = stateData.statusLabel;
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

    let updates;
    const buildContextMenu = () => {
      const isMainWindowOpen = mainWindow && !mainWindow.isDestroyed();
      const isVisible = mainIsVisible(mainWindow);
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
              wakeVisibility.sync();
            } else {
              openMainWindow();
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
          enabled: Boolean(active?.microphone && active?.background),
          click: (item) => {
            isWakeEnabled = item.checked;
            wakeVisibility.sync(true);
            runtimeState.statusLabel = isWakeEnabled ? 'Ready' : 'Wake Disabled';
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
          enabled: Boolean(active?.microphone && active?.background),
          label: '⚡ Show Nova Wake Visual (SHOW_NOVA_WAKE_UI)',
          click: () => {
            console.log('[MANUAL_VISUAL_TEST] Tray test clicked — showing overlay');
            const { showManualTestOverlay } = require('../window/wake_overlay.cjs');
            showManualTestOverlay();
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
          enabled: false,
          click: (item) => {
            app.setLoginItemSettings({
              openAtLogin: item.checked,
              path: app.getPath('exe')
            });
            updateTray();
          }
        },
        { type: 'separator' },
        ...(updates ? [{
          label: updates.status().phase === 'ready' ? 'Install Nova update…' :
            updates.status().phase === 'downloading' ? 'Downloading Nova update…' : 'Check for updates',
          enabled: !['downloading','checking','installing'].includes(updates.status().phase),
          click: () => updates.status().phase === 'ready' ? updates.confirm() : updates.check()
        }] : []),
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

    // Register wake, TTS, and window IPC handlers immediately so wake-first background mode works before mainWindow is created.
    registerIpcHandlers(() => mainWindow);

    tray.on('double-click',activate);

    // Wake-first original startup for authenticated users with microphone + background permissions;
    // unauthenticated / un-onboarded / chat-only users see the main window immediately.
    const { initAutoUpdater } = require('../services/auto_updater.cjs');
    updates = initAutoUpdater({
      getMainWindow: () => mainWindow,
      isBusy: () => runtimeState.isLive || runtimeState.isSpeaking || runtimeState.isRecording ||
        runtimeState.taskState === 'WORKING',
      onPhase: () => updateTray()
    });
    const startupUser = await accounts.request('session');
    const explicitWindowArg = process.argv.some(a => ['--open-chat','-c','--show-window','--open-window'].includes(a));
    if (startupUser?.permissions) {
      startWorkspace(startupUser);
      isWakeEnabled = Boolean(active?.microphone && active?.background);
      updateTray();
      if (isWakeEnabled && !explicitWindowArg) {
        coldStartWakeDeadline = Date.now() + 2500;
        console.log('[Nova] Authenticated wake-first startup: background wake layer armed (4-click or Tray to open window).');
      } else {
        openMainWindow();
      }
    } else {
      openMainWindow();
    }
    readyFinished = true;
    if (pendingColdCommandLine) {
      const bufferedArgs = pendingColdCommandLine;
      pendingColdCommandLine = null;
      handleSecondInstance(bufferedArgs);
    }
    setInterval(async () => {
      if (active && !(await accounts.request('session'))) {
        stopWorkspace();
        mainWindow?.webContents.reload();
      }
    },60000).unref();
    // Register Global Hotkeys
    // 1. Toggle Show / Hide
    globalShortcut.register('CommandOrControl+Shift+N', () => {
      if (!mainWindow || mainWindow.isDestroyed()) {
        openMainWindow();
        return;
      }
      if (mainWindow && !mainWindow.isDestroyed()) {
        if (!mainIsVisible(mainWindow)) {
          openMainWindow();
        } else {
          mainWindow.setOpacity(0);
          mainWindow.setIgnoreMouseEvents(true, { forward: true });
          mainWindow.webContents.send('window-hidden');
          wakeVisibility.sync();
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

    // 3. Manual Wake Visual Test (Ctrl+Shift+O) — SHOW_NOVA_WAKE_UI
    globalShortcut.register('CommandOrControl+Shift+O', () => {
      if (!active?.microphone || !active.background) return;
      console.log('[MANUAL_VISUAL_TEST] Shortcut Ctrl+Shift+O pressed — executing SHOW_NOVA_WAKE_UI');
      const { showManualTestOverlay } = require('../window/wake_overlay.cjs');
      showManualTestOverlay();
    });

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        openMainWindow();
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

