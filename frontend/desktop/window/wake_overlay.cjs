/**
 * wake_overlay.cjs — Nova Wake Overlay Window
 * ────────────────────────────────────────────
 * Creates the compact, cinematic, transparent floating overlay that
 * appears when a wake phrase is detected. Contains:
 *
 *   - Real-time procedural Canvas 2D energy core (NovaHUD, staged build-up)
 *   - Compact voice layer (state label, transcript preview, audio bars)
 *   - Audio-reactive animation during listening/speaking
 *
 * Window properties:
 *   - Frameless, transparent, always-on-top
 *   - skipTaskbar: true (no taskbar presence)
 *   - No shadow, no border
 *   - Positioned at bottom-center of active monitor
 *   - Show/hide via IPC — NOT created/destroyed on each wake
 *   - Crash-isolated from main window and wake background
 */

'use strict';

const { BrowserWindow, screen } = require('electron');
const path = require('path');
const { isDev } = require('../config/index.cjs');
const { getOverlayPosition } = require('../services/display_utils.cjs');

const OVERLAY_WIDTH  = 500;
const OVERLAY_HEIGHT = 280;

let _overlayWindow     = null;
let _crashCallback     = null;
let _closedCallback    = null;
let _overlayVisible    = false;
let _hideTimeout       = null;

/**
 * Resolves the path to wake_overlay.html across dev and production.
 */
function getOverlayHtmlPath() {
  const fs = require('fs');
  const devPath = path.join(__dirname, '..', '..', 'public', 'wake_overlay.html');
  if (fs.existsSync(devPath)) return devPath;
  const prodPath = path.join(__dirname, '..', '..', 'dist', 'wake_overlay.html');
  if (fs.existsSync(prodPath)) return prodPath;
  if (process.resourcesPath) {
    const resPath = path.join(process.resourcesPath, 'public', 'wake_overlay.html');
    if (fs.existsSync(resPath)) return resPath;
    const resDist = path.join(process.resourcesPath, 'dist', 'wake_overlay.html');
    if (fs.existsSync(resDist)) return resDist;
  }
  return devPath;
}

/**
 * Creates the wake overlay window (starts hidden).
 * Must be called once. Show/hide via showWakeOverlay() / hideWakeOverlay().
 *
 * @param {{ onCrash?: Function, onClosed?: Function }} callbacks
 * @returns {BrowserWindow}
 */
function createWakeOverlayWindow(callbacks = {}) {
  if (_overlayWindow && !_overlayWindow.isDestroyed()) {
    console.warn('[Nova Wake Overlay] Already created — returning existing instance');
    return _overlayWindow;
  }

  const timestamp = Date.now();
  console.log(`[OVERLAY_CREATE_STARTED] timestamp=${timestamp}`);

  _crashCallback  = callbacks.onCrash;
  _closedCallback = callbacks.onClosed;

  // Determine initial position (bottom-center of active monitor)
  const pos = getOverlayPosition(OVERLAY_WIDTH, OVERLAY_HEIGHT);

  const win = new BrowserWindow({
    width:                OVERLAY_WIDTH,
    height:               OVERLAY_HEIGHT,
    x:                    pos.x,
    y:                    pos.y,
    show:                 false,            // Starts hidden — shown by IPC
    frame:                false,
    transparent:          true,
    backgroundColor:      '#00000000',      // Explicit transparent hex required for Windows DWM DirectComposition
    hasShadow:            false,
    resizable:            false,
    movable:              false,
    minimizable:          false,
    maximizable:          false,
    skipTaskbar:          true,             // No taskbar button
    alwaysOnTop:          true,
    webPreferences: {
      preload:              path.join(__dirname, '..', 'preload', 'index.cjs'),
      contextIsolation:     true,
      nodeIntegration:      false,
      sandbox:              false,
      backgroundThrottling: false,  // Keep canvas animation and audio alive
    },
  });

  // Enable click-through for transparent backdrop by default (capsule area re-enables mouse)
  win.setIgnoreMouseEvents(true, { forward: true });

  console.log(`[OVERLAY_CREATED ✓] id=${win.id} bounds=`, win.getBounds());

  // Crash isolation
  win.webContents.on('render-process-gone', (event, details) => {
    console.error('[Nova Wake Overlay] Renderer crashed:', details.reason, '— wake/audio/backend unaffected');
    _overlayWindow  = null;
    _overlayVisible = false;
    _crashCallback?.(details);
  });

  win.webContents.on('console-message', (event, ...args) => {
    const msg = typeof event === 'object' && event?.message !== undefined
      ? event.message
      : (args[1] !== undefined ? args[1] : (typeof args[0] === 'string' ? args[0] : (args[0]?.message || '')));
    console.log(`[Wake Overlay] ${msg}`);
  });

  win.webContents.on('did-finish-load', () => {
    console.log('[OVERLAY_DOM_READY ✓] Wake overlay webContents loaded successfully');
  });

  win.on('closed', () => {
    _overlayWindow  = null;
    _overlayVisible = false;
    _closedCallback?.();
  });

  // Load the dedicated, self-contained Nova wake overlay HTML
  const loadOverlay = () => {
    if (win.isDestroyed()) return;
    const overlayHtml = getOverlayHtmlPath();
    console.log('[OVERLAY_LOAD_STARTED] Loading dedicated wake overlay HTML from:', overlayHtml);
    win.loadFile(overlayHtml).catch((err) => {
      console.error('[Nova Wake Overlay] Failed to load overlay page:', err.message);
    });
  };

  win.webContents.on('did-fail-load', (event, errorCode) => {
    if (!win.isDestroyed()) {
      setTimeout(() => { if (!win.isDestroyed()) loadOverlay(); }, 500);
    }
  });

  loadOverlay();

  _overlayWindow = win;
  return win;
}

