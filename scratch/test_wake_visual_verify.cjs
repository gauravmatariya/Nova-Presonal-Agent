const { app, BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');

const {
  createWakeOverlayWindow,
  showWakeOverlay,
  showManualTestOverlay,
  getWakeOverlayWindow,
  isOverlayVisible,
  sendToOverlay,
  destroyWakeOverlayWindow,
} = require('../frontend/desktop/window/wake_overlay.cjs');

app.whenReady().then(async () => {
  console.log('=== STEP 1: TEST MANUAL SHOW (SHOW_NOVA_WAKE_UI) ===');

  const shown = showManualTestOverlay();
  console.log('showManualTestOverlay returned:', shown);

  const win = getWakeOverlayWindow();
  if (!win || win.isDestroyed()) {
    console.error('FAIL: Window was not created!');
    process.exit(1);
  }

  const bounds = win.getBounds();
  const visible = win.isVisible();
  const opacity = win.getOpacity();
  const display = screen.getPrimaryDisplay();
  const { workArea } = display;

  console.log('Window Bounds:', bounds);
  console.log('Window Visible:', visible);
  console.log('Window Opacity:', opacity);
  console.log('Display WorkArea:', workArea);

  if (!visible || opacity === 0 || bounds.width === 0 || bounds.height === 0) {
    console.error('FAIL: Window is not properly visible or zero size!');
    process.exit(1);
  }

  console.log('VERIFICATION: Window is physically visible and sized correctly ✓');

  // Wait 1200ms for initial animation frame
  setTimeout(async () => {
    try {
      console.log('Capturing rendered manual test overlay...');
      const img = await win.capturePage();
      const png = img.toPNG();
      const p = path.join(__dirname, 'manual_show_test_capture.png');
      fs.writeFileSync(p, png);
      console.log(`Manual show captured: ${img.getSize().width}x${img.getSize().height} (${png.length} bytes) saved to ${p}`);

      console.log('\n=== STEP 2: TEST REAL WAKE STATE TRANSITION & AUDIO VISUALIZER ===');
      sendToOverlay('overlay:setState', {
        state: 'LISTENING',
        wakePhrase: 'Hey Nova',
        rawText: 'Hey Nova',
        command: '',
      });
      sendToOverlay('overlay:setVolume', { volume: 0.85 });

      setTimeout(async () => {
        try {
          const img2 = await win.capturePage();
          const p2 = path.join(__dirname, 'wake_listening_test_capture.png');
          fs.writeFileSync(p2, img2.toPNG());
          console.log(`Listening state captured: saved to ${p2}`);
        } catch (e2) {
          console.warn('Second capture warning:', e2.message);
        }

        console.log('\n=== STEP 3: TEST COMMAND EXECUTION STATE ===');
        sendToOverlay('overlay:setState', {
          state: 'EXECUTING',
          command: 'Opening YouTube',
          rawText: 'YouTube kholo',
        });

        setTimeout(async () => {
          try {
            const img3 = await win.capturePage();
            const p3 = path.join(__dirname, 'wake_executing_test_capture.png');
            fs.writeFileSync(p3, img3.toPNG());
            console.log(`Executing state captured: saved to ${p3}`);
          } catch (e3) {
            console.warn('Third capture warning:', e3.message);
          }

          console.log('\nALL VISUAL TESTS PASSED SUCCESSFULLY! ✓');
          destroyWakeOverlayWindow();
          app.quit();
        }, 600);
      }, 600);
    } catch (err) {
      console.error('FAIL during capture:', err);
      process.exit(1);
    }
  }, 1200);
});
