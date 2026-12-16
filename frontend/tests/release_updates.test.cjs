const {test} = require('node:test');
const assert = require('node:assert/strict');
const {EventEmitter} = require('node:events');
const crypto = require('node:crypto');
const {controller,createPrompts,installRecord,retryDelay} = require('../desktop/services/auto_updater.cjs');
const fs = require('node:fs');
const path = require('node:path');
const {payload} = require('../desktop/services/release_signature.cjs');
const pair = crypto.generateKeyPairSync('ed25519');

function fixture(t) {
  const bytes = crypto.randomBytes(123);
  const f = {url:'Nova-Setup-1.0.2.exe',size:123,sha512:crypto.createHash('sha512').update(bytes).digest('base64')};
  const info={version:'1.0.2',tag:'v1.0.2',files:[f],path:f.url,sha512:f.sha512};
  info.novaSignature=crypto.sign(null,payload(info),pair.privateKey).toString('base64');
  const fake=Object.assign(new EventEmitter(), {
    count:0, free:true, available:true,
    async checkForUpdates(){return {updateInfo:info,isUpdateAvailable:this.available}},
    async downloadUpdate(){
      this.count++;
      this.emit('download-progress',{percent:12.7});
      this.installerPath=path.join(isolated(t),f.url);
      fs.writeFileSync(this.installerPath,bytes);
      return [this.installerPath];
    }
  });
  const states=[];
  const client=controller(fake,s=>states.push(s),pair.publicKey,async()=>fake.free);
  return {client,states,info,fake};
}
test('one verified download despite concurrent requests, install only at exit',async t=>{
  const {fake,client,states}=fixture(t);
  await Promise.all([client.check(),client.check()]);
  await client.check();
  assert.equal(fake.autoDownload,false);
  assert.equal(fake.autoInstallOnAppQuit,true);
  assert.equal(fake.allowDowngrade,false);
  assert.equal(fake.count,1);
  assert.deepEqual(states.map(s=>s.phase),['checking','downloading','downloading','ready']);
});
test('reject forged metadata before download',async()=>{
  for(const change of [i=>delete i.novaSignature,i=>i.tag='v2',i=>i.files[0].size++,
    i=>i.files[0].url='../bad.exe',i=>i.files[0].sha2='x',i=>i.files.push({}),i=>i.packages={},
    i=>i.sha512=i.files[0].sha512=crypto.randomBytes(64).toString('base64')]){
    const {client,info,fake}=fixture();
    change(info);
    await client.check();
    assert.equal(client.status().phase,'invalid');
    assert.equal(fake.count,0);
  }
});
test('offline, latest version and low disk never install, recovery succeeds',async t=>{
  const {fake,client}=fixture(t);
  const check=fake.checkForUpdates;
  fake.checkForUpdates=async()=>{throw Error('offline')};
  await client.check();assert.equal(client.status().phase,'error');
  fake.checkForUpdates=check;
  fake.available=false;
  await client.check();assert.equal(client.status().phase,'current');
  fake.available=true;fake.free=false;
  await client.check();assert.equal(client.status().phase,'space');
  assert.equal(fake.count,0);
  fake.free=true;await client.check();assert.equal(client.status().phase,'ready');
});

test('verified update prompt in wake mode queues ready once and only restarts on explicit choice',async()=>{
  const requests=[], answers=[];
  let busy=true, closing=false, reboot=0, state={phase:'downloading',next:'1.0.2'};
  const client={status:()=>state,restart:()=>{reboot++}};
  const prompts=createPrompts({
    dialog:{showMessageBox(options){ requests.push(options); return new Promise(resolve=>answers.push(resolve)); }},
    getMainWindow:()=>null, isBusy:()=>busy, isClosing:()=>closing, getClient:()=>client
  });
  prompts.show(state);
  prompts.show({...state,progress:75});
  state={phase:'ready',next:'1.0.2',automatic:true};
  prompts.show(state);
  assert.equal(requests.length,1);
  answers.shift()({response:0});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.length,2);
  assert.match(requests[1].detail,/active session/);
  assert.equal(requests[1].buttons[requests[1].defaultId],'Install on exit');
  assert.equal(requests[1].buttons.length,1);
  answers.shift()({response:1});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(reboot,0);
  busy=false;
  const confirm=prompts.confirm();
  answers.shift()({response:1});
  await confirm;
  assert.equal(reboot,1);
  const stale=prompts.confirm();
  closing=true;
  answers.shift()({response:1});
  await stale;
  assert.equal(reboot,1);
});

