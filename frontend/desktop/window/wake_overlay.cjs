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

const OVERLAY_WIDTH  = 540;
const OVERLAY_HEIGHT = 460;

let _overlayWindow     = null;
let _crashCallback     = null;
let _closedCallback    = null;
let _overlayVisible    = false;
let _hideTimeout       = null;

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

  // Determine initial position (bottom-center of mouse monitor)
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

  console.log(`[OVERLAY_CREATED] id=${win.id} bounds=`, win.getBounds());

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
    console.log('[OVERLAY_DOM_READY] Wake overlay webContents loaded successfully');
  });

  win.on('closed', () => {
    _overlayWindow  = null;
    _overlayVisible = false;
    _closedCallback?.();
  });

  // Load the dedicated, self-contained Nova wake overlay HTML
  const loadOverlay = () => {
    if (win.isDestroyed()) return;
    const overlayHtml = path.join(__dirname, '..', '..', 'public', 'wake_overlay.html');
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

  // Reposition to current mouse monitor
  const pos = getOverlayPosition(OVERLAY_WIDTH, OVERLAY_HEIGHT);
  try {
    _overlayWindow.setBounds({
      x:      pos.x,
      y:      pos.y,
      width:  OVERLAY_WIDTH,
      height: OVERLAY_HEIGHT,
    });
    console.log(`[OVERLAY_BOUNDS_SET] x=${pos.x} y=${pos.y} w=${OVERLAY_WIDTH} h=${OVERLAY_HEIGHT}`);
  } catch (err) {
    console.warn('[Nova Wake Overlay] setBounds error:', err.message);
  }

  try {
    // Elevate on Windows using 'status' level and keep topmost
    _overlayWindow.setAlwaysOnTop(true, 'status');
    _overlayWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    _overlayWindow.setOpacity(1);
  } catch (err) {
    console.warn('[Nova Wake Overlay] setAlwaysOnTop error:', err.message);
  }

  // Use show() to force Windows DWM to paint the transparent layered DirectComposition surface
  _overlayWindow.show();
  _overlayWindow.moveTop();
  _overlayVisible = true;

  console.log(`[OVERLAY_SHOWN] timestamp=${Date.now()} isVisible=${_overlayWindow.isVisible()} bounds=`, _overlayWindow.getBounds());

  // Capture screenshot after 400ms to verify rendered pixels
  setTimeout(() => {
    if (_overlayWindow && !_overlayWindow.isDestroyed() && _overlayWindow.isVisible()) {
      _overlayWindow.webContents.capturePage().then((img) => {
        try {
          const fs = require('fs');
          const png = img.toPNG();
          const p = path.join(__dirname, '..', '..', '..', 'scratch', 'overlay_capture.png');
          fs.writeFileSync(p, png);
          const artifactPath = 'C:\\Users\\gaura\\.gemini\\antigravity-ide\\brain\\b022edd1-47ec-4cf2-b6c7-e335f7d4cf1d\\overlay_capture.png';
          fs.writeFileSync(artifactPath, png);
          console.log(`[OVERLAY_SCREENSHOT_CAPTURED] size=${img.getSize().width}x${img.getSize().height} bytes=${png.length}`);
        } catch (e) {
          console.warn('[Nova Wake Overlay] Screenshot write error:', e.message);
        }
      }).catch((e) => {
        console.warn('[Nova Wake Overlay] capturePage error:', e.message);
      });
    }
  }, 400);

  // Notify the renderer that the overlay is now visible
  try {
    _overlayWindow.webContents.send('wake-overlay:show', {});
  } catch (_) {}

  return true;
}

/**
 * Developer-only manual visual test (SHOW_NOVA_WAKE_OVERLAY).
 * Forces the overlay to appear on screen and stay visible with test state.
 */
function showManualTestOverlay() {
  console.log('[MANUAL_VISUAL_TEST] Executing SHOW_NOVA_WAKE_OVERLAY');
  const ok = showWakeOverlay();
  if (ok && _overlayWindow && !_overlayWindow.isDestroyed()) {
    setTimeout(() => {
      sendToOverlay('overlay:setState', {
        state: 'LISTENING',
        manualTest: true,
        wakePhrase: 'Manual Test',
        rawText: 'Nova Assistant Online (Test Mode)',
      });
    }, 100);
  }
  return ok;
}

/**
 * Hides the wake overlay (window remains alive for next wake).
 */
function hideWakeOverlay() {
  if (!_overlayWindow || _overlayWindow.isDestroyed()) return false;

  if (_hideTimeout) {
    clearTimeout(_hideTimeout);
  }

  try {
    _overlayWindow.webContents.send('wake-overlay:hide', {});
  } catch (_) {}

  // Brief delay to allow collapse animation to play
  _hideTimeout = setTimeout(() => {
    if (_overlayWindow && !_overlayWindow.isDestroyed()) {
      _overlayWindow.hide();
    }
    _overlayVisible = false;
    _hideTimeout = null;
  }, 650);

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

module.exports = {
  createWakeOverlayWindow,
  destroyWakeOverlayWindow,
  showWakeOverlay,
  showManualTestOverlay,
  hideWakeOverlay,
  sendToOverlay,
  getWakeOverlayWindow,
  isOverlayVisible,
};
