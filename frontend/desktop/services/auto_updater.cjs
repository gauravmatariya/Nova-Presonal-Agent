'use strict';
const {trusted} = require('./release_signature.cjs');
const pin = require('./release_key.json');
const {statfs} = require('node:fs/promises');
const fs = require('node:fs');
const path = require('node:path');

const MANUAL_UPDATE_URL = 'https://nova-ai-blond-pi.vercel.app/download';

function compareSemver(a, b) {
  const parse = v => String(v || '').trim().replace(/^v/i, '').split('-')[0].split('.').map(n => Number.parseInt(n, 10) || 0);
  const pa = parse(a), pb = parse(b);
  for (let i = 0; i < Math.max(pa.length, pb.length, 3); i++) {
    const da = pa[i] || 0, db = pb[i] || 0;
    if (da !== db) return da > db ? 1 : -1;
  }
  const preA = String(a || '').includes('-'), preB = String(b || '').includes('-');
  if (preA !== preB) return preA ? -1 : 1;
  return 0;
}

function testFeedUrl() {
  const raw = String(process.env.NOVA_UPDATE_TEST_FEED_URL || '').trim();
  if (/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(raw)) return raw;
  return '';
}

function formatErrorGuidance(code, err, reason) {
  if (reason === 'downgrade') return 'Blocked downgrade older than your installed Nova version.';
  if (reason === 'space') return 'Not enough free disk space to download and install this update.';
  if (code === 'ERR_CHECKSUM_MISMATCH' || code === 'ERR_UPDATER_INVALID_SIGNATURE' || reason === 'invalid') {
    return 'Update verification failed. Nothing was installed.';
  }
  const msg = String(err?.message || err || '').toLowerCase();
  if (msg.includes('enospc') || msg.includes('disk')) {
    return 'Not enough free disk space. Free storage and retry or use the manual update link.';
  }
  if (msg.includes('net::') || msg.includes('enotfound') || msg.includes('etimedout') || msg.includes('econn') || msg.includes('offline')) {
    return 'Network interrupted while checking for updates. Nova will retry or you can use the manual update link.';
  }
  return 'Could not complete update check right now. Retry or use the manual update link.';
}

