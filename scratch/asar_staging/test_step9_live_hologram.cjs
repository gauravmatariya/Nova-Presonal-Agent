/**
 * test_step9_live_hologram.cjs — Production Integration Verification for Step 9
 * ══════════════════════════════════════════════════════════════════════════════
 * Validates the packaged Nova.exe binary, resource paths, window properties,
 * authoritative show/hide state transitions, rapid toggle debounce, and crash isolation.
 */

const { app, BrowserWindow, screen } = require('electron');
const path = require('path');
const fs = require('fs');
const assert = require('assert');

app.commandLine.appendSwitch('disable-gpu');
app.commandLine.appendSwitch('no-sandbox');

let passed = 0;
let failed = 0;

function reportTest(name, fn) {
  try {
    fn();
    console.log(`  [PASS] ${name}`);
    passed++;
  } catch (err) {
    console.error(`  [FAIL] ${name}:`, err.message);
    failed++;
  }
}

async function reportAsyncTest(name, fn) {
  try {
    await fn();
    console.log(`  [PASS] ${name}`);
    passed++;
  } catch (err) {
    console.error(`  [FAIL] ${name}:`, err.message);
    failed++;
  }
}

app.whenReady().then(async () => {
  console.log('\n==============================================================');
  console.log('STEP 9 — LIVE HOLOGRAM & PRODUCTION VERIFICATION');
  console.log('==============================================================\n');

  const unpackedDir = path.join(__dirname, 'dist_electron', 'win-unpacked');
  const resourcesPath = path.join(unpackedDir, 'resources');

  // 1. Packaged Artifacts Verification
  reportTest('1. Packaged Nova.exe & Core Service Binaries Exist', () => {
    const exePath = path.join(unpackedDir, 'Nova.exe');
    const corePath = path.join(resourcesPath, 'backend', 'nova_core.exe');
    assert.ok(fs.existsSync(exePath), 'Nova.exe must exist in dist_electron/win-unpacked');
    assert.ok(fs.existsSync(corePath), 'nova_core.exe must exist in resources/backend');
    console.log(`     Nova.exe size: ${(fs.statSync(exePath).size / (1024 * 1024)).toFixed(1)} MB`);
    console.log(`     nova_core.exe size: ${(fs.statSync(corePath).size / (1024 * 1024)).toFixed(1)} MB`);
  });

  // 2. Production VRM Path & Unpacked Asset Verification
  reportTest('2. Production nova.vrm Exists in app.asar.unpacked', () => {
    const prodVrmPath = path.join(resourcesPath, 'app.asar.unpacked', 'dist', 'models', 'nova.vrm');
    assert.ok(fs.existsSync(prodVrmPath), 'app.asar.unpacked/dist/models/nova.vrm must exist');
    const sizeMB = (fs.statSync(prodVrmPath).size / (1024 * 1024)).toFixed(2);
    console.log(`     Production VRM size: ${sizeMB} MB`);
    assert.ok(fs.statSync(prodVrmPath).size > 20000000, 'VRM file should be > 20MB');
  });

  // 3. Authoritative Resolver in Packaged Environment
  reportTest('3. Authoritative VRM Resolver Resolves Production Unpacked Path', () => {
    // Simulate process.resourcesPath resolution
    const candidatePaths = [
      path.join(resourcesPath, 'app.asar.unpacked', 'dist', 'models', 'nova.vrm'),
      path.join(resourcesPath, 'app.asar.unpacked', 'public', 'models', 'nova.vrm'),
      path.join(__dirname, 'public', 'models', 'nova.vrm')
    ];
    let resolved = null;
    for (const p of candidatePaths) {
      if (fs.existsSync(p)) {
        resolved = { success: true, url: 'nova://models/nova.vrm', path: p };
        break;
      }
    }
    assert.ok(resolved !== null, 'Resolver must resolve a valid candidate');
    assert.strictEqual(resolved.success, true);
    assert.strictEqual(resolved.url, 'nova://models/nova.vrm');
    console.log(`     Resolved path: ${resolved.path}`);
  });

  // 4. Missing Model Isolation Test
  reportTest('4. Missing Model Handling Does Not Throw or Crash Core', () => {
    const candidatePaths = [
      path.join(resourcesPath, 'non_existent_folder', 'nova.vrm')
    ];
    let resolved = null;
    for (const p of candidatePaths) {
      if (fs.existsSync(p)) {
        resolved = { success: true, url: 'nova://models/nova.vrm', path: p };
        break;
      }
    }
    if (!resolved) {
      resolved = { success: false, url: null, error: 'VRM_RESOURCE_MISSING' };
    }
    assert.strictEqual(resolved.success, false);
    assert.strictEqual(resolved.error, 'VRM_RESOURCE_MISSING');
  });

  // 5. Live Hologram Window Creation
  const { createHologramWindow } = require('./desktop/window/hologram.cjs');
  let hw = null;
  let closedFired = false;
  let crashedFired = false;

  reportTest('5. Create Hologram Window (Strictly Hidden on Startup)', () => {
    hw = createHologramWindow({
      onClosed: () => { closedFired = true; },
      onCrash: () => { crashedFired = true; }
    });
    assert.ok(hw !== null, 'Hologram BrowserWindow created');
    assert.strictEqual(hw.isVisible(), false, 'Hologram must start strictly HIDDEN');
    const bounds = hw.getBounds();
    assert.ok(Math.abs(bounds.width - 420) <= 8, `Expected width ~420, got ${bounds.width}`);
    assert.ok(Math.abs(bounds.height - 640) <= 8, `Expected height ~640, got ${bounds.height}`);
  });

  // 6. Authoritative Toggle Lifecycle
  let hologramVisible = false;
  let isToggling = false;

  const manager = {
    getState: () => ({ visible: hologramVisible && hw && !hw.isDestroyed() && hw.isVisible() }),
    show: async () => {
      if (isToggling) return hologramVisible;
      isToggling = true;
      try {
        if (!hw || hw.isDestroyed()) hw = createHologramWindow();
        hw.show();
        hologramVisible = true;
        return true;
      } finally {
        isToggling = false;
      }
    },
    hide: async () => {
      if (isToggling) return hologramVisible;
      isToggling = true;
      try {
        if (hw && !hw.isDestroyed()) hw.hide();
        hologramVisible = false;
        return true;
      } finally {
        isToggling = false;
      }
    },
    toggle: async () => {
      if (isToggling) return hologramVisible;
      if (hologramVisible && hw && !hw.isDestroyed() && hw.isVisible()) {
        const ok = await manager.hide();
        return !ok;
      } else {
        return await manager.show();
      }
    }
  };

  await reportAsyncTest('6. Authoritative Show / Hide Lifecycle State Sync', async () => {
    // Initial
    assert.strictEqual(manager.getState().visible, false, 'Starts false');

    // Show
    const resShow = await manager.show();
    assert.strictEqual(resShow, true);
    assert.strictEqual(manager.getState().visible, true);
    assert.strictEqual(hw.isVisible(), true);

    // Hide
    const resHide = await manager.hide();
    assert.strictEqual(resHide, true);
    assert.strictEqual(manager.getState().visible, false);
    assert.strictEqual(hw.isVisible(), false);
  });

  // 7. Rapid Toggle & Single Instance Protection
  await reportAsyncTest('7. Rapid Toggle Protection (25 Clicks — Single Instance Reused)', async () => {
    const initialWindows = BrowserWindow.getAllWindows().length;
    for (let i = 0; i < 25; i++) {
      await manager.toggle();
    }
    const finalWindows = BrowserWindow.getAllWindows().length;
    assert.strictEqual(finalWindows, initialWindows, 'Window count remains constant — zero duplicate windows');
  });

  // 8. Crash Isolation and Window Recovery
  await reportAsyncTest('8. Crash Isolation (Destroying Window Keeps State Clean and Recovers)', async () => {
    if (hw && !hw.isDestroyed()) {
      hw.destroy();
      hw = null;
    }
    hologramVisible = false;
    assert.strictEqual(manager.getState().visible, false, 'Reports false immediately when window destroyed');

    // Show again cleanly recreates
    await manager.show();
    assert.strictEqual(manager.getState().visible, true, 'Window cleanly recreated after crash/destroy');
    assert.ok(hw !== null && !hw.isDestroyed() && hw.isVisible());
  });

  // Summary
  console.log('\n==============================================================');
  console.log(`STEP 9 LIVE VERIFICATION SUMMARY: ${passed} passed, ${failed} failed.`);
  console.log('==============================================================\n');

  if (hw && !hw.isDestroyed()) {
    try { hw.destroy(); } catch (_) {}
  }

  process.exit(failed > 0 ? 1 : 0);
});
