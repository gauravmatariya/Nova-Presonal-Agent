/**
 * Automated Test Suite: Frontend & Desktop Voice Identity Audit
 * Validates that desktop, web, and Electron TTS pipelines strictly enforce FEMALE voice identity.
 * Verifies rejection of male voices, elimination of voices[0] and OS default (David) fallbacks.
 */

const fs = require('fs');
const path = require('path');
const assert = require('assert');

console.log('=== STARTING NOVA FEMALE VOICE IDENTITY FRONTEND AUDIT ===\n');

let passedTests = 0;
let totalTests = 0;

function runTest(name, fn) {
  totalTests++;
  try {
    fn();
    console.log(`[PASS] ${name}`);
    passedTests++;
  } catch (err) {
    console.error(`[FAIL] ${name}:`, err.message);
  }
}

// 1. Audit config/novaVoicePolicy.json
runTest('Policy config enforces female gender and lists forbidden male voices', () => {
  const policyPath = path.resolve(__dirname, '..', 'config', 'novaVoicePolicy.json');
  assert(fs.existsSync(policyPath), `Policy file missing at ${policyPath}`);
  const policy = JSON.parse(fs.readFileSync(policyPath, 'utf8'));

  assert.strictEqual(policy.assistant, 'Nova');
  assert.strictEqual(policy.gender, 'female');
  assert(policy.primaryVoice, 'primaryVoice must be configured');
  assert(Array.isArray(policy.fallbackVoices), 'fallbackVoices must be an array');
  assert(policy.fallbackVoices.length > 0, 'fallbackVoices must not be empty');

  // Verify forbidden voices
  const forbidden = (policy.forbiddenVoices || []).map(v => v.toLowerCase());
  assert(forbidden.includes('male'), 'male must be forbidden');
  assert(forbidden.includes('system-default'), 'system-default must be forbidden');
  assert(forbidden.includes('microsoft david desktop'), 'David Desktop must be forbidden');
});

// 2. Audit frontend/desktop/services/nova_voice_manager.cjs
runTest('Desktop NovaVoiceManager strictly validates female voices and rejects male voices', () => {
  const novaVoiceManager = require('./desktop/services/nova_voice_manager.cjs');

  assert.strictEqual(novaVoiceManager.GENDER, 'FEMALE');

  // Female voices must be accepted
  const acceptedFemales = [
    'Microsoft Zira Desktop',
    'Zira',
    'hi-IN-SwaraNeural',
    'en-IN-NeerjaNeural',
    '1OdiWcH5rqjTEaU7fGu0',
    'y42FdFIOJIsfHvVnCQQY',
    'nova',
    'shimmer',
    'alloy'
  ];
  for (const v of acceptedFemales) {
    assert.strictEqual(
      novaVoiceManager.isFemaleVoice(v),
      true,
      `Approved female voice '${v}' was rejected by isFemaleVoice`
    );
  }

  // Male voices must be rejected
  const rejectedMales = [
    'Microsoft David Desktop',
    'David',
    'George',
    'Mark',
    'Richard',
    'Sean',
    'echo',
    'fable',
    'onyx',
    'ash',
    'hi-IN-MadhurNeural',
    'system-default',
    'default',
    'male'
  ];
  for (const v of rejectedMales) {
    assert.strictEqual(
      novaVoiceManager.isFemaleVoice(v),
      false,
      `Male/forbidden voice '${v}' was incorrectly accepted by isFemaleVoice!`
    );
  }
});

// 3. Audit SAPI female fallback script logic in nova_voice_manager.cjs
runTest('Desktop SAPI fallback script strictly selects female voice and exits on failure', () => {
  const novaVoiceManager = require('./desktop/services/nova_voice_manager.cjs');
  const psScript = novaVoiceManager.getSapiFemaleFallbackScript('Test message');

  assert(psScript.includes('System.Speech.Synthesis.SpeechSynthesizer'), 'Must use SpeechSynthesizer');
  assert(psScript.includes("Gender -eq 'Female'"), 'Must filter for Female gender in SAPI');
  assert(psScript.includes('Zira') || psScript.includes('SelectVoice'), 'Must prioritize known female voice');
  assert(psScript.includes('exit 1') || psScript.includes('NO_VALID_FEMALE_VOICE_AVAILABLE'), 'Must exit with error if no female voice');
  assert(!psScript.includes('$synth.Speak($text)\n}'), 'Must not call raw Speak without voice validation');
});

// 4. Audit desktop command_executor.cjs
runTest('Desktop command_executor routes all speech through nova_voice_manager.cjs', () => {
  const cmdExecPath = path.resolve(__dirname, 'desktop', 'services', 'command_executor.cjs');
  const content = fs.readFileSync(cmdExecPath, 'utf8');

  assert(content.includes('nova_voice_manager.cjs'), 'Must import nova_voice_manager.cjs');
  assert(content.includes('speakResponse'), 'Must contain speakResponse method');
  assert(!content.includes('New-Object System.Speech.Synthesis.SpeechSynthesizer'), 'Raw unmanaged SAPI Speak must be removed');
});

// 5. Audit desktopTtsQueue.js
runTest('desktopTtsQueue.js enforces female voice and has NO voices[0] fallback', () => {
  const ttsQueuePath = path.resolve(__dirname, 'src', 'services', 'desktopTtsQueue.js');
  const content = fs.readFileSync(ttsQueuePath, 'utf8');

  assert(!content.includes('selected = voices[0]'), 'voices[0] fallback MUST NOT exist in desktopTtsQueue.js');
  assert(content.includes('FORBIDDEN_MALE_NAMES'), 'FORBIDDEN_MALE_NAMES filter must exist');
  assert(content.includes('isFemaleVoice'), 'isFemaleVoice helper must exist');
  assert(content.includes('NO_VALID_FEMALE_VOICE_AVAILABLE'), 'Must abort with NO_VALID_FEMALE_VOICE_AVAILABLE if no female voice');
});

// 6. Audit frontend voice.js
runTest('voice.js enforces female voice and has NO generic en voice fallback to David', () => {
  const voicePath = path.resolve(__dirname, 'src', 'services', 'voice.js');
  const content = fs.readFileSync(voicePath, 'utf8');

  assert(!content.includes("voices.find(v => v.lang.startsWith('en'))"), 'Generic en voice search (which hits David) MUST be eliminated');
  assert(content.includes('FORBIDDEN_MALE_NAMES'), 'FORBIDDEN_MALE_NAMES filter must exist in voice.js');
  assert(content.includes('isFemaleVoice'), 'isFemaleVoice filter must exist in voice.js');
  assert(content.includes('NO_VALID_FEMALE_VOICE_AVAILABLE'), 'Must abort safely if no female voice is found');
});

console.log(`\n=== RESULTS: ${passedTests} / ${totalTests} TESTS PASSED ===\n`);

if (passedTests !== totalTests) {
  process.exit(1);
}
