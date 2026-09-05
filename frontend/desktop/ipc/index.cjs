const { ipcMain, app } = require('electron');
const path = require('path');
const fs = require('fs');

const getSettingsPath = () => path.join(app.getPath('userData'), 'nova_settings.json');

const getSettings = () => {
  try {
    const data = fs.readFileSync(getSettingsPath(), 'utf-8');
    return JSON.parse(data);
  } catch (e) {
    return { firstRunComplete: false };
  }
};

const saveSettings = (settings) => {
  try {
    fs.writeFileSync(getSettingsPath(), JSON.stringify(settings, null, 2), 'utf-8');
  } catch (e) {
    console.error('[Nova] Failed to save settings:', e);
  }
};

let _ipcHandlersRegistered = false;

const registerIpcHandlers = (mainWindow) => {
  if (_ipcHandlersRegistered) {
    console.log('[Nova IPC] IPC handlers already registered; skipping duplicate registration.');
    return;
  }
  _ipcHandlersRegistered = true;
  // Toggle Hologram click-through
  ipcMain.on('set-ignore-mouse-events', (event, ignore, options) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setIgnoreMouseEvents(ignore, options);
    }
  });

  // Additional IPC commands (minimize, close) can be added here
  ipcMain.on('window-minimize', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.minimize();
  });

  ipcMain.on('window-maximize', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMaximized()) {
        mainWindow.restore();
      } else {
        mainWindow.maximize();
      }
    }
  });

  ipcMain.on('window-close', () => {
    console.log('[Nova IPC] window-close received — executing authoritative full shutdown');
    if (app.__requestFullShutdown) {
      app.__requestFullShutdown('IPC_WINDOW_CLOSE');
    } else {
      global.isQuitting = true;
      app.quit();
    }
  });

  ipcMain.on('app-exit', () => {
    console.log('[Nova IPC] app-exit received — executing authoritative full shutdown');
    if (app.__requestFullShutdown) {
      app.__requestFullShutdown('IPC_APP_EXIT');
    } else {
      global.isQuitting = true;
      app.quit();
    }
  });

  ipcMain.on('runtime:stateChange', (event, stateData) => {
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray(stateData);
    }
  });

  ipcMain.on('window-wake', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setOpacity(1);
      mainWindow.setIgnoreMouseEvents(false);
      mainWindow.webContents.send('window-shown');
      mainWindow.focus();
    }
  });

  ipcMain.on('window-hide', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setOpacity(0);
      mainWindow.setIgnoreMouseEvents(true, { forward: true });
      mainWindow.webContents.send('window-hidden');
    }
  });

  ipcMain.handle('get-settings', () => {
    return getSettings();
  });

  ipcMain.handle('save-settings', (event, newSettings) => {
    const current = getSettings();
    const updated = { ...current, ...newSettings };
    saveSettings(updated);
    return updated;
  });

  // ── Step 9: Hologram Lifecycle & Authoritative State ──────────────
  ipcMain.handle('hologram:getState', () => {
    return app.__novaHologram ? app.__novaHologram.getState() : { visible: false };
  });

  ipcMain.handle('hologram:show', async () => {
    if (app.__novaHologram) {
      return await app.__novaHologram.show();
    }
    return false;
  });

  ipcMain.handle('hologram:hide', async () => {
    if (app.__novaHologram) {
      return await app.__novaHologram.hide();
    }
    return false;
  });

  ipcMain.handle('hologram:toggle', async () => {
    if (app.__novaHologram) {
      return await app.__novaHologram.toggle();
    }
    return false;
  });

  ipcMain.on('hologram:setAlwaysOnTop', (event, flag) => {
    if (app.__novaHologram) {
      app.__novaHologram.setAlwaysOnTop(flag);
    }
  });

  ipcMain.handle('hologram:getBounds', () => {
    const hw = app.__novaHologram?.getWindow();
    if (hw && !hw.isDestroyed()) {
      return hw.getBounds();
    }
    return { width: 420, height: 640 };
  });

  ipcMain.on('hologram:setSize', (event, { width, height }) => {
    const hw = app.__novaHologram?.getWindow();
    if (hw && !hw.isDestroyed()) {
      const w = Math.round(Math.max(280, Math.min(1000, width)));
      const h = Math.round(w / (420 / 640));
      hw.setSize(w, h);
    }
  });

  ipcMain.on('hologram:setBounds', (event, bounds) => {
    const hw = app.__novaHologram?.getWindow();
    if (hw && !hw.isDestroyed()) {
      const w = Math.round(Math.max(280, Math.min(1000, bounds.width)));
      const h = Math.round(w / (420 / 640));
      const current = hw.getBounds();
      hw.setBounds({
        width: w,
        height: h,
        x: bounds.x !== undefined ? Math.round(bounds.x) : current.x,
        y: bounds.y !== undefined ? Math.round(bounds.y) : current.y
      });
    }
  });

  // ── Avatar State Bridge (Main Window -> Hologram Window) ──────────
  ipcMain.on('avatar:syncState', (event, state) => {
    const hw = app.__novaHologram?.getWindow();
    if (hw && !hw.isDestroyed()) {
      hw.webContents.send('avatar:setState', state);
    }
  });

  ipcMain.on('avatar:syncEmotion', (event, emotion) => {
    const hw = app.__novaHologram?.getWindow();
    if (hw && !hw.isDestroyed()) {
      hw.webContents.send('avatar:setEmotion', emotion);
    }
  });

  ipcMain.on('avatar:syncMouth', (event, mouthValue) => {
    // PERF: Skip dispatching IPC lip-sync frames if hologram window is hidden
    if (app.__novaHologram && !app.__novaHologram.getState()?.visible) {
      return;
    }
    const hw = app.__novaHologram?.getWindow();
    if (hw && !hw.isDestroyed()) {
      hw.webContents.send('avatar:setMouth', mouthValue);
    }
  });

  // ── Single Authoritative VRM Resource Path Resolver ───────────────
  ipcMain.handle('vrm:resolvePath', () => {
    const candidatePaths = [
      path.join(process.resourcesPath || '', 'app.asar.unpacked', 'dist', 'models', 'nova.vrm'),
      path.join(process.resourcesPath || '', 'app.asar.unpacked', 'public', 'models', 'nova.vrm'),
      path.join(process.resourcesPath || '', 'models', 'nova.vrm'),
      path.join(__dirname, '..', '..', 'public', 'models', 'nova.vrm'),
      path.join(__dirname, '..', '..', 'dist', 'models', 'nova.vrm'),
      path.join(process.cwd(), 'models', 'nova.vrm'),
      path.join(process.cwd(), 'frontend', 'public', 'models', 'nova.vrm')
    ];

    for (const p of candidatePaths) {
      if (p && fs.existsSync(p)) {
        return { success: true, url: 'nova://models/nova.vrm', path: p };
      }
    }

    return { success: false, url: null, error: 'VRM_RESOURCE_MISSING' };
  });

};

module.exports = {
  registerIpcHandlers
};
