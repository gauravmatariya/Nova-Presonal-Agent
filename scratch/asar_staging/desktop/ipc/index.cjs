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
  // Toggle Hologram / Wake Overlay click-through
  ipcMain.on('set-ignore-mouse-events', (event, ignore, options) => {
    try {
      const senderWin = BrowserWindow.fromWebContents(event.sender);
      if (senderWin && !senderWin.isDestroyed()) {
        senderWin.setIgnoreMouseEvents(ignore, options);
      } else if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.setIgnoreMouseEvents(ignore, options);
      }
    } catch (err) {
      console.warn('[Nova IPC] set-ignore-mouse-events error:', err.message);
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


  // ── Wake Layer IPC Handlers ────────────────────────────────────────

  // ── Wake Layer IPC Handlers (Coordinated via WakeLifecycleController) ──
  const { wakeLifecycle } = require('../services/wake_lifecycle.cjs');
  const { showWakeOverlay, hideWakeOverlay, sendToOverlay } = require('../window/wake_overlay.cjs');
  const { sendToWakeBackground, enableWake, resetWakeToStandby, notifySpeakingStart, notifySpeakingDone } = require('../window/wake_background.cjs');
  const { executeCommand, resetVoiceSession } = require('../services/command_executor.cjs');

  wakeLifecycle.init({
    showOverlay: () => showWakeOverlay(),
    hideOverlay: () => hideWakeOverlay(),
    sendToOverlay: (channel, data) => sendToOverlay(channel, data),
    sendToBackground: (channel, data) => sendToWakeBackground(channel, data),
    resetVoiceSession: () => resetVoiceSession(),
    updateTray: (data) => {
      if (app.__novaUpdateTray) app.__novaUpdateTray(data);
    },
  });

  // Wake background window detected a real wake phrase → show overlay immediately
  ipcMain.on('wake:detected', (event, data) => {
    const accepted = wakeLifecycle.onWakeDetected(data);
    if (!accepted) return;

    sendToOverlay('overlay:setLiveMode', { isLive: _isLiveMode });

    const rawCmd = (data?.command || '').trim();

    // Set overlay to LISTENING state immediately.
    // Partial transcript is previewed visually, but NEVER executed here!
    // Execution ONLY occurs after 4s continuous silence in wake:command-captured.
    sendToOverlay('overlay:setState', {
      state: 'LISTENING',
      ...data,
      rawText: rawCmd || '',
    });

    if (rawCmd && rawCmd.length >= 2) {
      sendToOverlay('overlay:setTranscript', { text: rawCmd });
    }
  });

  // Streaming real-time progressive transcript from background speech capture
  ipcMain.on('wake:partial-transcript', (event, data) => {
    wakeLifecycle.resetSessionWatchdog();
    sendToOverlay('overlay:setTranscript', data);
  });

  // Forward real-time VAD state & 4-second silence countdown to overlay
  ipcMain.on('wake:vad-state', (event, data) => {
    if (data?.state === 'USER_SPEAKING') {
      wakeLifecycle.resetSessionWatchdog();
    }
    sendToOverlay('overlay:setVadState', data);
  });

  // Follow-up speech command after wake (e.g. user said "Hey Nova" -> wait -> "YouTube kholo")
  ipcMain.on('wake:command-captured', (event, data) => {
    // ── CRITICAL STANDBY COMMAND GATE ──────────────────────────────────
    // Commands are ONLY permitted during an active INTERACTION session or Live Mode.
    // In STANDBY / ARMED state, arbitrary ambient audio transcripts are strictly REJECTED.
    const currentState = wakeLifecycle.getState();
    if (currentState !== 'INTERACTION' && !_isLiveMode) {
      console.warn(`[Nova Wake IPC Gate] BLOCKED: Command "${data?.command || ''}" received in state ${currentState} without active wake session. Ambient room speech rejected.`);
      return;
    }

    // Command captured! Clear idle session watchdog
    wakeLifecycle.clearSessionWatchdog();

    const text = (data?.command || data?.text || '').trim();
    console.log(`[Nova Wake IPC] Command captured: "${text}" (State: ${currentState}, LiveMode: ${_isLiveMode}, Session: ${data?.sessionId})`);
    if (text && text.length >= 2) {
      executeCommand(
        text,
        {
          sendToOverlay,
          hideOverlay: () => wakeLifecycle.endInteractionSession({ isLive: _isLiveMode, reason: 'SPEAKING_COMPLETE' }),
          isLiveMode: _isLiveMode,
        },
        { isLiveMode: _isLiveMode, sessionId: data?.sessionId }
      );
    }
  });

  // Real-time audio amplitude forwarded to overlay visualizer
  ipcMain.on('wake:audio-level', (event, data) => {
    sendToOverlay('overlay:setVolume', data);
  });

  // Live Mode toggle from wake overlay UI button
  ipcMain.on('wake:toggle-live-mode', (event, data) => {
    _isLiveMode = typeof data?.isLive === 'boolean' ? data.isLive : !_isLiveMode;
    console.log(`[Nova Wake IPC] Live Mode toggled: ${_isLiveMode}`);
    sendToWakeBackground('wake:set-live-mode', { isLive: _isLiveMode });
    sendToOverlay('overlay:setLiveMode', { isLive: _isLiveMode });
    if (app.__novaUpdateTray) {
      app.__novaUpdateTray({ statusLabel: _isLiveMode ? 'Live Mode Active' : 'Ready', isLive: _isLiveMode });
    }

    if (_isLiveMode) {
      // Live Mode ON: show overlay and ensure it stays visible continuously
      showWakeOverlay();
      wakeLifecycle.setLiveMode(true);
      sendToOverlay('overlay:setState', { state: 'LISTENING', rawText: '' });
    } else {
      // Live Mode OFF:
      wakeLifecycle.setLiveMode(false);
      // If idle (not speaking and not actively running an interaction), return to standby immediately
      const novaVoiceManager = require('../services/nova_voice_manager.cjs');
      const isSpeaking = typeof novaVoiceManager.isSpeaking === 'function' ? novaVoiceManager.isSpeaking() : wakeLifecycle.isSpeaking;
      if (!isSpeaking && !wakeLifecycle.isSpeaking) {
        console.log('[Nova Wake IPC] Live Mode turned OFF and idle — collapsing overlay');
        wakeLifecycle.endInteractionSession({ isLive: false, reason: 'LIVE_MODE_OFF_IDLE' });
      } else {
        console.log('[Nova Wake IPC] Live Mode turned OFF during active interaction — allowing active speech to complete safely before collapsing');
      }
    }
  });

  // VAD state bridge from wake background window to overlay UI
  ipcMain.on('wake:vad-state', (event, data) => {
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
    sendToOverlay('overlay:setState', { state: 'USER_SPEAKING' });
  });

  // Explicit close session request from overlay dismiss button (✕)
  ipcMain.on('wake:close-session', () => {
    console.log('[Nova Wake IPC] Close session requested via Close button (✕)');
    _isLiveMode = false;
    try {
      const novaVoiceManager = require('../services/nova_voice_manager.cjs');
      novaVoiceManager.stopCurrentSpeech();
    } catch (_) {}
    wakeLifecycle.setLiveMode(false);
    sendToOverlay('overlay:setLiveMode', { isLive: false });
    wakeLifecycle.endInteractionSession({ isLive: false, reason: 'DISMISS_BTN' });
  });

  // Explicit hide request from overlay
  ipcMain.on('wake:hide-overlay', () => {
    console.log('[Nova Wake IPC] wake:hide-overlay received');
    _isLiveMode = false;
    try {
      const novaVoiceManager = require('../services/nova_voice_manager.cjs');
      novaVoiceManager.stopCurrentSpeech();
    } catch (_) {}
    wakeLifecycle.setLiveMode(false);
    sendToOverlay('overlay:setLiveMode', { isLive: false });
    wakeLifecycle.endInteractionSession({ isLive: false, reason: 'HIDE_OVERLAY' });
  });

  // Explicit show request
  ipcMain.on('wake:show-overlay', () => {
    showWakeOverlay();
    sendToOverlay('overlay:setLiveMode', { isLive: _isLiveMode });
    sendToOverlay('overlay:setState', { state: 'LISTENING', rawText: '' });
  });

  // Wake wait timeout (user woke Nova but said nothing)
  ipcMain.on('wake:timeout', () => {
    if (_isLiveMode || wakeLifecycle.isLiveMode) {
      console.log('[Nova Wake IPC] Post-wake silence timeout ignored — Live Mode active');
      return;
    }
    if (wakeLifecycle.isSpeaking || wakeLifecycle.isInteractionActive()) {
      console.log('[Nova Wake IPC] Post-wake silence timeout ignored — active interaction or Nova is speaking');
      return;
    }
    console.log('[Nova Wake IPC] Post-wake silence timeout — collapsing overlay');
    wakeLifecycle.endInteractionSession({ isLive: false, reason: 'SILENCE_TIMEOUT' });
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

  // Wake runtime error -> automatic recovery
  ipcMain.on('wake:error', (event, data) => {
    console.warn('[Nova Wake IPC] Wake error:', data?.reason);
    wakeLifecycle.forceRecovery(data?.reason || 'WAKE_RUNTIME_ERROR');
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
  });

  // TTS speaking start → trigger AEC guard in wake background window
  ipcMain.on('wake:tts-speaking-start', () => {
    const { notifySpeakingStart } = require('../window/wake_background.cjs');
    notifySpeakingStart();
    wakeLifecycle.onSpeakingStart();
    // Also forward to overlay
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    sendToOverlay('overlay:setState', { state: 'SPEAKING' });
  });

  // TTS speaking done → resume wake detection
  ipcMain.on('wake:tts-speaking-done', () => {
    const { notifySpeakingDone } = require('../window/wake_background.cjs');
    notifySpeakingDone();
    wakeLifecycle.onSpeakingDone({ isLive: _isLiveMode });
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

  // ── Canonical Nova Voice Manager IPC Bridge ────────────────────────
  const novaVoiceManager = require('../services/nova_voice_manager.cjs');

  ipcMain.handle('tts:speak', async (event, { text, options = {} }) => {
    return new Promise((resolve) => {
      novaVoiceManager.speak(text, () => resolve({ success: true }), options);
    });
  });

  ipcMain.on('tts:stop', () => {
    novaVoiceManager.stopCurrentSpeech();
    const { sendTtsStop } = require('../window/wake_background.cjs');
    sendTtsStop();
  });

  ipcMain.on('tts:puter-speak-done', (event, data) => {
    novaVoiceManager.handlePuterSpeakDone(data);
  });

  ipcMain.on('tts:puter-speak-error', (event, data) => {
    novaVoiceManager.handlePuterSpeakError(data);
  });

  ipcMain.on('tts:mp3-playback-done', (event, data) => {
    novaVoiceManager.handleMp3PlaybackDone(data);
  });

  ipcMain.on('tts:mp3-playback-error', (event, data) => {
    novaVoiceManager.handleMp3PlaybackError(data);
  });

  ipcMain.on('wake:nova-speaking-start', () => {
    wakeLifecycle.onSpeakingStart();
  });

  ipcMain.on('tts:audio-amplitude', (event, data) => {
    const { sendToOverlay } = require('../window/wake_overlay.cjs');
    sendToOverlay('overlay:audio-volume', data);
  });

};

module.exports = {
  registerIpcHandlers
};
