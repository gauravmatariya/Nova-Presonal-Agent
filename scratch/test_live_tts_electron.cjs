/**
 * test_live_tts_electron.cjs
 * Runs within Electron to verify NovaVoiceManager in real desktop environment.
 */

const { app } = require('electron');
const path = require('path');

const novaVoiceManager = require('../frontend/desktop/services/nova_voice_manager.cjs');
const { createWakeBackgroundWindow, destroyWakeBackgroundWindow } = require('../frontend/desktop/window/wake_background.cjs');

app.whenReady().then(async () => {
  console.log('=== REAL RUNTIME TEST: NOVA DESKTOP VOICE MANAGER ===');

  try {
    // 1. Initialize Wake Background audio host
    console.log('1. Initializing Wake Background audio host window...');
    const bgWin = createWakeBackgroundWindow();

    // Give window 1.5s to load DOM and scripts
    await new Promise(r => setTimeout(r, 1500));
    console.log('2. Background window ready. Visible:', bgWin.isVisible(), '(hidden 1x1 as intended)');

    // 2. Test female voice speech synthesis via NovaVoiceManager
    console.log('3. Triggering canonical NovaVoiceManager.speak...');
    const startTime = Date.now();

    await new Promise((resolve) => {
      novaVoiceManager.speak(
        'Testing Nova canonical female voice architecture. System is operational.',
        () => {
          console.log(`4. Speech completed in ${Date.now() - startTime}ms ✅`);
          resolve();
        }
      );
    });

    console.log('5. Live speech verification successful!');

    // Cleanup
    destroyWakeBackgroundWindow();
    app.quit();
    process.exit(0);

  } catch (err) {
    console.error('LIVE RUNTIME TEST FAILED:', err);
    destroyWakeBackgroundWindow();
    app.quit();
    process.exit(1);
  }
});
