import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync, readFileSync, existsSync, readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DatabaseSync } from 'node:sqlite';

const require = createRequire(import.meta.url);
const {
  buildHistoryFromSqlite,
  loadEncryptedHistory,
  recoverHistoryFromSqlite,
  inspectProviders,
  saveProviders,
} = require('../desktop/services/history_recovery.cjs');

const makeStorage = (salt = 'ctxA') => ({
  isEncryptionAvailable: () => true,
  encryptString: (text) => Buffer.from(salt + ':' + Buffer.from(text, 'utf8').toString('base64'), 'utf8'),
  decryptString: (buf) => {
    const raw = Buffer.from(buf).toString('utf8');
    if (!raw.startsWith(salt + ':')) throw new Error('Ciphertext failed to decrypt');
    return Buffer.from(raw.slice(salt.length + 1), 'base64').toString('utf8');
  },
});

function createTempDir(t) {
  const tmpBase = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'scratch', 'tmp');
  mkdirSync(tmpBase, { recursive: true });
  const dir = mkdtempSync(join(tmpBase, 'hist-rec-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function seedMemoryDb(dbPath) {
  const db = new DatabaseSync(dbPath);
  db.exec(`
    CREATE TABLE messages(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      session TEXT NOT NULL,
      role TEXT NOT NULL,
      content TEXT NOT NULL,
      timestamp REAL NOT NULL
    );
  `);
  const s1 = 'CHAT_11111111-1111-4111-8111-111111111111';
  const s2 = 'CHAT_22222222-2222-4222-8222-222222222222';
  db.prepare('INSERT INTO messages(session, role, content, timestamp) VALUES(?,?,?,?)')
    .run(s1, 'user', 'Build a coffee website', 1700000001);
  db.prepare('INSERT INTO messages(session, role, content, timestamp) VALUES(?,?,?,?)')
    .run(s1, 'assistant', 'Coffee website created.', 1700000002);
  db.prepare('INSERT INTO messages(session, role, content, timestamp) VALUES(?,?,?,?)')
    .run(s2, 'user', 'India match kaun jeeta', 1700000100);
  db.close();
  return { s1, s2 };
}

test('loadEncryptedHistory refuses to overwrite history.bin when encrypted with wrong context', async (t) => {
  const dir = createTempDir(t);
  const dbPath = join(dir, 'nova_memory.db');
  const file = join(dir, 'history.bin');
  seedMemoryDb(dbPath);

  const oldStorage = makeStorage('wrongCtx');
  const runtimeStorage = makeStorage('runtimeCtx');
  const built = buildHistoryFromSqlite(dbPath);
  const originalEncrypted = oldStorage.encryptString(JSON.stringify(built.data));
  writeFileSync(file, originalEncrypted);

  await assert.rejects(
    () => loadEncryptedHistory({ file, dbPath, safeStorage: runtimeStorage }),
    /\[NOVA_HISTORY_DECRYPT\].*recoverable=2/
  );
  // Original undecryptable file MUST remain completely untouched!
  assert.deepEqual(readFileSync(file), originalEncrypted);
});

test('recoverHistoryFromSqlite backs up undecryptable history.bin and restores all DB sessions cleanly', async (t) => {
  const dir = createTempDir(t);
  const dbPath = join(dir, 'nova_memory.db');
  const file = join(dir, 'history.bin');
  const { s1, s2 } = seedMemoryDb(dbPath);

  const oldBytes = Buffer.from('corrupt-or-foreign-ciphertext');
  writeFileSync(file, oldBytes);

  const runtimeStorage = makeStorage('runtimeCtx');
  const res = recoverHistoryFromSqlite({ file, dbPath, backupDir: dir, safeStorage: runtimeStorage });
  assert.equal(res.recovered, true);
  assert.equal(res.sessionCount, 2);
  assert.equal(res.messageCount, 3);
  assert.ok(existsSync(res.backupPath));
  assert.deepEqual(readFileSync(res.backupPath), oldBytes);

  const loaded = await loadEncryptedHistory({ file, dbPath, safeStorage: runtimeStorage });
  assert.equal(loaded.conversations.length, 3); // 1 new draft + 2 recovered chats
  assert.ok(loaded.conversations.some((c) => c.id === s1 && c.messages.length === 2));
  assert.ok(loaded.conversations.some((c) => c.id === s2 && c.title === 'India match kaun jeeta'));
});

test('providers inspection and save preserve security, never leak values, and recover from wrong context', (t) => {
  const dir = createTempDir(t);
  const file = join(dir, 'providers.bin');
  const oldStorage = makeStorage('wrongCtx');
  const runtimeStorage = makeStorage('runtimeCtx');

  writeFileSync(file, oldStorage.encryptString(JSON.stringify({ GROQ_API_KEY: 'secret-old' })));
  const before = inspectProviders({ file, safeStorage: runtimeStorage });
  assert.equal(before.unlockFailed, true);
  assert.deepEqual(before.configuredProviders, []);

  const after = saveProviders({
    file,
    backupDir: dir,
    safeStorage: runtimeStorage,
    keys: { GROQ_API_KEY: 'new-key-val', IGNORED_KEY: 'nope' },
  });
  assert.equal(after.unlockFailed, false);
  assert.deepEqual(after.configuredProviders, ['GROQ_API_KEY']);
  assert.ok(readdirSync(dir).some((d) => d.startsWith('recovery-')));

  const recheck = inspectProviders({ file, safeStorage: runtimeStorage });
  assert.equal(recheck.unlocked, true);
  assert.deepEqual(recheck.configuredProviders, ['GROQ_API_KEY']);
});
