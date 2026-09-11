const { app, BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');

app.whenReady().then(async () => {
  const primary = screen.getPrimaryDisplay();
  const mousePoint = screen.getCursorScreenPoint();
  const mouseDisplay = screen.getDisplayNearestPoint(mousePoint);

  const OVERLAY_WIDTH = 480;
  const OVERLAY_HEIGHT = 420;
  const workArea = mouseDisplay.workArea;

  const x = Math.round(workArea.x + (workArea.width - OVERLAY_WIDTH) / 2);
  const y = Math.round(workArea.y + workArea.height - OVERLAY_HEIGHT - 40);

  const finalPos = {
    x: Math.max(workArea.x, x),
    y: Math.max(workArea.y, Math.min(y, workArea.y + workArea.height - OVERLAY_HEIGHT)),
  };

  const report = {
    primary: {
      bounds: primary.bounds,
      workArea: primary.workArea,
      scaleFactor: primary.scaleFactor,
    },
    mouseDisplay: {
      bounds: mouseDisplay.bounds,
      workArea: mouseDisplay.workArea,
      scaleFactor: mouseDisplay.scaleFactor,
    },
    calculatedPos: finalPos,
  };

  // Now create the EXACT BrowserWindow as wake_overlay.cjs
  const win = new BrowserWindow({
    width:       OVERLAY_WIDTH,
    height:      OVERLAY_HEIGHT,
    x:           finalPos.x,
    y:           finalPos.y,
    show:        false,
    frame:       false,
    transparent: true,
    hasShadow:   false,
    resizable:   false,
    movable:     false,
    minimizable: false,
    maximizable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    focusable:   false,
    webPreferences: {
      preload:              path.join(__dirname, 'desktop', 'preload', 'index.cjs'),
      contextIsolation:     true,
      nodeIntegration:      false,
      sandbox:              false,
      backgroundThrottling: false,
    },
  });

  win.setIgnoreMouseEvents(true, { forward: true });

  await win.loadURL('http://localhost:5173/?mode=wake-overlay');

  report.windowCreated = true;
  report.initialVisible = win.isVisible();
  report.initialBounds = win.getBounds();

  // Test showWakeOverlay sequence
  win.setAlwaysOnTop(true, 'screen-saver');
  win.showInactive();
  win.moveTop();

  report.afterShowInactive = {
    isVisible: win.isVisible(),
    bounds: win.getBounds(),
    isAlwaysOnTop: win.isAlwaysOnTop(),
    isDestroyed: win.isDestroyed(),
  };

  // Test win.show()
  win.show();
  report.afterShow = {
    isVisible: win.isVisible(),
    bounds: win.getBounds(),
  };

  fs.writeFileSync('g:/Nova Presonal Agent/test_overlay_report.json', JSON.stringify(report, null, 2));
  console.log('REPORT_WRITTEN');
  setTimeout(() => {
    win.destroy();
    app.quit();
  }, 1000);
});
