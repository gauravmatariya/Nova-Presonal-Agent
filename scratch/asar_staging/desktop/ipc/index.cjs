const { ipcMain, app, BrowserWindow } = require('electron');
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
let _isLiveMode = false;

const registerIpcHandlers = (mainWindow) => {
  if (_ipcHandlersRegistered) {
    console.log('[Nova IPC] IPC handlers already registered; skipping duplicate registration.');
    return;
  }
  _ipcHandlersRegistered = true;
  const getMainWindow = () => {
    if (mainWindow && !mainWindow.isDestroyed()) return mainWindow;
    if (typeof app.__novaGetMainWindow === 'function') {
      const win = app.__novaGetMainWindow();
      if (win && !win.isDestroyed()) return win;
    }
    return null;
  };

  // Toggle Hologram / Wake Overlay click-through
  ipcMain.on('set-ignore-mouse-events', (event, ignore, options) => {
    try {
      const senderWin = BrowserWindow.fromWebContents(event.sender);
      if (senderWin && !senderWin.isDestroyed()) {
        senderWin.setIgnoreMouseEvents(ignore, options);
      } else {
        const win = getMainWindow();
        if (win) {
          win.setIgnoreMouseEvents(ignore, options);
        }
      }
    } catch (err) {
      console.warn('[Nova IPC] set-ignore-mouse-events error:', err.message);
    }
  });

  // Additional IPC commands (minimize, close) can be added here
  ipcMain.on('window-minimize', () => {
    const win = getMainWindow();
    if (win) win.minimize();
  });

  ipcMain.on('window-maximize', () => {
    const win = getMainWindow();
    if (win) {
      if (win.isMaximized()) {
        win.restore();
      } else {
        win.maximize();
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
    const win = getMainWindow();
    if (win) {
      win.setOpacity(1);
      win.setIgnoreMouseEvents(false);
      win.webContents.send('window-shown');
      win.focus();
    }
  });

  ipcMain.on('window-hide', () => {
    const win = getMainWindow();
    if (win) {
      win.setOpacity(0);
      win.setIgnoreMouseEvents(true, { forward: true });
      win.webContents.send('window-hidden');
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


  // ── Wake Layer IPC Handlers ────────────────────────────────────────

  // ── Wake Layer IPC Handlers ────────────────────────────────────────

  // Wake background window detected a real wake phrase → show overlay immediately
  ipcMain.on('wake:detected', (event, data) => {
    const { showWakeOverlay, sendToOverlay, hideWakeOverlay } = require('../window/wake_overlay.cjs');
    const { executeCommand } = require('../services/command_executor.cjs');
    console.log(`[WAKE_DETECTED ✓] phrase="${data?.wakePhrase}" command="${data?.command || ''}" session=${data?.sessionId}`);

    // Direct connection: Show the overlay (repositions to active screen bottom-center)
    showWakeOverlay();
    sendToOverlay('overlay:setLiveMode', { isLive: _isLiveMode });

    const rawCmd = (data?.command || '').trim();

    if (rawCmd && rawCmd.length >= 2) {
      // Same-breath command: "Hey Nova YouTube kholo"
      sendToOverlay('overlay:setState', {
        state: 'LISTENING',
        ...data,
        rawText: rawCmd,
      });
      executeCommand(rawCmd, { sendToOverlay, hideOverlay: hideWakeOverlay }, { isLiveMode: _isLiveMode, sessionId: data?.sessionId });
    } else {
      // Pure wake phrase ("Hey Nova", "Nova", "Okay Nova")
      // Canonical Spec: ZERO SPOKEN GREETING. Immediately enters LISTENING mode.
      sendToOverlay('overlay:setState', {
        state: 'LISTENING',
        ...data,
        rawText: '',
      });
    }

    // Update tray
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: _isLiveMode ? 'Live Mode Active' : 'Listening', voiceState: 'WAKE_ACTIVE' });
    }
  });

  // Follow-up speech command after wake (e.g. user said "Hey Nova" -> wait -> "YouTube kholo")
  ipcMain.on('wake:command-captured', (event, data) => {
    const { sendToOverlay, hideWakeOverlay } = require('../window/wake_overlay.cjs');
    const { executeCommand } = require('../services/command_executor.cjs');
    const text = (data?.command || data?.text || '').trim();
    console.log(`[Nova Wake IPC] Command captured: "${text}" (LiveMode: ${_isLiveMode}, Session: ${data?.sessionId})`);
    if (text && text.length >= 2) {
      executeCommand(text, { sendToOverlay, hideOverlay: hideWakeOverlay }, { isLiveMode: _isLiveMode, sessionId: data?.sessionId });
    }
  });

  // Real-time audio amplitude forwarded to overlay visualizer
  ipcMain.on('wake:audio-level', (event, data) => {
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    sendToOverlay('overlay:setVolume', data);
  });

  // Live Mode toggle from wake overlay UI button
  ipcMain.on('wake:toggle-live-mode', (event, data) => {
    _isLiveMode = typeof data?.isLive === 'boolean' ? data.isLive : !_isLiveMode;
    console.log(`[Nova Wake IPC] Live Mode toggled: ${_isLiveMode}`);
    const { sendToWakeBackground } = require('../window/wake_background.cjs');
    sendToWakeBackground('wake:set-live-mode', { isLive: _isLiveMode });
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    sendToOverlay('overlay:setLiveMode', { isLive: _isLiveMode });
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: _isLiveMode ? 'Live Mode Active' : 'Ready', isLive: _isLiveMode });
    }
  });

  // VAD state bridge from wake background window to overlay UI
  ipcMain.on('wake:vad-state', (event, data) => {
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    if (data?.state) {
      sendToOverlay('overlay:setState', {
        state: data.state,
        silenceElapsedMs: data.silenceElapsedMs,
        remainingMs: data.remainingMs,
      });
    }
  });

  // Acoustic Barge-in interruption during Nova speech
  ipcMain.on('wake:barge-in', () => {
    console.log('[Nova Wake IPC] Barge-in detected — interrupting speech and entering user listening');
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    sendToOverlay('overlay:setState', { state: 'USER_SPEAKING' });
  });

  // Explicit close session request from overlay dismiss button (✕) (Requirement 12)
  ipcMain.on('wake:close-session', () => {
    console.log('[Nova Wake IPC] Close session requested via Close button (✕)');
    _isLiveMode = false;
    const { hideWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
    const { resetWakeToStandby, enableWake } = require('../window/wake_background.cjs');
    const { resetVoiceSession } = require('../services/command_executor.cjs');

    // 1. Notify overlay to show smooth closing
    sendToOverlay('overlay:setLiveMode', { isLive: false });
    sendToOverlay('overlay:setState', { state: 'CLOSING' });
    hideWakeOverlay();

    // 2. Authoritative reset of background audio capture and timers
    resetWakeToStandby();
    enableWake();

    // 3. Clear transient voice session context
    resetVoiceSession();

    // 4. Update tray status
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: 'Ready', isLive: false, voiceState: 'LIVE_OFF' });
    }
  });

  // Explicit hide request from overlay dismiss button (✕)
  ipcMain.on('wake:hide-overlay', () => {
    console.log('[Nova Wake IPC] wake:hide-overlay received');
    _isLiveMode = false;
    const { hideWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
    const { resetWakeToStandby, enableWake } = require('../window/wake_background.cjs');
    const { resetVoiceSession } = require('../services/command_executor.cjs');

    sendToOverlay('overlay:setLiveMode', { isLive: false });
    sendToOverlay('overlay:setState', { state: 'CLOSING' });
    hideWakeOverlay();

    resetWakeToStandby();
    enableWake();
    resetVoiceSession();

    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: 'Ready', isLive: false, voiceState: 'LIVE_OFF' });
    }
  });

  // Explicit show request
  ipcMain.on('wake:show-overlay', () => {
    const { showWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
    showWakeOverlay();
    sendToOverlay('overlay:setLiveMode', { isLive: _isLiveMode });
    sendToOverlay('overlay:setState', { state: 'LISTENING', rawText: '' });
  });

  // Wake wait timeout (user woke Nova but said nothing)
  ipcMain.on('wake:timeout', () => {
    if (_isLiveMode) {
      console.log('[Nova Wake IPC] Post-wake silence timeout ignored — Live Mode active');
      return;
    }
    const { sendToOverlay, hideWakeOverlay } = require('../window/wake_overlay.cjs');
    console.log('[Nova Wake IPC] Post-wake silence timeout — collapsing overlay');
    sendToOverlay('overlay:setState', { state: 'COLLAPSING' });
    setTimeout(() => {
      hideWakeOverlay();
    }, 400);
  });

  // Manual developer visual test trigger: SHOW_NOVA_WAKE_UI
  ipcMain.on('wake:manual-test-overlay', () => {
    console.log('[MANUAL_VISUAL_TEST] Triggering SHOW_NOVA_WAKE_UI directly via IPC');
    const { showManualTestOverlay } = require('../window/wake_overlay.cjs');
    showManualTestOverlay();
  });

  // Wake background window is ready
  ipcMain.on('wake:runtime-ready', (event, data) => {
    console.log('[Nova Wake IPC] Wake runtime ready at', new Date(data?.timestamp).toLocaleTimeString());
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: 'Ready', voiceState: 'LIVE_OFF' });
    }
  });

  // Wake runtime error
  ipcMain.on('wake:error', (event, data) => {
    console.warn('[Nova Wake IPC] Wake error:', data?.reason);
  });

  // Wake disabled confirmation
  ipcMain.on('wake:disabled', (event) => {
    console.log('[Nova Wake IPC] Wake detection disabled');
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: 'Wake Disabled', voiceState: 'LIVE_OFF' });
    }
  });

  // Overlay renderer state change update
  ipcMain.on('wake:state-change', (event, data) => {
    const { state } = data || {};
    if (app.__novaUpdateTray) {
      const labelMap = {
        LISTENING:   'Listening',
        PROCESSING:  'Processing',
        SPEAKING:    'Speaking',
        STANDBY:     'Ready',
        COMPLETING:  'Completing',
        ERROR:       'Error',
      };
      app.__novaUpdateTray({ statusLabel: labelMap[state] || 'Ready' });
    }

    // When overlay collapses back to standby — hide the overlay window and re-enable wake listener
    if (state === 'STANDBY' || state === 'RETURNING_TO_STANDBY') {
      const { hideWakeOverlay } = require('../window/wake_overlay.cjs');
      hideWakeOverlay();
      const { enableWake } = require('../window/wake_background.cjs');
      enableWake();
    }
  });

  // TTS speaking start → trigger AEC guard in wake background window
  ipcMain.on('wake:tts-speaking-start', () => {
    const { notifySpeakingStart } = require('../window/wake_background.cjs');
    notifySpeakingStart();
    // Also forward to overlay
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    sendToOverlay('overlay:setState', { state: 'SPEAKING' });
  });

  // TTS speaking done → resume wake detection
  ipcMain.on('wake:tts-speaking-done', () => {
    const { notifySpeakingDone } = require('../window/wake_background.cjs');
    notifySpeakingDone();
  });

  // Request to disable wake detection (from tray or renderer)
  ipcMain.on('wake:disable-request', () => {
    const { disableWake } = require('../window/wake_background.cjs');
    disableWake();
  });

  // Request to enable wake detection
  ipcMain.on('wake:enable-request', () => {
    const { enableWake } = require('../window/wake_background.cjs');
    enableWake();
  });

  // Lazily create + show the main window when user says "Nova software kholo"
  ipcMain.on('wake:open-main-window', () => {
    console.log('[Nova Wake IPC] Main window requested by wake command');
    if (app.__novaOpenMainWindow) {
      app.__novaOpenMainWindow();
    }
  });

};

module.exports = {
  registerIpcHandlers
};
