'use strict';
// Main-process only. This store never opens conversation or workspace databases.
const {DatabaseSync} = require('node:sqlite');
const {mkdirSync} = require('node:fs');
const path = require('node:path');
const {randomBytes,randomUUID,scrypt,createHash,timingSafeEqual} = require('node:crypto');
const derive = require('node:util').promisify(scrypt);
const DAY = 86400000;
const PERMISSIONS = ['microphone','cloudSpeech','files','screen','automation','background','startup','notifications'];
const digest = value => createHash('sha256').update(value).digest('hex');

function loginDigest(value) {
  if (typeof value !== 'string' || value.length > 254) throw Error('Enter an email or mobile number.');
  const login = value.trim().toLowerCase();
  if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(login)) return digest('email:'+login);
  const phone = login.replace(/[ ()-]/g,'');
  if (/^\+?\d{7,15}$/.test(phone)) return digest('phone:'+phone.replace(/^\+/,''));
  throw Error('Enter an email or mobile number.');
}

async function passwordHash(value, salt, min = 10) {
  if (typeof value !== 'string' || value.trim().length < min || value.length > 128)
    throw Error('Choose a password with '+min+' to 128 characters.');
  return derive(value,salt,64,{N:32768,r:8,p:3,maxmem:64*1024*1024});
}

function openStore(dir) {
  mkdirSync(dir,{recursive:true,mode:0o700});
  const db = new DatabaseSync(path.join(dir,'accounts.sqlite'));
  db.exec(`
    PRAGMA busy_timeout=5000;
    PRAGMA secure_delete=ON;
    CREATE TABLE IF NOT EXISTS accounts(
      id TEXT PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','owner')),
      salt TEXT NOT NULL, verifier BLOB NOT NULL, recovery TEXT,
      permissions TEXT, suspended INTEGER NOT NULL DEFAULT 0,
      created INTEGER NOT NULL, active INTEGER, revision INTEGER NOT NULL DEFAULT 0,
      failures INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0
    ) STRICT;
    CREATE UNIQUE INDEX IF NOT EXISTS single_owner ON accounts(role) WHERE role='owner';
    CREATE TABLE IF NOT EXISTS remembered(
      slot INTEGER PRIMARY KEY CHECK(slot=1), id TEXT NOT NULL, revision INTEGER NOT NULL,
      expires INTEGER NOT NULL, token_hash TEXT NOT NULL, sealed BLOB NOT NULL
    ) STRICT;
  `);
  return db;
}

