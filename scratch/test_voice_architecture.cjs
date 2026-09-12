/**
 * test_voice_architecture.cjs
 * Comprehensive test suite for Nova Canonical Female TTS & Puter.js Integration
 */

const assert = require('assert');
const path = require('path');
const fs = require('fs');

console.log('═══════════════════════════════════════════════════════════════');
console.log(' NOVA CANONICAL FEMALE TTS — VERIFICATION SUITE');
console.log('═══════════════════════════════════════════════════════════════\n');

// 1. Load NovaVoiceManager
const vm = require('../frontend/desktop/services/nova_voice_manager.cjs');

console.log('[TEST 1] Canonical Configuration:');
console.log('  Assistant:', vm.VOICE_CONFIG.assistant);
console.log('  Gender:', vm.GENDER);
console.log('  Provider:', vm.VOICE_CONFIG.provider);
console.log('  Model:', vm.VOICE_CONFIG.model);
console.log('  Voice:', vm.VOICE_CONFIG.voice);
console.log('  Language:', vm.VOICE_CONFIG.language);
assert.strictEqual(vm.GENDER, 'FEMALE', 'Gender must be strictly FEMALE');
console.log('  ✅ Configuration check PASSED\n');

// 2. Strict Female Voice Auditing & Male Rejection
console.log('[TEST 2] Strict Female Voice Validation & Male Rejection:');
const testCases = [
  // Approved Female Voices
  { name: 'hi-IN-SwaraNeural', expected: true, reason: 'Edge-TTS Hindi female' },
  { name: 'en-IN-NeerjaNeural', expected: true, reason: 'Edge-TTS Indian English female' },
  { name: 'Microsoft Zira Desktop', expected: true, reason: 'Windows SAPI female' },
  { name: 'nova', expected: true, reason: 'Canonical Nova female voice' },
  { name: 'shimmer', expected: true, reason: 'Approved OpenAI/Puter female voice' },
  { name: 'alloy', expected: true, reason: 'Approved female voice' },
  { name: '1OdiWcH5rqjTEaU7fGu0', expected: true, reason: 'ElevenLabs Nova Primary Female Voice ID' },
  { name: 'y42FdFIOJIsfHvVnCQQY', expected: true, reason: 'ElevenLabs Secondary Female Voice ID' },

  // Forbidden Male Voices
  { name: 'Microsoft David Desktop', expected: false, reason: 'Windows default male voice' },
  { name: 'david', expected: false, reason: 'Forbidden male name' },
  { name: 'male', expected: false, reason: 'Explicit male keyword' },
  { name: 'mark', expected: false, reason: 'Windows male voice' },
  { name: 'george', expected: false, reason: 'Windows male voice' },
  { name: 'hemant', expected: false, reason: 'Windows Indian male voice' },
  { name: 'ravi', expected: false, reason: 'Windows Indian male voice' },
  { name: 'madhur', expected: false, reason: 'Edge-TTS Indian male voice' },
  { name: 'echo', expected: false, reason: 'OpenAI male voice' },
  { name: 'fable', expected: false, reason: 'OpenAI male voice' },
  { name: 'onyx', expected: false, reason: 'OpenAI male voice' },
  { name: 'p236', expected: false, reason: 'VCTK male voice' },
  { name: 'random_unknown_male_default', expected: false, reason: 'Unverified voice' },
];

let rejectedCount = 0;
let approvedCount = 0;

for (const tc of testCases) {
  const result = vm.isFemaleVoice(tc.name);
  assert.strictEqual(
    result,
    tc.expected,
    `Voice '${tc.name}' check failed! Expected ${tc.expected} (${tc.reason})`
  );
  if (result) approvedCount++;
  else rejectedCount++;
  console.log(`  ${result ? '✓ PASS (Approved)' : '✗ REJECTED (Zero male)'}: ${tc.name} (${tc.reason})`);
}
console.log(`  ✅ All ${testCases.length} voice assertions passed (${approvedCount} approved, ${rejectedCount} forbidden)\n`);