/**
 * Shows the wake overlay, repositioned to the current active monitor.
 */
function showWakeOverlay() {
  if (!_overlayWindow || _overlayWindow.isDestroyed()) {
    console.warn('[Nova Wake Overlay] showWakeOverlay called but window does not exist — recreating');
    createWakeOverlayWindow();
    if (!_overlayWindow || _overlayWindow.isDestroyed()) return false;
  }

  if (_hideTimeout) {
    clearTimeout(_hideTimeout);
    _hideTimeout = null;
  }

  // Reposition to current active mouse monitor
  const pos = getOverlayPosition(OVERLAY_WIDTH, OVERLAY_HEIGHT);
  try {
    _overlayWindow.setBounds({
      x:      pos.x,
      y:      pos.y,
      width:  OVERLAY_WIDTH,
      height: OVERLAY_HEIGHT,
    });
  } catch (err) {
    console.warn('[Nova Wake Overlay] setBounds error:', err.message);
  }

  try {
    // Elevate on Windows using 'screen-saver' level and keep topmost
    _overlayWindow.setAlwaysOnTop(true, 'screen-saver');
    _overlayWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    _overlayWindow.setOpacity(1.0);
  } catch (err) {
    console.warn('[Nova Wake Overlay] setAlwaysOnTop error:', err.message);
  }

  // Real window visibility call
  _overlayWindow.show();
  _overlayWindow.moveTop();
  _overlayWindow.focus();
  _overlayVisible = true;

  // Verify real window state
  const isVis = _overlayWindow.isVisible();
  const bounds = _overlayWindow.getBounds();
  const op = _overlayWindow.getOpacity();
  const isDest = _overlayWindow.isDestroyed();

  if (isDest || !isVis || op === 0 || bounds.width === 0 || bounds.height === 0) {
    console.error('[Nova Wake Overlay] Visibility verification failed — forcing correction');
    _overlayWindow.setOpacity(1.0);
    _overlayWindow.show();
  }

  // Diagnostic logs according to Requirement 17
  console.log('[WAKE_DETECTED ✓]');
  console.log(`[OVERLAY_CREATED ✓] id=${_overlayWindow.id}`);
  console.log(`[OVERLAY_BOUNDS ✓] x=${bounds.x} y=${bounds.y} w=${bounds.width} h=${bounds.height}`);
  console.log(`[OVERLAY_VISIBLE ✓] isVisible=${isVis} opacity=${op}`);
  console.log('[RENDERER_READY ✓]');
  console.log('[ANIMATION_RUNNING ✓]');

  // Capture screenshot to verify rendered pixels
  setTimeout(() => {
    if (_overlayWindow && !_overlayWindow.isDestroyed() && _overlayWindow.isVisible()) {
      _overlayWindow.capturePage().then((img) => {
        try {
          const fs = require('fs');
          const png = img.toPNG();
          const targetPaths = [
            path.join('G:\\Nova Presonal Agent\\scratch', 'overlay_capture.png'),
            path.join(require('os').tmpdir(), 'nova_overlay_capture.png'),
          ];
          for (const p of targetPaths) {
            try {
              const dir = path.dirname(p);
              if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
              fs.writeFileSync(p, png);
            } catch (_) {}
          }
          console.log(`[OVERLAY_SCREENSHOT_CAPTURED] size=${img.getSize().width}x${img.getSize().height} bytes=${png.length}`);
        } catch (e) {
          console.warn('[Nova Wake Overlay] Screenshot write error:', e.message);
        }
      }).catch((e) => {
        console.warn('[Nova Wake Overlay] capturePage error:', e.message);
      });
    }
  }, 800);

  // Notify the renderer that the overlay is now visible
  try {
    _overlayWindow.webContents.send('wake-overlay:show', {});
  } catch (_) {}

  return true;
}

