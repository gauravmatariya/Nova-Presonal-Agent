// Run with node tests/silent_chat.cjs. The isolated renderer uses no real account,
// microphone, speaker, backend, or production files.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
if (!process.versions.electron) {
  const tmp = fs.realpathSync(require('node:os').tmpdir());
  const base = fs.mkdtempSync(path.join(tmp, 'nova-chat-test-'));
  try {
    const child = require('node:child_process').spawnSync(require('electron'), [__filename, base], {
      stdio:'inherit', timeout:30000, windowsHide:true,
    });
    if (child.error) throw child.error;
    process.exitCode = child.status ?? 1;
  } finally {
    assert.equal(path.dirname(fs.realpathSync(base)), tmp);
    assert.match(path.basename(base), /^nova-chat-test-[a-zA-Z0-9]{6}$/);
    fs.rmSync(base, {recursive:true, force:true, maxRetries:4});
  }
  return;
}
const { app, BrowserWindow } = require('electron');
app.setPath('userData', process.argv[2]);
app.commandLine.appendSwitch('mute-audio');
app.commandLine.appendSwitch('disable-background-networking');

async function run() {
  const {build} = await import('vite');
  const result = await build({
    root:path.resolve(__dirname, '..'),
    logLevel:'error',
    define:{'process.env.NODE_ENV':'"production"'},
    build:{write:false, lib:{entry:path.resolve(__dirname,'../src/App.jsx'),formats:['iife'],name:'NovaTest'}},
    plugins:[{
      name:'isolated-chat-test',
      transform(code, id) {
        if (id.endsWith('/src/App.jsx')) return code + `
          import {createRoot} from 'react-dom/client';
          import {createElement} from 'react';
          import AccountGate from './AccountGate.jsx';
          window.controller = voiceController;
          voiceController.verifyMicrophoneAccess = async () => {
            window.micProbes++;
            return {available:true};
          };
          voiceController._ensureHardwareStream = async () => {};
          voiceController._startVADLoop = () => {};
          createRoot(document.body.appendChild(document.createElement('div'))).render(
            createElement(AccountGate, null, createElement(App)));
        `;
      },
    }],
  });
  const bundle = [result].flat()[0].output.find(out => out.type === 'chunk').code;
  const win = new BrowserWindow({show:false,webPreferences:{backgroundThrottling:false,partition:'nova-chat-test'}});
  win.webContents.on('console-message', details=>{ if (details.level==='error') console.error(details.message) });
  win.webContents.session.setPermissionRequestHandler((_w,_permission,answer)=>answer(false));
  win.webContents.session.webRequest.onBeforeRequest({urls:['http://*/*','https://*/*']},(_details,done)=>done({cancel:true}));
  const js = script => win.webContents.executeJavaScript(script);
  async function until(predicate) {
    for (let i=0; i<150; i++) {
      if (await js(predicate)) return;
      await new Promise(resolve=>setTimeout(resolve,25));
    }
    throw Error('Timed out on '+predicate+' '+await js('document.body.innerText.slice(-250)'));
  }
  async function mount(overlay) {
    await win.loadURL('data:text/html,<html><body></body></html>'+(overlay?'?mode=wake-overlay':''));
    await js(`
      if(!crypto.randomUUID) crypto.randomUUID=()=> '00000000-0000-4000-a000-'+String(Math.random()).slice(2,14);
      window.events=[];
      window.micProbes=0;
      window.account={role:'user',name:'Test',permissions:{microphone:!!location.search}};
      window.$=selector=>document.querySelector(selector);
      window.NovaOrb=()=>({destroy(){}});
      window.novaDesktop={
        localPort:8000,
        account:async(action,payload)=>{
          if(action==='permissions') account.permissions=payload.permissions;
          if(action==='permissions'||action==='session')return {...account};
          if(!['conversation','historyLoad','historySave'].includes(action))events.push(action);
        },
        repairService:async()=>true,
        deviceCheck:async()=>({version:'test',gateway:'Configured',mic:'granted'}),
        onOverlayStateUpdate:cb=>{ window.wake=cb },
        onStartLiveVoice:cb=>{ window.startLive=cb },
        notifyWakeSpeakingStart:()=>events.push('speaking'),
        notifyWakeSpeakingDone:()=>events.push('ended'),
      };
      window.fetch=async(url,options)=>{
        if(url.endsWith('/health'))return new Response();
        if(url.endsWith('/api/system/resource-mode'))return Response.json({
          gateway_device:'f'.repeat(32),local_compute:{active_models:{text:'DmlExecutionProvider'}}
        });
        if(url.endsWith('/api/plugins/search-folders'))return new Response('',{status:403});
        if(url.endsWith('/api/tts')){ events.push('tts'); return new Response(new Uint8Array([1])); }
        const {message}=JSON.parse(options.body);
        events.push(message);
        if(message==='wait')return new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(options.signal.reason)));
        if(message==='error')return new Response('',{status:503});
        const text='Reply for '+message;
        const chunks=[{type:'sentence',text},{type:'done',full_text:text}];
        return new Response(chunks.map(e=>'data: '+JSON.stringify(e)).join('\\n\\n'));
      };
      window.AudioContext=class {
        constructor(){ events.push('audio-context') }
        createAnalyser(){return {connect(){},frequencyBinCount:1}}
        async decodeAudioData(){return {duration:1}}
        createBufferSource(){return {connect(){},start(){ events.push('audio-start');queueMicrotask(()=>this.onended()) }}}
      };
      speechSynthesis.speak=()=>events.push('browser-speech');
      window.send=async message=>{
        const input=$('textarea');
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(input,message);
        input.dispatchEvent(new Event('input',{bubbles:true}));
        await new Promise(resolve=>setTimeout(resolve,10));
        $('.nw-send').click();
      };
      void 0;
    `);
    await js(bundle+';void 0;');
  }
  await mount(false);
  await until("window.startLive && $('textarea')");
  await js('startLive()');
  assert.equal(await js('controller.isLiveMode() || micProbes > 0'),false);
  assert.equal(await js("$('[aria-label=\"Live voice\"]').disabled"),true);
  await js("$('.na-avatar').click()");
  assert.doesNotMatch(await js("$('dialog').innerText"),/Dashboard|Providers|API keys?/i);
  await js("$('.na-dialog nav button:nth-child(4)').click()");
  await until("$('.na-pane .na-mini-btn')!==null");
  await js("$('.na-pane .na-mini-btn').click()");
  await until("$('.na-pane code')?.textContent==='f'.repeat(32)");
  assert.doesNotMatch(await js("$('.na-pane').innerText"),/DmlExecutionProvider|API keys?|Groq|OpenAI/i);
  await js("$('.na-dialog nav button:nth-child(2)').click()");
  await until("$('[name=microphone]')!==null");
  await js("$('[name=microphone]').click();$('.na-pane .na-primary').click()");
  await until("window.startLive && $('textarea') && !$('[aria-label=\"Live voice\"]').disabled");
  await js("$('.nova-center-core').click();startLive()");
  await until("controller.isLiveMode()");
  await js("controller._setState('LIVE_PROCESSING');controller._listeners.onCommand('tray command')");
  await until("document.body.innerText.includes('Reply for tray command') && controller._state==='LIVE_LISTENING'");
  await js("$('[aria-label=\"Live voice\"]').click()");
  await until("!controller.isLiveMode()");
  await js("send('typed')");
  await until("document.body.innerText.includes('Reply for typed')");
  await js("send('error')");
  await until("document.body.innerText.includes('Incomplete')");
  await js("$('[aria-label=\"Live voice\"]').click()");
  await until("controller.isLiveMode()");
  await js("controller._setState('LIVE_PROCESSING');controller._listeners.onCommand('mic command')");
  await until("document.body.innerText.includes('Reply for mic command') && controller._state==='LIVE_LISTENING'");
  await js("controller._setState('LIVE_PROCESSING');controller._listeners.onCommand('wait')");
  await until("$('.nw-activity')!==null && events.includes('wait')");
  await js("$('.nw-send').click()");
  await until("!$('.nw-activity') && controller._state==='LIVE_LISTENING'");
  assert.deepEqual(await js('events'), ['tray command','typed','error','mic command','wait']);
  console.log('PASS silent chat, tray, typed, errors, orb, Live Mode, stop and mic rearm');
  await js("$('.na-avatar').click();$('.na-dialog nav button:nth-child(2)').click()");
  await until("$('[name=microphone]')?.checked===true");
  await js("$('[name=microphone]').click();$('.na-pane .na-primary').click()");
  await until("!controller.isLiveMode() && $('[aria-label=\"Live voice\"]').disabled");
  await js('startLive()');
  assert.equal(await js('controller.isLiveMode()'),false);
  console.log('PASS permission denial, grant, revocation, user settings and support ID');
  await mount(true);
  await until("typeof window.wake==='function'");
  await js("wake({state:'WAKING',sessionId:'test',wakePhrase:'Hey Nova',command:'hello there'})");
  await until("events.includes('ended')");
  assert.equal(await js("events.filter(e=>e==='audio-start').length"),1);
  assert.equal(await js("events.filter(e=>e==='tts').length"),1);
  console.log('PASS wake overlay used TTS and started playback once');
}

app.whenReady().then(run).then(()=>app.exit(0), error=>{console.error(error);app.exit(1)});