function dismissPrefs(directory) {
  const file = path.join(directory, 'nova-update-prefs.json');
  function load() {
    try {
      const parsed = JSON.parse(fs.readFileSync(file, 'utf8'));
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch { return {}; }
  }
  function save(data) {
    try { fs.writeFileSync(file, JSON.stringify(data)); }
    catch { /* Best-effort preference persistence */ }
  }
  return {
    isDismissed(version) {
      if (!version) return false;
      const saved = load();
      return saved.dismissedVersion === version;
    },
    dismiss(version) {
      if (!version) return;
      save({ dismissedVersion: version, dismissedAt: Date.now() });
    },
    clear() {
      try { if (fs.existsSync(file)) fs.unlinkSync(file); } catch {}
    }
  };
}

// This record is diagnostic only. Never execute an installer from disk without
// asking electron-updater to verify the release and cached payload again.
function installRecord(directory, version) {
  const file = path.join(directory, 'nova-install-attempt.json');
  let previous, applied = false;
  try {
    const saved = JSON.parse(fs.readFileSync(file,'utf8'));
    if (saved.from === version && Number.isSafeInteger(saved.attempts) && saved.attempts > 0)
      previous = saved;
    else {
      // Only the running executable can confirm installation. An exit,
      // download or successful spawn is not evidence of a version change.
      applied = saved.next === version && saved.from !== version && saved.attempts > 0;
      fs.unlinkSync(file);
    }
  } catch { /* First run or invalid record. */ }
  const missed = next => previous?.next === next ? previous.attempts : 0;
  return {
    applied,
    missed,
    previousNext: previous?.next || null,
    mark(next) {
      try {
        fs.writeFileSync(file, JSON.stringify({from:version,next,attempts:missed(next)+1}));
      } catch { console.warn('[Nova] Could not save update attempt'); }
    }
  };
}

function retryDelay(phase, failures) {
  if (phase === 'error') return Math.min(30, 2 ** Math.min(5, failures)) * 60000;
  return (phase === 'current' ? 15 : 30) * 60000;
}

async function hasRoom(bytes) {
  // NSIS needs temporary space in addition to the cached installer.
  for (const dir of new Set([process.env.LOCALAPPDATA,require('node:os').tmpdir(),process.resourcesPath])) {
    const disk = await statfs(dir);
    if (disk.bavail * disk.bsize < bytes * 4 + 512 * 1024**2) return false;
  }
  return true;
}

async function verifyInstaller(updater, installer, expected) {
  if (typeof installer !== 'string' || updater.installerPath !== installer ||
      path.basename(installer) !== expected.url) return null;
  const before = fs.statSync(installer);
  function intact() {
    try {
      const now = fs.statSync(installer);
      return updater.installerPath === installer && now.isFile() && now.size === expected.size &&
        now.ino === before.ino && now.ctimeMs === before.ctimeMs && now.mtimeMs === before.mtimeMs;
    } catch { return false; }
  }
  // The library may reuse an in-process cache by existence alone.
  // Stream the digest without reading the entire installer into RAM.
  if (!intact()) return null;
  const hash = require('node:crypto').createHash('sha512');
  for await (const block of fs.createReadStream(installer,{highWaterMark:1024*1024})) hash.update(block);
  return hash.digest('base64') === expected.sha512 && intact() ? intact : null;
}

function controller(updater, notify, key = pin, storage = hasRoom, record, lifecycle = {}) {
  let state = {phase:'idle'};
  let running = false, marked = false, payloadIntact, downloadToken, stallTimer, lastCheckedMs = 0;
  let closing = false;
  function watchDownload() {
    clearTimeout(stallTimer);
    if (downloadToken?.cancel) {
      stallTimer = setTimeout(()=>downloadToken?.cancel(),lifecycle.stallMs ?? 180000);
      stallTimer.unref();
    }
  }
  // Let electron-updater enforce SHA512 and version order. Gate download on pinned publisher.
  updater.autoDownload = false;
  updater.autoInstallOnAppQuit = false;
  updater.disableWebInstaller = true;
  updater.allowPrerelease = false;
  updater.allowDowngrade = false;
  function set(phase, details={}) {
    state = {phase,...details};
    try { notify(state); } catch { console.warn('[Nova] Could not display update state'); }
  }
  function fail(phase='error', details={}) {
    updater.autoInstallOnAppQuit = false;
    if (phase === 'invalid' && updater.downloadedUpdateHelper) {
      // 6.8.x skips the checksum on a repeated request in this process.
      // Drop its in-memory file pointer. Its normal cold-cache validation
      // will recheck SHA-512 and fetch a fresh copy during the next check.
      updater.downloadedUpdateHelper = null;
    }
    set(phase, details);
  }
  // During a check the library both emits and rejects. Let check handle its
  // own errors so a transient feed failure doesn't report two failures.
  updater.on('error',()=>{ if (!running && !closing) fail('error', {error: formatErrorGuidance('ERR_UPDATER', null, 'error')}); });
  updater.on('download-progress',({percent})=>{
    if (closing || state.phase !== 'downloading' || !Number.isFinite(percent)) return;
    watchDownload();
    const progress = Math.max(0,Math.min(100,Math.floor(percent)));
    if (progress > state.progress)
      set('downloading',{...state,progress});
  });
  async function check() {
    if (closing || running || ['ready','installing'].includes(state.phase)) return;
    running=true;
    lastCheckedMs = Date.now();
    try {
      set('checking', { next: state.next, size: state.size });
      updater.autoInstallOnAppQuit = false;
      const isolatedFeed = testFeedUrl();
      let result;
      if (isolatedFeed && updater.setFeedURL) {
        updater.setFeedURL({provider:'generic',useMultipleRangeRequest:false,url:isolatedFeed});
        result = await updater.checkForUpdates();
      } else {
        try {
          result = await updater.checkForUpdates();
        } catch (error) {
          if (closing || !updater.setFeedURL) throw error;
          // GitHub's Atom/JSON endpoints may be blocked independently of its
          // release assets. Keep the same repository and the same pin.
          updater.setFeedURL({provider:'generic',useMultipleRangeRequest:false,
            url:'https://github.com/gauravmatariya/nova-releases/releases/latest/download/'});
          try { result = await updater.checkForUpdates(); }
          finally { updater.setFeedURL({provider:'github',owner:'gauravmatariya',repo:'nova-releases'}); }
        }
      }
      if (closing) return;
      if (!result) return fail('error', { error: formatErrorGuidance('ERR_NO_RESULT', null, 'error') });
      const info = result.updateInfo;
      if (!trusted(info,key)) return fail('invalid', { next: info?.version, reason: 'signature', error: formatErrorGuidance('ERR_UPDATER_INVALID_SIGNATURE', null, 'invalid') });
      if (lifecycle.currentVersion && compareSemver(info.version, lifecycle.currentVersion) <= 0) {
        if (result.isUpdateAvailable) {
          return fail('invalid', { next: info.version, reason: 'downgrade', error: formatErrorGuidance(null, null, 'downgrade') });
        }
        return set('current', { lastCheckedAt: Date.now() });
      }
      if (!result.isUpdateAvailable) return set('current', { lastCheckedAt: Date.now() });
      const next = info.version, size = info.files[0].size;
      const missed = record?.missed(next) || 0;
      if (!await storage(size)) return set('space',{next, size, reason: 'space', error: formatErrorGuidance(null, null, 'space')});
      if (closing) return;
      downloadToken=result.cancellationToken;
      set('downloading',{progress:0,next,size,missed});
      // electron-updater registers the on-quit handler during download.
      // A second missed install must be explicitly retried by the user.
      updater.autoInstallOnAppQuit = missed < 2;
      watchDownload();
      const files = await updater.downloadUpdate(downloadToken);
      clearTimeout(stallTimer);
      if (closing) return;
      if (downloadToken?.cancelled) return fail('error', { next, size, reason: 'network', error: 'Update download interrupted or timed out. Retry when ready.' });
      downloadToken=undefined;
      if (files?.length !== 1 || !trusted(info,key)) return fail('invalid', { next, size, reason: 'signature', error: formatErrorGuidance('ERR_UPDATER_INVALID_SIGNATURE', null, 'invalid') });
      payloadIntact = await verifyInstaller(updater, files[0], info.files[0]);
      if (closing) return;
      if (!payloadIntact) return fail('invalid', { next, size, reason: 'checksum', error: formatErrorGuidance('ERR_CHECKSUM_MISMATCH', null, 'invalid') });
      set('ready',{next,size,missed,automatic:updater.autoInstallOnAppQuit});
    } catch (error) {
      if (!closing) {
        const isInvalid = ['ERR_CHECKSUM_MISMATCH','ERR_UPDATER_INVALID_SIGNATURE'].includes(error?.code);
        const msg = String(error?.message || '').toLowerCase();
        const reason = isInvalid ? 'checksum' : (msg.includes('enospc') ? 'space' : 'network');
        fail(isInvalid ? 'invalid' : reason === 'space' ? 'space' : 'error', {
          next: state.next,
          size: state.size,
          reason,
          error: formatErrorGuidance(error?.code, error, reason),
        });
      }
    }
    finally {
      clearTimeout(stallTimer);
      downloadToken=undefined;
      running=false;
    }
  }
  function checkIfStale(maxAgeMs = 120000) {
    if (closing || running || ['ready','installing','downloading'].includes(state.phase)) return Promise.resolve();
    if (['idle','error'].includes(state.phase) || !lastCheckedMs || (Date.now() - lastCheckedMs >= maxAgeMs)) {
      return check();
    }
    return Promise.resolve();
  }
  function markAttempt() {
    if (!marked) record?.mark(state.next);
    marked = true;
  }
  function onQuit(exitCode) {
    if (closing) return;
    closing = true;
    clearTimeout(stallTimer);
    downloadToken?.cancel?.();
    if (exitCode !== 0 || !['ready','installing'].includes(state.phase) || !payloadIntact?.()) {
      updater.autoInstallOnAppQuit = false;
      return;
    }
    if (state.phase === 'installing') {
      updater.autoInstallOnAppQuit = false;
      markAttempt();
      try { updater.quitAndInstall(true,true); }
      catch { console.warn('[Nova] Unable to start installer, will retry on next launch'); }
      return;
    }
    if (updater.autoInstallOnAppQuit) markAttempt();
  }
  function restart() {
    if (closing || state.phase !== 'ready') return false;
    if (!payloadIntact?.()) { fail('invalid', { next: state.next, size: state.size, reason: 'checksum', error: formatErrorGuidance('ERR_CHECKSUM_MISMATCH', null, 'invalid') }); return false; }
    // Wait for the existing app shutdown path to stop the backend, wake
    // windows and single-instance lock before dispatching the installer.
    updater.autoInstallOnAppQuit = false;
    set('installing',{next:state.next,size:state.size});
    try { lifecycle.shutdown(); return true; }
    catch { fail('error', { next: state.next, size: state.size, reason: 'error', error: 'Could not shut down cleanly to apply the update. Close Nova and retry.' }); return false; }
  }
  return {check, checkIfStale, restart, onQuit, status:()=>state};
}

function createPrompts({dialog, getMainWindow, isBusy, getClient, isClosing, isWindowVisible, hasUiPrompt, showNotification}) {
  const notified = new Set();
  const hiddenToastSent = new Set();
  let active = false, pending = false;
  async function prompt(ready) {
    if (isClosing()) return;
    if (active) { pending ||= ready; return; }
    const state = getClient()?.status();
    if (!state?.next || (ready && state.phase !== 'ready')) return;
    active = true;
    try {
      const {next,missed,automatic} = state;
      const available = state.phase === 'downloading';
      const warning = missed ? 'The previous install did not finish. ' : '';
      const busy = isBusy();
      const options = ready ? {
        type:missed ? 'warning' : 'info',
        message:'Nova ' + next + ' is ready',
        detail:warning + (busy ? 'Finish your active session first. You can restart from the tray or Settings when ready. ' :
          'Save your work before restarting. ') +
          (automatic ? 'You can also install automatically when you exit Nova.' :
            'Automatic installation is paused after repeated attempts. Retry from the tray or Settings.'),
        buttons:[automatic ? 'Install on exit' : 'Later',...(busy ? [] : ['Restart and install'])],
      } : {
        type:available ? 'info' : 'warning',
        message:'Nova ' + next + ' is available',
        detail:available ? warning + 'Downloading in the background. You can keep using Nova.' :
          'Not enough free space to install this update. Free some storage and check again.',
        buttons:['OK'],
      };
      const win = getMainWindow();
      const parent = ready && !busy && win && !win.isDestroyed() && win.isVisible() && !win.isMinimized() && win.getOpacity() > 0;
      const result = await dialog.showMessageBox(...(parent ? [win] : []),
        {title:'Nova update',defaultId:0,cancelId:0,noLink:true,...options});
      if (ready && !busy && result.response === 1 && !isClosing() && getClient().status() === state) {
        if (isBusy()) pending = true;
        else getClient().restart();
      }
    } catch { console.warn('[Nova] Update dialog unavailable'); }
    finally {
      active = false;
      if (pending) { pending = false; void prompt(true); }
    }
  }
  return {
    confirm:()=>prompt(true),
    show(state) {
      if (!['downloading','space','ready'].includes(state.phase)) return;
      const id = state.next + ':' + state.phase;
      if (hasUiPrompt || typeof isWindowVisible === 'function') {
        const visible = isWindowVisible ? isWindowVisible() : false;
        if (visible && hasUiPrompt?.()) {
          // Visible renderer renders the non-blocking interactive update popup directly.
          notified.add(id);
          return;
        }
        if (!visible && showNotification) {
          if (!hiddenToastSent.has(id) && ['downloading', 'ready', 'space'].includes(state.phase)) {
            hiddenToastSent.add(id);
            try { showNotification(state); } catch {}
          }
          // Do NOT mark hidden/suppressed prompt as seen in notified; wait for window open.
          return;
        }
      }
      if (notified.has(id)) return;
      notified.add(id);
      void prompt(state.phase === 'ready');
    }
  };
}

let initialized = false;
function initAutoUpdater({getMainWindow, isBusy = ()=>false, isWindowVisible, openMainWindow, onPhase = ()=>{}}) {
  if (initialized) return;
  initialized=true;
  const {app,ipcMain,powerMonitor,dialog,Notification,shell} = require('electron');
  let client, timer, failures=0, lastPhase, lastBroadcastKey='';
  const prefs = dismissPrefs(app.getPath('userData'));
  let missedInstallNotice = false;

  const isVisible = () => {
    if (typeof isWindowVisible === 'function') return Boolean(isWindowVisible());
    const win = getMainWindow();
    return Boolean(win && !win.isDestroyed() && win.isVisible() && !win.isMinimized() && win.getOpacity() > 0);
  };

  function showHiddenNotification(state) {
    if (!Notification?.isSupported?.() || !state?.next) return;
    if (prefs.isDismissed(state.next)) return;
    const title = state.phase === 'ready' ? `Nova ${state.next} ready to install` : `Nova ${state.next} update available`;
    const body = state.phase === 'ready'
      ? 'Open Nova to restart and install, or install on exit.'
      : state.phase === 'space'
        ? 'Not enough free disk space to download this update.'
        : 'Downloading update in the background. Open Nova for progress.';
    const n = new Notification({ title, body });
    n.on('click', () => { openMainWindow?.(); });
    n.show();
  }

  const prompts = createPrompts({
    dialog,
    getMainWindow,
    isBusy,
    getClient:()=>client,
    isClosing:()=>global.isQuitting,
    isWindowVisible: isVisible,
    hasUiPrompt: () => isVisible(),
    showNotification: showHiddenNotification,
  });

  const snapshot = () => {
    const st = client?.status() ?? {phase:'disabled'};
    const next = st.next;
    const dismissed = Boolean(next && prefs.isDismissed(next));
    const pendingPrompt = Boolean(['downloading','ready','space','invalid','error'].includes(st.phase) && next && !dismissed);
    return {
      version: app.getVersion(),
      gpu: app.getGPUFeatureStatus().gpu_compositing==='enabled',
      manualUrl: MANUAL_UPDATE_URL,
      dismissed,
      pendingPrompt,
      busy: Boolean(isBusy()),
      missedInstallNotice,
      ...st,
    };
  };

  function pushSnapshot(forceSend = false) {
    const win = getMainWindow();
    if (!win || win.isDestroyed() || win.webContents.isDestroyed()) return;
    const snap = snapshot();
    const key = JSON.stringify([snap.phase, snap.next, snap.progress, snap.dismissed, snap.error, snap.busy]);
    if (!forceSend && key === lastBroadcastKey) return;
    lastBroadcastKey = key;
    win.webContents.send('nova:update-state', snap);
  }

  function schedule(ms) {
    clearTimeout(timer);
    if (global.isQuitting) return;
    timer=setTimeout(()=>void client.check(),ms);
    timer.unref();
  }

  function notify(state) {
    if (global.isQuitting) return;
    clearTimeout(timer);
    if (['error','invalid','space','current'].includes(state.phase)) {
      schedule(retryDelay(state.phase,failures));
      failures = state.phase === 'error' ? failures+1 : 0;
    }
    prompts.show(state);
    if (lastPhase !== state.phase) {
      lastPhase = state.phase;
      onPhase(state);
    }
    pushSnapshot(true);
  }

  ipcMain.handle('nova:updates',(event,action)=>{
    const win=getMainWindow();
    if (!win || win.isDestroyed() || event.sender !== win.webContents ||
        event.senderFrame !== win.webContents.mainFrame) throw Error('Main window only');
    if (action==='check') {
      prefs.clear();
      void client?.check();
    } else if (action==='online') {
      void client?.checkIfStale(15000);
    } else if (action==='dismiss') {
      const next = client?.status()?.next;
      if (next) prefs.dismiss(next);
      pushSnapshot(true);
    } else if (action==='install') {
      if (isBusy()) return { ...snapshot(), deferredBusy: true };
      const ok = client?.restart?.();
      if (!ok && client?.status()?.phase === 'ready') void prompts.confirm();
    } else if (action==='restart') {
      void prompts.confirm();
    } else if (action==='open-manual') {
      shell?.openExternal?.(MANUAL_UPDATE_URL)?.catch?.(() => {});
    } else if (action==='status') {
      const s = client?.status();
      if (s && ['idle', 'error'].includes(s.phase)) void client?.checkIfStale(30000);
    }
    return snapshot();
  });

  if (!app.isPackaged || process.env.NOVA_DISABLE_AUTOUPDATE==='1') return;
  try {
    const record=installRecord(app.getPath('userData'),app.getVersion());
    if (record.applied) {
      prefs.clear();
      console.log('[Nova] Confirmed installed version',app.getVersion());
    } else if (record.previousNext) {
      missedInstallNotice = true;
      console.warn('[Nova] Previous update attempt did not finish:', record.previousNext);
    }
    client=controller(require('electron-updater').autoUpdater,notify,pin,hasRoom,record,{
      currentVersion: app.getVersion(),
      shutdown:()=>app.__requestFullShutdown('USER_UPDATE_RESTART')
    });
    // Register before the library adds its own install-on-quit listener.
    let sessionEnding = false;
    // Windows can terminate a detached installer during logoff/shutdown.
    app.on('browser-window-created',(_,win)=>{
      win.on('session-end',()=>{ sessionEnding = true; });
    });
    app.on('quit',(_,code)=>{ clearTimeout(timer); client.onQuit(sessionEnding ? 1 : code); });
    powerMonitor.on('resume',()=>schedule(2000));
    schedule(0);
    return {
      check:client.check,
      checkIfStale:client.checkIfStale,
      confirm:prompts.confirm,
      status:client.status,
      snapshot,
      onWindowShown: () => {
        pushSnapshot(true);
        void client?.checkIfStale(120000);
      },
    };
  } catch { console.warn('[Nova] Updater unavailable'); }
}
module.exports={initAutoUpdater,controller,createPrompts,installRecord,retryDelay,dismissPrefs,compareSemver,formatErrorGuidance};
