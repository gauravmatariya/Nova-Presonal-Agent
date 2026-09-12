/**
 * display_utils.cjs — Nova Multi-Monitor Display Utilities
 * ─────────────────────────────────────────────────────────
 * Determines the correct monitor for the wake overlay window.
 * Priority: mouse cursor monitor → foreground app monitor → primary.
 */

'use strict';

const { screen } = require('electron');

/**
 * Returns the display that contains the mouse cursor.
 * Falls back to primary display.
 */
function getMouseDisplay() {
  try {
    const point = screen.getCursorScreenPoint();
    const display = screen.getDisplayNearestPoint(point);
    return display || screen.getPrimaryDisplay();
  } catch (_) {
    return screen.getPrimaryDisplay();
  }
}

/**
 * Returns the primary display.
 */
function getPrimaryDisplay() {
  try {
    return screen.getPrimaryDisplay();
  } catch (_) {
    return null;
  }
}

/**
 * Calculates the ideal position for the wake overlay window.
 * Places it at the bottom-center of the target display,
 * respecting the taskbar work area.
 *
 * @param {number} overlayWidth  - Desired overlay width in px
 * @param {number} overlayHeight - Desired overlay height in px
 * @returns {{ x: number, y: number, display: object }}
 */
/**
 * Calculates the ideal safe position for the wake overlay window.
 * Strictly calculates current active screen/workArea and clamps bottom-center.
 *
 * @param {number} overlayWidth  - Desired overlay width in px
 * @param {number} overlayHeight - Desired overlay height in px
 * @param {number} safeBottomMargin - Margin in px above taskbar (default 24)
 * @returns {{ x: number, y: number, display: object }}
 */
function getOverlayPosition(overlayWidth = 540, overlayHeight = 460, safeBottomMargin = 24) {
  const display = getMouseDisplay();
  const { workArea } = display;

  const screenCenterX = workArea.x + (workArea.width / 2);
  const overlayX = Math.round(screenCenterX - (overlayWidth / 2));
  const overlayY = Math.round(workArea.y + workArea.height - overlayHeight - safeBottomMargin);

  // Strictly clamp inside the active monitor bounds
  const clampedX = Math.max(workArea.x, Math.min(overlayX, workArea.x + workArea.width - overlayWidth));
  const clampedY = Math.max(workArea.y, Math.min(overlayY, workArea.y + workArea.height - overlayHeight));

  return {
    x: clampedX,
    y: clampedY,
    display,
  };
}

/**
 * Validates that a window's bounds are visible on at least one active display.
 * If not, returns corrected bounds on the primary display.
 *
 * @param {{ x: number, y: number, width: number, height: number }} bounds
 * @returns {{ x: number, y: number, width: number, height: number }}
 */
function validateBoundsOnDisplays(bounds) {
  try {
    const displays = screen.getAllDisplays();
    const isVisible = displays.some((d) => {
      return (
        bounds.x >= d.bounds.x - 50 &&
        bounds.y >= d.bounds.y - 50 &&
        bounds.x < d.bounds.x + d.bounds.width &&
        bounds.y < d.bounds.y + d.bounds.height
      );
    });

    if (!isVisible) {
      const primary = screen.getPrimaryDisplay();
      const { workArea } = primary;
      return {
        ...bounds,
        x: workArea.x + Math.round((workArea.width - bounds.width) / 2),
        y: workArea.y + Math.round((workArea.height - bounds.height) / 2),
      };
    }
  } catch (_) {
    // ignore
  }
  return bounds;
}

module.exports = {
  getMouseDisplay,
  getPrimaryDisplay,
  getOverlayPosition,
  validateBoundsOnDisplays,
};