function createAccounts({dir,safeStorage}) {
  const db = openStore(dir);
  let current = null, restored = false, chain = Promise.resolve();
  const run = (q,...args) => db.prepare(q).run(...args);
  const get = (q,...args) => db.prepare(q).get(...args);
  const sealAvailable = () => safeStorage?.isEncryptionAvailable() &&
    (process.platform !== 'linux' || safeStorage.getSelectedStorageBackend?.() !== 'basic_text');
  const publicUser = row => row ? {id:row.id,name:row.name,role:row.role,
    permissions:row.permissions ? JSON.parse(row.permissions) : null} : null;
  function logout() {
    current = null;
    restored = true;
    run('DELETE FROM remembered');
    return null;
  }
  function session() {
    const now = Date.now();
    if (!restored) {
      restored = true;
      const row = get('SELECT * FROM remembered WHERE slot=1');
      if (row) {
        try {
          if (row.expires > now && sealAvailable()) {
            const info = JSON.parse(safeStorage.decryptString(Buffer.from(row.sealed)));
            if (info.id === row.id && info.revision === row.revision &&
                info.expires === row.expires && digest(info.token) === row.token_hash) current = info;
          }
        } catch { /* OS account changed or session corrupted. Require fresh credentials. */ }
        if (!current) return logout();
      }
    }
    if (!current) return null;
    if (current.expires <= now) return logout();
    const user = get('SELECT * FROM accounts WHERE id=? AND revision=? AND suspended=0',current.id,current.revision);
    if (!user) return logout();
    if (!user.active || now-user.active > 60000) run('UPDATE accounts SET active=? WHERE id=?',now,user.id);
    return publicUser(user);
  }
  function enter(row,remember) {
    const now = Date.now();
    const entry = {id:row.id,revision:row.revision,expires:now+30*DAY,token:randomBytes(32).toString('hex')};
    let sealed;
    if (remember === true) {
      if (!sealAvailable()) throw Error('Secure storage unavailable. Turn off Remember Me.');
      sealed = safeStorage.encryptString(JSON.stringify(entry));
    }
    run('DELETE FROM remembered');
    if (sealed) run('INSERT INTO remembered VALUES(1,?,?,?,?,?)',
      row.id,row.revision,entry.expires,digest(entry.token),sealed);
    run('UPDATE accounts SET active=?,failures=0,locked_until=0 WHERE id=?',now,row.id);
    current = entry;
    restored = true;
    return publicUser(row);
  }
  function stats() {
    const now = Date.now(), start = new Date(now).setHours(0,0,0,0);
    const accounts = db.prepare('SELECT id, role, suspended, created AS createdAt, active AS lastActive FROM accounts ORDER BY created DESC').all()
      .map(row=>({...row,suspended:Boolean(row.suspended)}));
    const activeSince = date => accounts.filter(row=>row.lastActive >= date).length;
    const growth = db.prepare("SELECT date(created/1000,'unixepoch','localtime') AS date, count(*) AS count FROM accounts GROUP BY 1 ORDER BY 1").all();
    const storageBytes = get('SELECT page_count*page_size AS bytes FROM pragma_page_count(),pragma_page_size()').bytes;
    return {accounts, total:accounts.length,online:current ? 1 : 0,daily:activeSince(start),
      weekly:activeSince(now-7*DAY),monthly:activeSince(now-30*DAY),installations:1,
      newToday:accounts.filter(row=>row.createdAt>=start).length,storageBytes,growth};
  }
  function recordFailure(row) {
    if (row) run('UPDATE accounts SET failures=(failures+1)%5,locked_until=CASE WHEN failures>=4 THEN ? ELSE 0 END WHERE id=? AND revision=?',
      Date.now()+60000,row.id,row.revision);
  }
  async function replacePassword(row,password,keepSession) {
    const recoveryCode = randomBytes(20).toString('hex');
    const salt = randomBytes(16).toString('hex');
    const verifier = await passwordHash(password,salt);
    const previous = current;
    db.exec('BEGIN IMMEDIATE');
    try {
      if (!run('UPDATE accounts SET verifier=?,salt=?,recovery=?,revision=revision+1,failures=0,locked_until=0 WHERE id=? AND revision=? AND suspended=0',
          verifier,salt,digest(recoveryCode),row.id,row.revision).changes) throw Error('Sign in again.');
      if (keepSession) {
        const remembered = get('SELECT token_hash FROM remembered WHERE id=?',row.id);
        enter({...row,revision:row.revision+1},remembered?.token_hash===digest(current.token));
      } else run('DELETE FROM remembered WHERE id=?',row.id);
      db.exec('COMMIT');
      return {recoveryCode};
    } catch(err) {
      current = previous;
      db.exec('ROLLBACK');
      throw err;
    }
  }
  async function handle(action,payload) {
    if (action === 'logout') return logout();
    const user = session();
    if (action === 'session') return user;
    if (['signup','login','reset'].includes(action)) {
      if (user) throw Error('Sign out before switching accounts.');
      const login = loginDigest(payload.login);
      const row = get('SELECT * FROM accounts WHERE login=?',login);
      const now = Date.now();
      if (action === 'signup') {
        const name = typeof payload.name === 'string' ? payload.name.trim() : '';
        if (!name || name.length>80) throw Error('Enter your name (up to 80 characters).');
        const salt = randomBytes(16).toString('hex');
        const verifier = await passwordHash(payload.password,salt);
        const recoveryCode = randomBytes(20).toString('hex');
        db.exec('BEGIN IMMEDIATE');
        try {
          if (row || !run('INSERT OR IGNORE INTO accounts(id,login,name,salt,verifier,recovery,created) VALUES(?,?,?,?,?,?,?)',
              randomUUID(),login,name,salt,verifier,digest(recoveryCode),now).changes)
            throw Error('This login is unavailable.');
          const signed = enter(get('SELECT * FROM accounts WHERE login=?',login),payload.remember);
          db.exec('COMMIT');
          return {...signed,recoveryCode};
        } catch (err) {
          current = null;
          db.exec('ROLLBACK');
          throw err;
        }
      }
      if (row?.locked_until > now) throw Error('Too many attempts. Try again in a minute.');
      const reset = action === 'reset';
      const hash = await passwordHash(payload.password,row?.salt || randomBytes(16).toString('hex'),reset?10:1);
      const code = typeof payload.recoveryCode === 'string' ? payload.recoveryCode.trim().slice(0,64) : '';
      const valid = row && (reset ? row.recovery && timingSafeEqual(Buffer.from(digest(code)),Buffer.from(row.recovery))
        : timingSafeEqual(hash,row.verifier));
      if (!valid || row.suspended) {
        recordFailure(row);
        throw Error('Login, password or recovery code invalid, or account suspended.');
      }
      if (reset) return replacePassword(row,payload.password,false);
      const fresh = get('SELECT * FROM accounts WHERE id=? AND revision=? AND suspended=0',row.id,row.revision);
      if (!fresh) throw Error('Sign in again.');
      return enter(fresh,payload.remember);
    }
    if (!user) throw Error('Sign in first.');
    if (action === 'changePassword') {
      const row = get('SELECT * FROM accounts WHERE id=? AND revision=? AND suspended=0',user.id,current.revision);
      if (!row) throw Error('Sign in again.');
      if (row.locked_until > Date.now()) throw Error('Too many attempts. Try again in a minute.');
      const hash = await passwordHash(payload.currentPassword,row.salt,1);
      if (!timingSafeEqual(hash,row.verifier)) {
        recordFailure(row);
        throw Error('Incorrect current password.');
      }
      if (payload.currentPassword===payload.newPassword) throw Error('Choose a different password.');
      return replacePassword(row,payload.newPassword,true);
    }
    if (action === 'permissions') {
      if (!payload.permissions || typeof payload.permissions !== 'object') throw Error('Choose permissions.');
      const permissions = Object.fromEntries(PERMISSIONS.map(k=>[k,payload.permissions[k]===true]));
      run('UPDATE accounts SET permissions=? WHERE id=?',JSON.stringify(permissions),user.id);
      return {...user,permissions};
    }
    if (action === 'deleteAccount') {
      const row = get('SELECT * FROM accounts WHERE id=? AND revision=? AND suspended=0',user.id,current.revision);
      if (!row) throw Error('Sign in again.');
      if (row.role === 'owner') throw Error('Owner account cannot be deleted from the desktop UI.');
      if (row.locked_until > Date.now()) throw Error('Too many attempts. Try again in a minute.');
      const hash = await passwordHash(typeof payload.currentPassword === 'string' ? payload.currentPassword : '', row.salt, 1);
      if (!timingSafeEqual(hash, row.verifier)) {
        recordFailure(row);
        throw Error('Incorrect password.');
      }
      db.exec('BEGIN IMMEDIATE');
      try {
        run('DELETE FROM remembered WHERE id=?', row.id);
        run('DELETE FROM accounts WHERE id=? AND role=?', row.id, 'user');
        db.exec('COMMIT');
      } catch (err) {
        db.exec('ROLLBACK');
        throw err;
      }
      logout();
      return {deleted: true, id: row.id};
    }
    if (user.role !== 'owner') throw Error('Owner access required.');
    if (action === 'suspend') {
      if (typeof payload.id !== 'string' || typeof payload.suspended !== 'boolean' ||
          !run("UPDATE accounts SET suspended=?,revision=revision+1 WHERE id=? AND role='user'",
            Number(payload.suspended),payload.id).changes) throw Error('Invalid account.');
    }
    if (action === 'admin' || action === 'suspend') return stats();
    throw Error('Unknown account action.');
  }
  return {
    request(action,payload={}) {
      const result = chain.then(()=>handle(action,payload));
      chain = result.catch(()=>{});
      return result;
    },
    close(){db.close();}
  };
}
module.exports = {createAccounts,openStore,loginDigest,passwordHash};