test('retry backoff never stalls checks for hours',()=>{
  assert.equal(retryDelay('error',0),60000);
  assert.equal(retryDelay('error',1),120000);
  assert.equal(retryDelay('error',1000),1800000);
  assert.equal(retryDelay('current',0),900000);
});

function isolated(t) {
  const root=fs.realpathSync(__dirname);
  const dir=fs.mkdtempSync(path.join(root,'nova-update-test-'));
  t.after(()=>{
    const real=fs.realpathSync(dir);
    assert.equal(path.dirname(real),root);
    assert.ok(path.basename(real).startsWith('nova-update-test-'));
    fs.rmSync(real,{recursive:true});
  });
  return dir;
}

test('failed installs retry on next clean quit, then require confirmation, and clear on upgrade',async t=>{
  const dir=isolated(t);
  for (const attempts of [0,1,2]) {
    const record=installRecord(dir,'1.0.1');
    assert.equal(record.missed('1.0.2'),attempts);
    assert.equal(record.missed('1.0.3'),0);
    const {fake}=fixture(t);
    const client=controller(fake,()=>{},pair.publicKey,async()=>true,record,{shutdown(){shutDowns++}});
    let installs=0, shutDowns=0;
    assert.equal(record.applied,false);
    fake.quitAndInstall=(silent,forceRun)=>{assert.ok(silent && forceRun);installs++};
    await client.check();
    assert.equal(fake.autoInstallOnAppQuit,attempts<2);
    if (attempts===2) {
      client.restart();client.restart();
      assert.equal(shutDowns,1);
      assert.equal(installs,0);
    }
    client.onQuit(0);
    if (attempts===2) assert.equal(installs,1);
  }
  const upgraded=installRecord(dir,'1.0.2');
  assert.equal(upgraded.applied,true);
  assert.equal(upgraded.missed('1.0.2'),0);
  assert.equal(installRecord(dir,'1.0.2').applied,false);
});

// Use the pinned electron-updater itself, with deterministic transport and
// non-executable fixture bytes. Never spawn a real process during this test.
async function nsisFixture(t,{corrupt=false,feedFailure=false,lifecycle}={}) {
  const {NsisUpdater}=require('electron-updater');
  const {info}=fixture(), dir=isolated(t), calls=[], quit=[], installs=[];
  const bytes=Buffer.alloc(123,42);
  info.files[0].sha512=info.sha512=crypto.createHash('sha512').update(bytes).digest('base64');
  info.novaSignature=crypto.sign(null,payload(info),pair.privateKey).toString('base64');
  const app={version:'1.0.1',isPackaged:true,whenReady:async()=>{},userDataPath:dir,baseCachePath:dir,
    appUpdateConfigPath:path.join(dir,'app-update.yml'),onQuit:fn=>quit.push(fn)};
  fs.writeFileSync(app.appUpdateConfigPath,'provider: github\nowner: gauravmatariya\nrepo: nova-releases\nupdaterCacheDirName: isolated\n');
  const updater=new NsisUpdater(null,app);
  updater.logger=null;
  updater.disableDifferentialDownload=true;
  updater._testOnlyOptions={platform:'win32'};
  updater.doInstall=options=>{installs.push(options);return true};
  updater.httpExecutor={
    request:async options=>{
      calls.push(options.path);
      if (options.path.endsWith('releases.atom')) {
        if (feedFailure) throw Error('feed unavailable');
        return '<feed><entry><link href="https://github.com/gauravmatariya/nova-releases/releases/tag/v1.0.2"/></entry></feed>';
      }
      if (options.path.endsWith('/latest')) return '{"tag_name":"v1.0.2"}';
      assert.match(options.path,/latest\.yml/);
      return JSON.stringify(info);
    },
    download:async(url,file,options)=>{
      assert.equal(options.sha512,info.sha512);
      calls.push(url.href);
      fs.writeFileSync(file,corrupt ? Buffer.alloc(123) : bytes);
      corrupt=false;
    }
  };
  const client=controller(updater,()=>{},pair.publicKey,async()=>true,null,lifecycle);
  await client.check();
  return {client,updater,installs,calls,exit:code=>{client.onQuit(code);quit.forEach(fn=>fn(code))}};
}

