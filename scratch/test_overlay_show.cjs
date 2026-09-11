const { app, BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');

app.whenReady().then(async () => {
  const displays = screen.getAllDisplays();
  console.log('Displays count:', displays.length);
  displays.forEach((d, i) => {
    console.log(`Display ${i}: bounds=${JSON.stringify(d.bounds)} workArea=${JSON.stringify(d.workArea)} scaleFactor=${d.scaleFactor}`);
  });

  const mousePoint = screen.getCursorScreenPoint();
  const display = screen.getDisplayNearestPoint(mousePoint) || screen.getPrimaryDisplay();
  const { workArea } = display;
  console.log('Active display workArea:', workArea);

  const OVERLAY_WIDTH = 540;
  const OVERLAY_HEIGHT = 460;
  const x = Math.round(workArea.x + (workArea.width - OVERLAY_WIDTH) / 2);
  const y = Math.round(workArea.y + workArea.height - OVERLAY_HEIGHT - 30);

  console.log('Computed bounds:', { x, y, width: OVERLAY_WIDTH, height: OVERLAY_HEIGHT });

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
    },
  });

  win.webContents.on('console-message', (e, level, msg) => {
    console.log('[Renderer Console]', msg);
  });

  win.webContents.on('did-finish-load', () => {
    console.log('[did-finish-load] Page loaded');
  });

  const overlayHtml = path.join(__dirname, '..', 'frontend', 'public', 'wake_overlay.html');
  console.log('Loading HTML:', overlayHtml);
  await win.loadFile(overlayHtml);

  // Show window
  win.setAlwaysOnTop(true, 'status');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  win.setOpacity(1);
  win.show();
  win.moveTop();

  console.log('Window status after show:');
  console.log('isVisible:', win.isVisible());
  console.log('bounds:', win.getBounds());
  console.log('opacity:', win.getOpacity());
  console.log('isDestroyed:', win.isDestroyed());

  // Wait 1.5s then capture page
  setTimeout(async () => {
    try {
      const img = await win.webContents.capturePage();
      const png = img.toPNG();
      const outPath = path.join(__dirname, 'overlay_probe_result.png');
      fs.writeFileSync(outPath, png);
      console.log(`Captured screenshot: size=${img.getSize().width}x${img.getSize().height}, bytes=${png.length}, saved to ${outPath}`);
    } catch (e) {
      console.error('Capture error:', e);
    }

    setTimeout(() => {
      win.destroy();
      app.quit();
    }, 1500);
  }, 1500);
});
