'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { randomUUID, createHash } = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');

const SUPPORTED_PROVIDER_KEYS = [
  'GROQ_API_KEY',
  'GEMINI_API_KEY',
  'OPENAI_API_KEY',
  'DEEPSEEK_API_KEY',
  'OPENROUTER_API_KEY',
  'CLOUDFLARE_ACCOUNT_ID',
  'CLOUDFLARE_API_KEY',
  'NVIDIA_API_KEY',
  'BRAVE_API_KEY',
  'TAVILY_API_KEY',
  'ELEVENLABS_API_KEY',
];

const CHAT_ID_RE = /^CHAT_[a-f0-9-]{36}$/i;

function isValidHistorySchema(value) {
  if (!value || typeof value !== 'object') return false;
  if (value.version !== 1 || !Array.isArray(value.conversations)) return false;
  if (!value.conversations.every((c) => (
    c &&
    typeof c === 'object' &&
    CHAT_ID_RE.test(c.id || '') &&
    typeof c.title === 'string' &&
    Array.isArray(c.messages) &&
    c.messages.every((m) => m && typeof m.text === 'string')
  ))) return false;
  return value.conversations.some((c) => c.id === value.activeId);
}

function deterministicChatId(rawSession) {
  const hex = createHash('sha256').update('nova-session:' + String(rawSession || '')).digest('hex');
  return 'CHAT_' + [
    hex.slice(0, 8),
    hex.slice(8, 12),
    '4' + hex.slice(13, 16),
    '8' + hex.slice(17, 20),
    hex.slice(20, 32),
  ].join('-');
}

function inspectMemoryDb(dbPath) {
  if (!dbPath || !fs.existsSync(dbPath)) {
    return { exists: false, sessionCount: 0, messageCount: 0 };
  }
  let db;
  try {
    db = new DatabaseSync(dbPath, { readOnly: true });
    const hasMessages = db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'").get();
    if (!hasMessages) return { exists: true, sessionCount: 0, messageCount: 0 };
    const row = db.prepare('SELECT COUNT(*) AS msgCount, COUNT(DISTINCT session) AS sessCount FROM messages').get();
    return {
      exists: true,
      sessionCount: Number(row?.sessCount || 0),
      messageCount: Number(row?.msgCount || 0),
    };
  } catch {
    return { exists: true, sessionCount: 0, messageCount: 0, error: true };
  } finally {
    try { db?.close(); } catch {}
  }
}

function buildHistoryFromSqlite(dbPath) {
  if (!dbPath || !fs.existsSync(dbPath)) {
    throw Object.assign(new Error('Local memory database was not found for this profile.'), { code: 'NOVA_DB_MISSING' });
  }
  const db = new DatabaseSync(dbPath, { readOnly: true });
  try {
    const hasMessages = db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'").get();
    if (!hasMessages) {
      throw Object.assign(new Error('No messages table found in local memory database.'), { code: 'NOVA_DB_EMPTY' });
    }
    const rows = db.prepare('SELECT id, session, content, role, timestamp FROM messages ORDER BY timestamp ASC, id ASC').all();
    const groups = new Map();
    const sessionMapping = new Map();

    for (const row of rows) {
      const rawSession = String(row.session || 'default');
      if (!sessionMapping.has(rawSession)) {
        sessionMapping.set(rawSession, CHAT_ID_RE.test(rawSession) ? rawSession : deterministicChatId(rawSession));
      }
      const chatId = sessionMapping.get(rawSession);
      if (!groups.has(chatId)) {
        groups.set(chatId, {
          id: chatId,
          title: '',
          messages: [],
          updatedAt: 0,
          pinned: false,
          archived: false,
        });
      }
      const chat = groups.get(chatId);
      const text = typeof row.content === 'string' ? row.content : String(row.content ?? '');
      const role = row.role === 'assistant' ? 'nova' : 'user';
      if (!chat.title && role === 'user' && text.trim()) {
        chat.title = text.trim().replace(/\s+/g, ' ').slice(0, 72);
      }
      const tsMs = row.timestamp != null && !Number.isNaN(Number(row.timestamp))
        ? Math.round(Number(row.timestamp) * 1000)
        : Date.now();
      chat.updatedAt = Math.max(chat.updatedAt || 0, tsMs);
      chat.messages.push({
        id: randomUUID(),
        role,
        text,
      });
    }

    const conversations = [];
    const activeId = 'CHAT_' + randomUUID();
    conversations.push({
      id: activeId,
      title: 'New chat',
      updatedAt: Date.now(),
      messages: [],
      archived: false,
      pinned: false,
    });

    for (const chat of groups.values()) {
      if (!chat.title) chat.title = 'Previous chat';
      if (!chat.updatedAt) chat.updatedAt = Date.now();
      conversations.push(chat);
    }

    const data = { version: 1, activeId, conversations };
    if (!isValidHistorySchema(data)) {
      throw Object.assign(new Error('Recovered history failed schema validation.'), { code: 'NOVA_HISTORY_INVALID' });
    }

    return {
      data,
      sessionCount: groups.size,
      messageCount: rows.length,
    };
  } finally {
    try { db.close(); } catch {}
  }
}

