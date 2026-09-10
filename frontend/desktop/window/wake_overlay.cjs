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

const OVERLAY_WIDTH  = 480;
const OVERLAY_HEIGHT = 420;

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

  _crashCallback  = callbacks.onCrash;
  _closedCallback = callbacks.onClosed;

  // Determine initial position (bottom-center of mouse monitor)
  const pos = getOverlayPosition(OVERLAY_WIDTH, OVERLAY_HEIGHT);

  const win = new BrowserWindow({
    width:       OVERLAY_WIDTH,
    height:      OVERLAY_HEIGHT,
    x:           pos.x,
    y:           pos.y,
    show:        false,            // Starts hidden — shown by IPC
    frame:       false,
    transparent: true,
    hasShadow:   false,
    resizable:   false,
    movable:     false,
    minimizable: false,
    maximizable: false,
    skipTaskbar: true,             // No taskbar button
    alwaysOnTop: true,
    focusable:   false,            // Non-modal — doesn't steal focus
    webPreferences: {
      preload:              path.join(__dirname, '..', 'preload', 'index.cjs'),
      contextIsolation:     true,
      nodeIntegration:      false,
      sandbox:              false,
      backgroundThrottling: false,  // Keep canvas animation and audio alive
    },
  });

  // Click-through: the overlay should not block the user's mouse interactions
  win.setIgnoreMouseEvents(true, { forward: true });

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

  win.on('closed', () => {
    _overlayWindow  = null;
    _overlayVisible = false;
    _closedCallback?.();
  });

  // Load the main Nova app in wake-overlay mode with retry for Vite startup
  const loadOverlay = () => {
    if (win.isDestroyed()) return;
    if (isDev) {
      win.loadURL('http://localhost:5173/?mode=wake-overlay').catch(() => {
        setTimeout(() => { if (!win.isDestroyed()) loadOverlay(); }, 500);
      });
    } else {
      win.loadFile(path.join(__dirname, '..', '..', 'dist', 'index.html'), {
        query: { mode: 'wake-overlay' },
      }).catch((err) => {
        console.error('[Nova Wake Overlay] Failed to load overlay page:', err.message);
      });
    }
  };

  win.webContents.on('did-fail-load', (event, errorCode) => {
    if (isDev && !win.isDestroyed()) {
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
  if (!_overlayWindow || _overlayWindow.isDestroyed()) return false;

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
  } catch (_) {}

  try {
    _overlayWindow.setAlwaysOnTop(true, 'screen-saver');
    _overlayWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  } catch (_) {}

  _overlayWindow.showInactive();
  _overlayWindow.moveTop();
  _overlayVisible = true;

  // Notify the renderer that the overlay is now visible
  try {
    _overlayWindow.webContents.send('wake-overlay:show', {});
  } catch (_) {}

  return true;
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
  hideWakeOverlay,
  sendToOverlay,
  getWakeOverlayWindow,
  isOverlayVisible,
};