test('real NSIS update path checks signed GitHub releases and installs once on exit',async t=>{
  for (const feedFailure of [false,true]) {
    const {client,calls,exit,installs}=await nsisFixture(t,{feedFailure});
    assert.equal(client.status().phase,'ready',JSON.stringify(calls));
    assert.match(calls.at(-1),feedFailure ? /latest\/download\/Nova-Setup/ : /download\/v1\.0\.2\/Nova-Setup/);
    assert.equal(installs.length,0);
    exit(0);
    assert.equal(installs.length,1);
    assert.equal(installs[0].isSilent,true);
    assert.equal(installs[0].isForceRunAfter,false);
  }
});

test('corrupt download, changed file and abnormal exit never dispatch NSIS',async t=>{
  for (const reason of ['corrupt','changed','crash']) {
    const {client,updater,exit,installs}=await nsisFixture(t,{corrupt:reason==='corrupt'});
    if (reason==='corrupt') assert.equal(client.status().phase,'invalid');
    else assert.equal(client.status().phase,'ready');
    if (reason==='changed') fs.appendFileSync(updater.installerPath,'x');
    exit(reason==='crash'?1:0);
    assert.equal(installs.length,0);
  }
});

test('restart waits for shutdown and dispatches the verified installer once with relaunch',async t=>{
  let shutdowns=0;
  const lifecycle={shutdown(){shutdowns++}};
  const {client,installs,exit}=await nsisFixture(t,{lifecycle});
  client.restart();
  assert.equal(shutdowns,1);
  assert.equal(installs.length,0);
  // BaseUpdater schedules a redundant app.quit after launching the installer.
  // Node's Electron shim has no GUI. Capture this callback synchronously.
  const queued=t.mock.method(global,'setImmediate',()=>{});
  try { exit(0); }
  finally { queued.mock.restore(); }
  assert.equal(installs.length,1);
  assert.equal(installs[0].isSilent,true);
  assert.equal(installs[0].isForceRunAfter,true);
});

test('failed shutdown or changed installer during shutdown blocks restart',async t=>{
  for (const reason of ['error','tamper']) {
    const lifecycle={shutdown(){if(reason==='error') throw Error('could not exit');}};
    const {client,updater,installs,exit}=await nsisFixture(t,{lifecycle});
    client.restart();
    if (reason==='error') assert.equal(client.status().phase,'error');
    else fs.appendFileSync(updater.installerPath,'changed');
    exit(0);
    assert.equal(installs.length,0);
  }
});

test('retry replaces invalid in-process cached bytes and installs only verified content',async t=>{
  const {client,calls,installs,exit}=await nsisFixture(t,{corrupt:true});
  assert.equal(client.status().phase,'invalid');
  assert.equal(installs.length,0);
  await client.check();
  assert.equal(calls.filter(v=>v.endsWith('.exe')).length,2);
  assert.equal(client.status().phase,'ready');
  exit(0);
  assert.equal(installs.length,1);
});

test('stalled transfer cancels, invalid progress is ignored, next check recovers',async t=>{
  const {fake,info}=fixture(t);
  const token=new (require('builder-util-runtime').CancellationToken)();
  fake.checkForUpdates=async()=>({isUpdateAvailable:true,updateInfo:info,cancellationToken:token});
  const good=fake.downloadUpdate;
  const states=[];
  fake.downloadUpdate=async()=>{
    for (const percent of [2,NaN,85,4,Infinity]) fake.emit('download-progress',{percent});
    return token.createPromise(()=>{});
  };
  const client=controller(fake,s=>states.push(s),pair.publicKey,async()=>true,null,{stallMs:20});
  const timeout=setTimeout(()=>token.cancel(),5000);
  try { await client.check(); } finally { clearTimeout(timeout); }
  assert.equal(token.cancelled,true);
  assert.equal(client.status().phase,'error');
  assert.equal(fake.autoInstallOnAppQuit,false);
  assert.deepEqual(states.filter(s=>s.phase==='downloading').map(s=>s.progress),[0,2,85]);
  assert.ok(states.filter(s=>s.phase==='downloading').every(s=>s.size===123));
  fake.downloadUpdate=good;
  fake.checkForUpdates=async()=>({isUpdateAvailable:true,updateInfo:info});
  await client.check();
  assert.equal(client.status().phase,'ready');
});

