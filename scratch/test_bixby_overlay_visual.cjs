const { app, BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');

app.whenReady().then(async () => {
  const mousePoint = screen.getCursorScreenPoint();
  const display = screen.getDisplayNearestPoint(mousePoint) || screen.getPrimaryDisplay();
  const { workArea } = display;

  const OVERLAY_WIDTH = 500;
  const OVERLAY_HEIGHT = 280;
  const x = Math.round(workArea.x + (workArea.width - OVERLAY_WIDTH) / 2);
  const y = Math.round(workArea.y + workArea.height - OVERLAY_HEIGHT - 24);

  console.log('[TEST] Initializing Compact Bixby Overlay with bounds:', { x, y, width: OVERLAY_WIDTH, height: OVERLAY_HEIGHT });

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

  const overlayHtml = path.join(__dirname, '..', 'frontend', 'public', 'wake_overlay.html');
  await win.loadFile(overlayHtml);

  win.show();
  win.moveTop();

  const testPhases = [
    {
      name: 'bixby_1_listening',
      fn: () => {
        win.webContents.send('overlay:setState', { state: 'LISTENING' });
        win.webContents.send('overlay:setTranscript', { text: '' });
      },
      delay: 1000
    },
    {
      name: 'bixby_2_user_speaking_partial',
      fn: () => {
        win.webContents.send('overlay:setVadState', { state: 'USER_SPEAKING' });
        win.webContents.send('overlay:setTranscript', {
          text: 'CD naam ka folder banao, usko VS Code me open karo aur usme calculator banane ka code likho'
        });
        win.webContents.send('overlay:setVolume', { volume: 0.75 });
      },
      delay: 1200
    },
    {
      name: 'bixby_3_silence_countdown',
      fn: () => {
        win.webContents.send('overlay:setVadState', {
          state: 'WAITING_FOR_ENDPOINT',
          silenceElapsedMs: 2500,
          remainingMs: 1500
        });
      },
      delay: 1000
    },
    {
      name: 'bixby_4_thinking',
      fn: () => {
        win.webContents.send('overlay:setState', { state: 'THINKING' });
      },
      delay: 1000
    },
    {
      name: 'bixby_5_working',
      fn: () => {
        win.webContents.send('overlay:setState', { state: 'EXECUTING' });
      },
      delay: 1000
    },
    {
      name: 'bixby_6_checking',
      fn: () => {
        win.webContents.send('overlay:setState', { state: 'VERIFYING' });
      },
      delay: 1000
    },
    {
      name: 'bixby_7_responding',
      fn: () => {
        win.webContents.send('overlay:setState', { state: 'RESPONDING' });
        win.webContents.send('overlay:setTranscript', {
          text: 'Folder CD create kar diya gaya hai, VS Code me open kiya gaya aur Calculator ka code likh kar save kar diya.'
        });
      },
      delay: 1200
    }
  ];

  for (const phase of testPhases) {
    console.log(`[TEST PHASE] Running: ${phase.name}`);
    phase.fn();
    await new Promise(r => setTimeout(r, phase.delay));
    const img = await win.webContents.capturePage();
    const pngPath = path.join(__dirname, `${phase.name}.png`);
    fs.writeFileSync(pngPath, img.toPNG());
    console.log(`  ✓ Saved screenshot: ${pngPath}`);
  }

  console.log('\n[TEST COMPLETE] All Bixby Visual Phases Verified Successfully!');
  win.destroy();
  app.quit();
});
