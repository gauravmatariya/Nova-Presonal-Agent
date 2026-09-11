const { app, BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');

app.whenReady().then(async () => {
  const display = screen.getPrimaryDisplay();
  const { workArea } = display;
  const OVERLAY_WIDTH = 540;
  const OVERLAY_HEIGHT = 460;
  const x = Math.round(workArea.x + (workArea.width - OVERLAY_WIDTH) / 2);
  const y = Math.round(workArea.y + workArea.height - OVERLAY_HEIGHT - 30);

  const win = new BrowserWindow({
    width: OVERLAY_WIDTH,
    height: OVERLAY_HEIGHT,
    x,
    y,
    show: false,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    hasShadow: false,
    resizable: false,
    movable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    webPreferences: {
      preload: path.join(__dirname, '..', 'frontend', 'desktop', 'preload', 'index.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      backgroundThrottling: false,
    }
  });

  win.webContents.on('console-message', (e, level, msg) => {
    console.log('[Renderer Console]', msg);
  });

  const overlayHtml = path.join(__dirname, '..', 'frontend', 'public', 'wake_overlay.html');
  await win.loadFile(overlayHtml);

  win.setAlwaysOnTop(true, 'status');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  win.setOpacity(1);
  win.show();
  win.moveTop();

  console.log('Window shown. Bounds:', win.getBounds(), 'isVisible:', win.isVisible());

  setTimeout(async () => {
    try {
      const img = await win.capturePage();
      const outPath = path.join(__dirname, 'wake_overlay_rendered.png');
      fs.writeFileSync(outPath, img.toPNG());
      console.log('SUCCESS! Capture size:', img.getSize(), 'bytes:', img.toPNG().length, 'saved to:', outPath);
    } catch (e) {
      console.error('FAILED:', e);
    }
    win.destroy();
    app.quit();
  }, 1200);
});
