/**
 * test_puter_provider_live.cjs
 * Tests Puter provider explicitly in Electron with full IPC registration.
 */

const { app } = require('electron');
const novaVoiceManager = require('../frontend/desktop/services/nova_voice_manager.cjs');
const { registerIpcHandlers } = require('../frontend/desktop/ipc/index.cjs');
const { createWakeBackgroundWindow, destroyWakeBackgroundWindow } = require('../frontend/desktop/window/wake_background.cjs');

app.whenReady().then(async () => {
  console.log('=== REAL RUNTIME TEST: PUTER PROVIDER EXPLICIT ===');

  try {
    // Register canonical IPC handlers
    registerIpcHandlers();

    const bgWin = createWakeBackgroundWindow();
    await new Promise(r => setTimeout(r, 2000));

    console.log('Testing speak with provider: "puter", voice: "nova"...');
    await new Promise((resolve) => {
      novaVoiceManager.speak(
        'Hello, I am Nova. Testing Puter provider integration.',
        () => {
          console.log('Puter provider test cycle complete ✅');
          resolve();
        },
        { provider: 'puter', voice: 'nova' }
      );
    });

    console.log('Testing male voice rejection on Puter adapter (voice: "david")...');
    const maleRejected = !novaVoiceManager.isFemaleVoice('david');
    console.log('David rejected by isFemaleVoice:', maleRejected);

    destroyWakeBackgroundWindow();
    app.quit();
    process.exit(0);

  } catch (err) {
    console.error('Test error:', err);
    destroyWakeBackgroundWindow();
    app.quit();
    process.exit(1);
  }
});