test('exit cancels active transfer, even a late return must not install',async t=>{
  const {fake,info}=fixture(t);
  const token=new (require('builder-util-runtime').CancellationToken)();
  fake.checkForUpdates=async()=>({isUpdateAvailable:true,updateInfo:info,cancellationToken:token});
  const client=controller(fake,()=>{},pair.publicKey,async()=>true);
  const good=fake.downloadUpdate;
  fake.downloadUpdate=async()=>{
    client.onQuit(0);
    return good.call(fake);
  };
  await client.check();
  assert.equal(token.cancelled,true);
  assert.equal(fake.autoInstallOnAppQuit,false);
  assert.notEqual(client.status().phase,'ready');
});

test('downgrade is rejected, missing blockmap falls back to full download, checkIfStale deduplicates', async t => {
  const { dismissPrefs, compareSemver } = require('../desktop/services/auto_updater.cjs');
  assert.equal(compareSemver('1.0.7', '1.0.6'), 1);
  assert.equal(compareSemver('1.0.7', '1.0.7'), 0);
  assert.equal(compareSemver('1.0.6', '1.0.7'), -1);

  const { fake, info } = fixture(t);
  let checkCount = 0;
  const origCheck = fake.checkForUpdates.bind(fake);
  fake.checkForUpdates = async () => { checkCount++; return origCheck(); };
  const clientDowngrade = controller(fake, () => {}, pair.publicKey, async () => true, null, { currentVersion: '1.0.7' });
  await clientDowngrade.check();
  assert.equal(clientDowngrade.status().phase, 'invalid');
  assert.equal(clientDowngrade.status().reason, 'downgrade');
  assert.equal(fake.count, 0);

  // Valid upgrade + checkIfStale skips redundant checks when current
  const clientUp = controller(fake, () => {}, pair.publicKey, async () => true, null, { currentVersion: '1.0.1' });
  fake.available = false;
  await clientUp.check();
  assert.equal(clientUp.status().phase, 'current');
  const before = checkCount;
  await clientUp.checkIfStale(600000);
  assert.equal(checkCount, before);

  // Missing blockmap (generic fallback with range disabled) still downloads full installer cleanly
  const { client: nsisClient, calls, exit, installs } = await nsisFixture(t, { feedFailure: true });
  assert.equal(nsisClient.status().phase, 'ready');
  assert.ok(calls.some(c => /latest\/download\/Nova-Setup/.test(c)));
  exit(0);
  assert.equal(installs.length, 1);

  // Per-version Later preference isolation
  const dir = isolated(t);
  const prefs = dismissPrefs(dir);
  assert.equal(prefs.isDismissed('1.0.7'), false);
  prefs.dismiss('1.0.7');
  assert.equal(prefs.isDismissed('1.0.7'), true);
  assert.equal(prefs.isDismissed('1.0.8'), false);
  prefs.clear();
  assert.equal(prefs.isDismissed('1.0.7'), false);
});

test('hidden window uses toast without blocking dialog or marking UI popup seen until visible', async () => {
  const dialogs = [], toasts = [];
  let visible = false, state = { phase: 'downloading', next: '1.0.7', size: 5000, progress: 0 };
  const prompts = createPrompts({
    dialog: { async showMessageBox(opts) { dialogs.push(opts); return { response: 0 }; } },
    getMainWindow: () => null,
    isBusy: () => false,
    isClosing: () => false,
    getClient: () => ({ status: () => state, restart: () => {} }),
    isWindowVisible: () => visible,
    hasUiPrompt: () => visible,
    showNotification: s => toasts.push(`${s.phase}:${s.next}`),
  });
  prompts.show(state);
  assert.equal(dialogs.length, 0);
  assert.deepEqual(toasts, ['downloading:1.0.7']);
  state = { phase: 'ready', next: '1.0.7', size: 5000, automatic: true };
  prompts.show(state);
  assert.deepEqual(toasts, ['downloading:1.0.7', 'ready:1.0.7']);
  // Window opens -> non-blocking in-app UI handles it without modal MessageBox stealing focus
  visible = true;
  prompts.show(state);
  assert.equal(dialogs.length, 0);
});