// 3. SAPI Female Fallback Script Hard-Lock Test
console.log('[TEST 3] Windows SAPI Female Script Hard-Lock:');
const sapiScript = vm.getSapiFemaleFallbackScript('Nova test script');
assert.ok(sapiScript.includes('NOVA FEMALE VOICE UNAVAILABLE'), 'Must contain safe error message');
assert.ok(sapiScript.includes('$femaleVoice'), 'Must select verified female voice');
assert.ok(sapiScript.includes('-notlike \'*David*\''), 'Must strictly reject Microsoft David');
assert.ok(sapiScript.includes('-notlike \'*Mark*\''), 'Must strictly reject Microsoft Mark');
assert.ok(sapiScript.includes('-notlike \'*George*\''), 'Must strictly reject Microsoft George');
assert.ok(sapiScript.includes('-notlike \'*Hemant*\''), 'Must strictly reject Microsoft Hemant');
assert.ok(sapiScript.includes('-notlike \'*Ravi*\''), 'Must strictly reject Microsoft Ravi');
console.log('  ✅ SAPI female fallback script correctly hard-locks female and rejects male\n');

// 4. Verification of HTML Templates and Puter.js Inclusion
console.log('[TEST 4] Puter.js Inclusions in Wake Background:');
const publicHtml = fs.readFileSync(path.resolve(__dirname, '../frontend/public/wake_background.html'), 'utf8');
assert.ok(publicHtml.includes('https://js.puter.com/v2/'), 'wake_background.html must include Puter.js v2 SDK');
assert.ok(publicHtml.includes('ensurePuterLoaded'), 'wake_background.html must have ensurePuterLoaded');
assert.ok(publicHtml.includes('checkFemaleVoiceStrict'), 'wake_background.html must enforce checkFemaleVoiceStrict');
assert.ok(publicHtml.includes('tts:puter-speak'), 'wake_background.html must listen for tts:puter-speak');
assert.ok(publicHtml.includes('tts:stop'), 'wake_background.html must support barge-in tts:stop');
assert.ok(publicHtml.includes('tts:audio-amplitude'), 'wake_background.html must stream audio amplitude');
console.log('  ✅ wake_background.html verified with Puter SDK, AEC guard, and amplitude telemetry\n');

// 5. Verification of IPC Registration
console.log('[TEST 5] IPC Registration in desktop/ipc/index.cjs:');
const ipcCjs = fs.readFileSync(path.resolve(__dirname, '../frontend/desktop/ipc/index.cjs'), 'utf8');
assert.ok(ipcCjs.includes("ipcMain.handle('tts:speak'"), 'Must register tts:speak');
assert.ok(ipcCjs.includes("ipcMain.on('tts:stop'"), 'Must register tts:stop');
assert.ok(ipcCjs.includes("ipcMain.on('tts:puter-speak-done'"), 'Must register tts:puter-speak-done');
assert.ok(ipcCjs.includes("ipcMain.on('tts:puter-speak-error'"), 'Must register tts:puter-speak-error');
assert.ok(ipcCjs.includes("ipcMain.on('tts:audio-amplitude'"), 'Must register tts:audio-amplitude');
console.log('  ✅ desktop/ipc/index.cjs registered all canonical TTS channels\n');

// 6. Verification of Renderer Voice Service
console.log('[TEST 6] Renderer voice.js Electron Delegation:');
const voiceJs = fs.readFileSync(path.resolve(__dirname, '../frontend/src/services/voice.js'), 'utf8');
assert.ok(voiceJs.includes('window.electronAPI.speak'), 'Renderer must route through canonical electronAPI.speak');
assert.ok(voiceJs.includes('window.electronAPI.stopSpeech'), 'Renderer must route stop through electronAPI.stopSpeech');
assert.ok(voiceJs.includes('FORBIDDEN_MALE_NAMES'), 'Renderer must have FORBIDDEN_MALE_NAMES');
console.log('  ✅ Renderer voice.js properly unifies behind NovaVoiceManager with zero male fallback\n');

console.log('═══════════════════════════════════════════════════════════════');
console.log(' ALL 6 UNIT AND ARCHITECTURAL TESTS PASSED! ✅');
console.log('═══════════════════════════════════════════════════════════════');