function makeCodedError(code, message, extra = {}) {
  const err = new Error(`[${code}] ${message}`);
  err.code = code;
  Object.assign(err, extra);
  return err;
}

function backupFileIfPresent(filePath, backupRoot, filename) {
  if (!filePath || !fs.existsSync(filePath)) return null;
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const targetDir = path.join(backupRoot, `recovery-${stamp}`);
  fs.mkdirSync(targetDir, { recursive: true });
  const dest = path.join(targetDir, filename);
  fs.copyFileSync(filePath, dest);
  return dest;
}

function writeEncryptedJsonVerified(filePath, obj, safeStorage) {
  if (!safeStorage?.isEncryptionAvailable?.()) {
    throw makeCodedError('NOVA_STORAGE_UNAVAILABLE', 'Windows secure storage is unavailable in this environment.');
  }
  const json = JSON.stringify(obj);
  const encrypted = safeStorage.encryptString(json);
  const pending = filePath + '.pending';
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(pending, encrypted);
  const verified = safeStorage.decryptString(fs.readFileSync(pending));
  if (verified !== json) {
    try { fs.unlinkSync(pending); } catch {}
    throw makeCodedError('NOVA_ENCRYPT_VERIFY_FAILED', 'Encrypted storage verification failed.');
  }
  fs.renameSync(pending, filePath);
}

async function loadEncryptedHistory({ file, dbPath, safeStorage }) {
  if (!safeStorage?.isEncryptionAvailable?.()) {
    const dbInfo = inspectMemoryDb(dbPath);
    throw makeCodedError(
      'NOVA_STORAGE_UNAVAILABLE',
      `Windows secure storage is unavailable. recoverable=${dbInfo.sessionCount}`,
      { dbInfo }
    );
  }
  if (!fs.existsSync(file)) {
    const dbInfo = inspectMemoryDb(dbPath);
    if (dbInfo.sessionCount > 0) {
      const built = buildHistoryFromSqlite(dbPath);
      writeEncryptedJsonVerified(file, built.data, safeStorage);
      return built.data;
    }
    return null;
  }

  let rawBytes;
  try {
    rawBytes = await fs.promises.readFile(file);
  } catch (err) {
    const dbInfo = inspectMemoryDb(dbPath);
    throw makeCodedError(
      'NOVA_HISTORY_READ',
      `Could not read local chat history file. recoverable=${dbInfo.sessionCount}`,
      { dbInfo, cause: err }
    );
  }

  let decrypted;
  try {
    decrypted = safeStorage.decryptString(rawBytes);
  } catch (err) {
    const dbInfo = inspectMemoryDb(dbPath);
    throw makeCodedError(
      'NOVA_HISTORY_DECRYPT',
      `Encrypted chat history belongs to another storage context or could not be unlocked. recoverable=${dbInfo.sessionCount}`,
      { dbInfo, cause: err }
    );
  }

  let parsed;
  try {
    parsed = JSON.parse(decrypted);
  } catch (err) {
    const dbInfo = inspectMemoryDb(dbPath);
    throw makeCodedError(
      'NOVA_HISTORY_CORRUPT',
      `Chat history data is corrupted and could not be parsed. recoverable=${dbInfo.sessionCount}`,
      { dbInfo, cause: err }
    );
  }

  if (!isValidHistorySchema(parsed)) {
    const dbInfo = inspectMemoryDb(dbPath);
    throw makeCodedError(
      'NOVA_HISTORY_CORRUPT',
      `Chat history structure is invalid or incomplete. recoverable=${dbInfo.sessionCount}`,
      { dbInfo }
    );
  }

  return parsed;
}

