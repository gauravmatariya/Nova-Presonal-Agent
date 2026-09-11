#!/usr/bin/env node
/**
 * show_nova_wake_ui.cjs — Developer-only trigger for SHOW_NOVA_WAKE_UI
 * ────────────────────────────────────────────────────────────────────
 * Proves the visual system works independently of speech/STT/LLM/agents.
 *
 * Behavior:
 *   - If Nova is already running: sends --show-wake-ui via single-instance
 *     lock, causing the running instance to immediately display the overlay.
 *   - If Nova is not running: launches Nova with --show-wake-ui, which
 *     immediately creates and displays the floating wake overlay on screen.
 */

'use strict';

const { spawn } = require('child_process');
const path = require('path');

const rootDir = path.join(__dirname, '..');
const electronBin = require(path.join(rootDir, 'node_modules', 'electron'));

console.log('====================================================');
console.log('  EXECUTING: SHOW_NOVA_WAKE_UI');
console.log('====================================================');
console.log('[1/2] Invoking Electron with --show-wake-ui flag...');

const child = spawn(electronBin, ['.', '--show-wake-ui'], {
  cwd: rootDir,
  stdio: ['ignore', 'pipe', 'pipe'],
  windowsHide: false,
});

child.stdout.on('data', (d) => {
  const str = d.toString();
  process.stdout.write(str);
  if (str.includes('[OVERLAY_VISIBLE ✓]')) {
    console.log('\n[2/2] SUCCESS: Nova Wake Visual is confirmed VISIBLE on screen!');
  }
});

child.stderr.on('data', (d) => {
  process.stderr.write(d.toString());
});

child.on('error', (err) => {
  console.error('[SHOW_NOVA_WAKE_UI] Launch error:', err.message);
  process.exit(1);
});

child.on('close', (code) => {
  console.log(`[SHOW_NOVA_WAKE_UI] Process exited with code ${code}`);
  process.exit(code || 0);
});
