const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const { managedEnvironment } = require('../desktop/services/managed_environment.cjs');

test('managedEnvironment strips inherited secrets and preserves session controls', () => {
  const dirtyParent = {
    PATH: 'C:\\Windows\\System32',
    NOVA_SESSION_TOKEN: 'sess-secret-123',
    NOVA_USER_DATA: 'C:\\temp\\profile-1',
    NOVA_PERMISSIONS: '{"microphone":true}',
    GROQ_API_KEY: 'gsk_leak',
    GEMINI_API_KEY: 'AIza_leak',
    BRAVE_SEARCH_API_KEY: 'brave_leak',
    CLOUDFLARE_API_TOKEN: 'cf_tok_leak',
    CLOUDFLARE_ACCOUNT_ID: 'cf_acc_leak',
    SUPABASE_SERVICE_ROLE_KEY: 'supa_leak',
    SUPABASE_URL: 'https://example.supabase.co',
    MONGODB_URI: 'mongodb+srv://leak',
    MEMORY_ENCRYPTION_KEY: 'mem_leak',
    HF_TOKEN: 'hf_leak',
    GH_TOKEN: 'ghp_leak',
    GITHUB_TOKEN: 'ghp_leak2',
    VERCEL_TOKEN: 'vercel_leak',
    NOVA_CLOUD_AI_TOKEN: 'gw_tok_leak',
    NOVA_ALLOWED_DEVICES: 'private-list',
    NOVA_REVOKED_DEVICES: 'private-list',
    NOVA_UPDATE_PRIVATE_KEY: 'signing-key',
    OPENAI_MODEL: 'gpt-4o',
    ELEVENLABS_VOICE_ID: 'voice_leak',
  };

  const out = managedEnvironment(dirtyParent, 8123);
  assert.equal(out.NOVA_PORT, '8123');
  assert.equal(out.NOVA_SESSION_TOKEN, 'sess-secret-123');
  assert.equal(out.NOVA_USER_DATA, 'C:\\temp\\profile-1');
  assert.equal(out.NOVA_MANAGED_AI, '1');
  assert.equal(out.NOVA_CLOUD_AI_URL, 'https://nova-ai-blond-pi.vercel.app/api/ai/chat');

  for (const k of [
    'GROQ_API_KEY', 'GEMINI_API_KEY', 'BRAVE_SEARCH_API_KEY', 'CLOUDFLARE_API_TOKEN',
    'CLOUDFLARE_ACCOUNT_ID', 'SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_URL', 'MONGODB_URI',
    'MEMORY_ENCRYPTION_KEY', 'HF_TOKEN', 'GH_TOKEN', 'GITHUB_TOKEN', 'VERCEL_TOKEN',
    'NOVA_CLOUD_AI_TOKEN', 'OPENAI_MODEL', 'ELEVENLABS_VOICE_ID',
    'NOVA_ALLOWED_DEVICES', 'NOVA_REVOKED_DEVICES', 'NOVA_UPDATE_PRIVATE_KEY',
  ]) {
    assert.equal(k in out, false, `Expected ${k} to be stripped`);
  }
});

test('nova_voice_manager does not pollute Electron process.env from backend/.env', (t) => {
  const nvmPath = path.resolve(__dirname, '../desktop/services/nova_voice_manager.cjs');
  const nvm = fs.readFileSync(nvmPath, 'utf8');
  assert.match(nvm, /process\.env\.NOVA_LOAD_DEV_ENV !== '1'/);
  const saved = { GROQ_API_KEY: process.env.GROQ_API_KEY, NOVA_LOAD_DEV_ENV: process.env.NOVA_LOAD_DEV_ENV };
  t.after(() => {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  });
  delete process.env.GROQ_API_KEY;
  delete process.env.NOVA_LOAD_DEV_ENV;
  delete require.cache[require.resolve(nvmPath)];
  require(nvmPath);
  assert.equal(Boolean(process.env.GROQ_API_KEY), false);
});

test('AccountGate removes provider entry UI and exposes DeviceCheck support ID cleanly', () => {
  const gate = fs.readFileSync(path.resolve(__dirname, '../src/AccountGate.jsx'), 'utf8');
  assert.doesNotMatch(gate, /Add your API key|providersSave|AI Providers|Configure Groq|Set API key/i);
  assert.match(gate, /Device ID for Nova support/);
  const desktopMain = fs.readFileSync(path.resolve(__dirname, '../desktop/main/index.cjs'), 'utf8');
  assert.match(desktopMain, /if \(action === 'providersStatus' \|\| action === 'providersSave'\) \{\s*throw Error\('AI access is managed by Nova\.'\);/);
  assert.match(desktopMain, /let quitDispatched = false;/);
});

test('wake_background postWakeTimeout does not duplicate command capture while isTranscribing is active', () => {
  const html = fs.readFileSync(path.resolve(__dirname, '../public/wake_background.html'), 'utf8');
  const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
  assert.ok(scriptMatch);
  assert.match(scriptMatch[1], /if \(session !== activeSessionId \|\| isPaused \|\| isSpeaking \|\| isCapturing \|\| isTranscribing \|\| !pendingWakeCommand\) return;/);
  assert.match(scriptMatch[1], /if \(isCommandMode && pendingWakeCommand\) \{/);
});