function recoverHistoryFromSqlite({ file, dbPath, backupDir, safeStorage }) {
  if (!safeStorage?.isEncryptionAvailable?.()) {
    throw makeCodedError('NOVA_STORAGE_UNAVAILABLE', 'Windows secure storage is unavailable.');
  }
  const backupPath = backupFileIfPresent(file, backupDir || path.dirname(file), 'history.bin');
  const built = buildHistoryFromSqlite(dbPath);
  writeEncryptedJsonVerified(file, built.data, safeStorage);
  return {
    recovered: true,
    backupPath,
    sessionCount: built.sessionCount,
    messageCount: built.messageCount,
    data: built.data,
  };
}

function inspectProviders({ file, safeStorage }) {
  const hasFile = Boolean(file && fs.existsSync(file));
  if (!hasFile) {
    return {
      hasFile: false,
      unlocked: true,
      unlockFailed: false,
      credentials: {},
      configuredProviders: [],
      supportedProviders: SUPPORTED_PROVIDER_KEYS,
    };
  }
  if (!safeStorage?.isEncryptionAvailable?.()) {
    return {
      hasFile: true,
      unlocked: false,
      unlockFailed: true,
      credentials: {},
      configuredProviders: [],
      supportedProviders: SUPPORTED_PROVIDER_KEYS,
    };
  }
  try {
    const raw = safeStorage.decryptString(fs.readFileSync(file));
    const parsed = JSON.parse(raw);
    const clean = {};
    for (const key of SUPPORTED_PROVIDER_KEYS) {
      if (typeof parsed?.[key] === 'string' && parsed[key].trim()) {
        clean[key] = parsed[key].trim();
      }
    }
    return {
      hasFile: true,
      unlocked: true,
      unlockFailed: false,
      credentials: clean,
      configuredProviders: Object.keys(clean),
      supportedProviders: SUPPORTED_PROVIDER_KEYS,
    };
  } catch {
    return {
      hasFile: true,
      unlocked: false,
      unlockFailed: true,
      credentials: {},
      configuredProviders: [],
      supportedProviders: SUPPORTED_PROVIDER_KEYS,
    };
  }
}

function saveProviders({ file, backupDir, safeStorage, keys = {}, clearKeys = [] }) {
  if (!safeStorage?.isEncryptionAvailable?.()) {
    throw makeCodedError('NOVA_STORAGE_UNAVAILABLE', 'Windows secure storage is unavailable.');
  }
  const state = inspectProviders({ file, safeStorage });
  if (state.unlockFailed && fs.existsSync(file)) {
    backupFileIfPresent(file, backupDir || path.dirname(file), 'providers.bin');
  }
  const next = { ...state.credentials };
  if (Array.isArray(clearKeys)) {
    for (const key of clearKeys) {
      if (SUPPORTED_PROVIDER_KEYS.includes(key)) delete next[key];
    }
  }
  if (keys && typeof keys === 'object') {
    for (const [key, val] of Object.entries(keys)) {
      if (!SUPPORTED_PROVIDER_KEYS.includes(key)) continue;
      if (typeof val === 'string' && val.trim()) {
        next[key] = val.trim();
      }
    }
  }
  writeEncryptedJsonVerified(file, next, safeStorage);
  return {
    hasFile: true,
    unlocked: true,
    unlockFailed: false,
    credentials: next,
    configuredProviders: Object.keys(next),
    supportedProviders: SUPPORTED_PROVIDER_KEYS,
  };
}

module.exports = {
  SUPPORTED_PROVIDER_KEYS,
  isValidHistorySchema,
  inspectMemoryDb,
  buildHistoryFromSqlite,
  loadEncryptedHistory,
  recoverHistoryFromSqlite,
  inspectProviders,
  saveProviders,
  writeEncryptedJsonVerified,
};