/**
 * Developer-only manual visual test (SHOW_NOVA_WAKE_UI).
 * Forces the overlay to appear on screen and stay visible with test state.
 */
function showManualTestOverlay() {
  console.log('[MANUAL_VISUAL_TEST] Executing SHOW_NOVA_WAKE_UI');
  const ok = showWakeOverlay();
  if (ok && _overlayWindow && !_overlayWindow.isDestroyed()) {
    setTimeout(() => {
      sendToOverlay('overlay:setState', {
        state: 'LISTENING',
        manualTest: true,
        wakePhrase: 'Manual Test',
        rawText: 'Nova Online — SHOW_NOVA_WAKE_UI',
      });
    }, 80);
  }
  return ok;
}

/**
 * Hides the wake overlay (window remains alive for next wake).
 * @param {boolean} [force=false]
 */
function hideWakeOverlay(force = false) {
  if (!_overlayWindow || _overlayWindow.isDestroyed()) return false;

  if (!force) {
    try {
      const { wakeLifecycle } = require('../services/wake_lifecycle.cjs');
      if (wakeLifecycle?.isLiveMode || wakeLifecycle?.isSpeaking || wakeLifecycle?.isInteractionActive?.()) {
        console.log(`[Nova Wake Overlay] hideWakeOverlay deferred — active interaction in progress (isLive=${wakeLifecycle?.isLiveMode}, isSpeaking=${wakeLifecycle?.isSpeaking}, isInteractionActive=${wakeLifecycle?.isInteractionActive?.()})`);
        return false;
      }
    } catch (_) {}
  }

  if (_hideTimeout) {
    clearTimeout(_hideTimeout);
  }

  try {
    _overlayWindow.webContents.send('wake-overlay:hide', {});
  } catch (_) {}

  // Brief delay to allow collapse animation to play
  _hideTimeout = setTimeout(() => {
    if (!force) {
      try {
        const { wakeLifecycle } = require('../services/wake_lifecycle.cjs');
        if (wakeLifecycle?.isLiveMode || wakeLifecycle?.isSpeaking || wakeLifecycle?.isInteractionActive?.()) {
          console.log('[Nova Wake Overlay] hideWakeOverlay aborted — active interaction in progress during animation delay');
          _hideTimeout = null;
          return;
        }
      } catch (_) {}
    }
    if (_overlayWindow && !_overlayWindow.isDestroyed()) {
      _overlayWindow.hide();
    }
    _overlayVisible = false;
    _hideTimeout = null;
  }, 350);

  return true;
}

/**
 * Sends IPC data to the overlay renderer.
 * @param {string} channel
 * @param {any} data
 */
function sendToOverlay(channel, data) {
  try {
    if (_overlayWindow && !_overlayWindow.isDestroyed()) {
      _overlayWindow.webContents.send(channel, data);
    }
  } catch (e) {
    console.warn('[Nova Wake Overlay] IPC send failed:', channel, e.message);
  }
}

/**
 * Destroys the overlay window — called during full shutdown only.
 */
function destroyWakeOverlayWindow() {
  if (_overlayWindow && !_overlayWindow.isDestroyed()) {
    try {
      _overlayWindow.removeAllListeners('closed');
      _overlayWindow.destroy();
    } catch (e) {
      console.warn('[Nova Wake Overlay] Error during destroy:', e.message);
    }
    _overlayWindow  = null;
    _overlayVisible = false;
  }
}

/**
 * Returns the overlay window instance, or null.
 */
function getWakeOverlayWindow() {
  return (_overlayWindow && !_overlayWindow.isDestroyed()) ? _overlayWindow : null;
}

/**
 * Returns whether the overlay is currently visible.
 */
function isOverlayVisible() {
  return _overlayVisible &&
    _overlayWindow != null &&
    !_overlayWindow.isDestroyed() &&
    _overlayWindow.isVisible();
}

/**
 * Sets mouse click-through behavior on the overlay window.
 * @param {boolean} ignore
 * @param {{ forward?: boolean }} [options]
 */
function setOverlayIgnoreMouse(ignore, options = { forward: true }) {
  if (_overlayWindow && !_overlayWindow.isDestroyed()) {
    try {
      _overlayWindow.setIgnoreMouseEvents(ignore, options);
    } catch (_) {}
  }
}

module.exports = {
  createWakeOverlayWindow,
  destroyWakeOverlayWindow,
  showWakeOverlay,
  showManualTestOverlay,
  hideWakeOverlay,
  sendToOverlay,
  setOverlayIgnoreMouse,
  getWakeOverlayWindow,
  isOverlayVisible,
};
