'use strict';

// Nova's tray and hotkey hide the full app using opacity, not BrowserWindow.hide().
function mainIsVisible(win) {
  return Boolean(win && !win.isDestroyed() && !win.isMinimized() &&
    win.isVisible() && win.getOpacity() > 0);
}

function createWakeVisibility({main, enabled, pause, resume, hideOverlay, releaseCapture}) {
  let listening;
  const allowed = () => enabled() && !mainIsVisible(main());
  function sync(force = false) {
    const next = allowed();
    if (next === listening && !force) return;
    listening = next;
    if (!next) {
      releaseCapture();
      hideOverlay();
      pause();
    } else {
      resume();
    }
  }
  function watch(win) {
    for (const event of ['show','hide','minimize','restore']) {
      win.on(event, () => {
        if (main() !== win || win.isDestroyed()) return;
        sync();
        // On Windows the minimize event can arrive before the native state changes.
        setImmediate(() => { if (main() === win && !win.isDestroyed()) sync(); });
      });
    }
    sync();
  }
  return {allowed, sync, watch};
}

module.exports = {mainIsVisible, createWakeVisibility};
