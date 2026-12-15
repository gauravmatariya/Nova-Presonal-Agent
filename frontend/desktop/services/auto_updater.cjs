'use strict';
const {trusted} = require('./release_signature.cjs');
const pin = require('./release_key.json');
const {statfs} = require('node:fs/promises');
const fs = require('node:fs');
const path = require('node:path');

// This record is diagnostic only. Never execute an installer from disk without
// asking electron-updater to verify the release and cached payload again.
function installRecord(directory, version) {
  const file = path.join(directory, 'nova-install-attempt.json');
  let previous;
  try {
    const saved = JSON.parse(fs.readFileSync(file,'utf8'));
    if (saved.from === version && Number.isSafeInteger(saved.attempts) && saved.attempts > 0)
      previous = saved;
    else fs.unlinkSync(file);
  } catch { /* First run or invalid record. */ }
  const missed = next => previous?.next === next ? previous.attempts : 0;
  return {
    missed,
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

function controller(updater, notify, key = pin, storage = hasRoom, record) {
  let state = {phase:'idle'};
  let running = false, marked = false, payloadIntact;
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
  function fail(phase='error') {
    updater.autoInstallOnAppQuit = false;
    set(phase);
  }
  // During a check the library both emits and rejects. Let check handle its
  // own errors so a transient feed failure doesn't report two failures.
  updater.on('error',()=>{ if (!running) fail(); });
  updater.on('download-progress',({percent})=>{
    const progress = Math.max(0,Math.min(100,Math.floor(percent)));
    if (state.phase==='downloading' && progress !== state.progress)
      set('downloading',{progress,next:state.next});
  });
  async function check() {
    if (running || ['ready','installing'].includes(state.phase)) return;
    running=true;
    try {
      set('checking');
      updater.autoInstallOnAppQuit = false;
      let result;
      try {
        result = await updater.checkForUpdates();
      } catch (error) {
        if (!updater.setFeedURL) throw error;
        // GitHub's Atom/JSON endpoints may be blocked independently of its
        // release assets. Keep the same repository and the same pin.
        updater.setFeedURL({provider:'generic',useMultipleRangeRequest:false,
          url:'https://github.com/gauravmatariya/nova-releases/releases/latest/download/'});
        try { result = await updater.checkForUpdates(); }
        finally { updater.setFeedURL({provider:'github',owner:'gauravmatariya',repo:'nova-releases'}); }
      }
      if (!result) return fail();
      const info = result.updateInfo;
      if (!trusted(info,key)) return fail('invalid');
      if (!result.isUpdateAvailable) return set('current');
      const next = info.version, size = info.files[0].size;
      const missed = record?.missed(next) || 0;
      if (!await storage(size)) return set('space',{next});
      set('downloading',{progress:0,next,size,missed});
      // electron-updater registers the on-quit handler during download.
      // A second missed install must be explicitly retried by the user.
      updater.autoInstallOnAppQuit = missed < 2;
      const files = await updater.downloadUpdate(result.cancellationToken);
      if (files?.length !== 1 || !trusted(info,key)) return fail('invalid');
      payloadIntact = await verifyInstaller(updater, files[0], info.files[0]);
      if (!payloadIntact) return fail('invalid');
      set('ready',{next,missed,automatic:updater.autoInstallOnAppQuit});
    } catch (error) {
      fail(['ERR_CHECKSUM_MISMATCH','ERR_UPDATER_INVALID_SIGNATURE'].includes(error.code) ? 'invalid' : 'error');
    }
    finally { running=false; }
  }
  function markAttempt() {
    if (!marked) record?.mark(state.next);
    marked = true;
  }
  function onQuit(exitCode) {
    if (exitCode !== 0 || state.phase !== 'ready' || !payloadIntact?.()) {
      updater.autoInstallOnAppQuit = false;
      return;
    }
    if (updater.autoInstallOnAppQuit) markAttempt();
  }
  function restart() {
    if (state.phase !== 'ready') return;
    if (!payloadIntact?.()) return fail('invalid');
    markAttempt();
    set('installing',{next:state.next});
    try { updater.quitAndInstall(true,true); }
    catch { fail(); }
  }
  return {check, restart, onQuit, status:()=>state};
}

function createPrompts({dialog, getMainWindow, isBusy, getClient, isClosing}) {
  const notified = new Set();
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
      const busy = isBusy() ? 'Restarting will interrupt your active session. ' : '';
      const options = ready ? {
        type:missed ? 'warning' : 'info',
        message:'Nova ' + next + ' is ready',
        detail:warning + busy + 'Save your work before restarting. ' +
          (automatic ? 'You can also install automatically when you exit Nova.' :
            'Automatic installation is paused after repeated attempts. Retry from the tray or Settings.'),
        buttons:[automatic ? 'Install on exit' : 'Later','Restart and install'],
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
      if (ready && result.response === 1 && !isClosing() && getClient().status() === state)
        getClient().restart();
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
      if (notified.has(id)) return;
      notified.add(id);
      void prompt(state.phase === 'ready');
    }
  };
}

let initialized = false;
function initAutoUpdater({getMainWindow, isBusy = ()=>false, onPhase = ()=>{}}) {
  if (initialized) return;
  initialized=true;
  const {app,ipcMain,powerMonitor,dialog} = require('electron');
  let client, timer, failures=0, lastPhase;
  const prompts = createPrompts({dialog,getMainWindow,isBusy,getClient:()=>client,isClosing:()=>global.isQuitting});
  const snapshot=()=>({
    version:app.getVersion(),
    gpu:app.getGPUFeatureStatus().gpu_compositing==='enabled',
    ...(client?.status() ?? {phase:'disabled'})
  });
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
    const win=getMainWindow();
    if (win && !win.isDestroyed() && !win.webContents.isDestroyed())
      win.webContents.send('nova:update-state',snapshot());
  }
  ipcMain.handle('nova:updates',(event,action)=>{
    const win=getMainWindow();
    if (!win || win.isDestroyed() || event.sender !== win.webContents ||
        event.senderFrame !== win.webContents.mainFrame) throw Error('Main window only');
    if (action==='check') void client?.check();
    if (action==='restart') void prompts.confirm();
    return snapshot();
  });
  if (!app.isPackaged || process.env.NOVA_DISABLE_AUTOUPDATE==='1') return;
  try {
    const record=installRecord(app.getPath('userData'),app.getVersion());
    client=controller(require('electron-updater').autoUpdater,notify,pin,hasRoom,record);
    // Register before the library adds its own install-on-quit listener.
    let sessionEnding = false;
    // Windows can terminate a detached installer during logoff/shutdown.
    app.on('browser-window-created',(_,win)=>{
      win.on('session-end',()=>{ sessionEnding = true; });
    });
    app.on('quit',(_,code)=>{ clearTimeout(timer); client.onQuit(sessionEnding ? 1 : code); });
    powerMonitor.on('resume',()=>schedule(2000));
    schedule(0);
    return {check:client.check,confirm:prompts.confirm,status:client.status};
  } catch { console.warn('[Nova] Updater unavailable'); }
}
module.exports={initAutoUpdater,controller,createPrompts,installRecord,retryDelay};
