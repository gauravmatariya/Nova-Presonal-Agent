'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
function fixture(){
  const timers=[], messages=[];
  const mod={exports:{}};
  vm.runInNewContext(fs.readFileSync(__dirname+'/desktop/services/wake_lifecycle.cjs','utf8'),{
    module:mod,console:{log(){},warn(){}},Date,
    setTimeout(fn,ms){const timer={fn,ms};timers.push(timer);return timer},
    clearTimeout(timer){if(timer)timer.cancelled=true}
  });
  const life=new mod.exports.WakeLifecycleController();
  life.init({showOverlay:()=>true,hideOverlay:()=>messages.push('hide'),
    sendToBackground:(channel)=>messages.push(channel),sendToOverlay(){},resetVoiceSession(){}});
  return {life,messages,fire(ms){const t=timers.findLast(t=>t.ms===ms&&!t.cancelled);assert.ok(t,'timer '+ms);t.cancelled=true;t.fn()}};
}
test('wake without a command times out, rearms and accepts a second wake',()=>{
  const f=fixture();
  assert.equal(f.life.onWakeDetected({wakePhrase:'Nova',sessionId:'first'}),true);
  assert.equal(f.life.commandInFlight,false);
  f.fire(15000);
  assert.equal(f.life.isSessionActive(),false);
  assert.ok(f.messages.includes('wake:reset-to-standby'));
  f.fire(380);f.fire(150);
  assert.equal(f.life.getState(),'ARMED');
  assert.equal(f.life.onWakeDetected({wakePhrase:'Hey Noah',sessionId:'second'}),true);
  assert.equal(f.life.currentSessionId,'second');
});
test('idle watchdog never cancels a dispatched command',()=>{
  const f=fixture();
  f.life.onWakeDetected({wakePhrase:'Nova',sessionId:'busy'});
  f.life.clearSessionWatchdog();
  f.life.resetSessionWatchdog();
  f.fire(15000);
  assert.equal(f.life.isSessionActive('busy'),true);
  assert.equal(f.life.commandInFlight,true);
  f.life.endInteractionSession({reason:'USER_CLOSE'});
  assert.equal(f.life.commandInFlight,false);
  assert.equal(f.life.isSessionActive(),false);
});

test('recognition gets a bounded longer window without disabling idle recovery',()=>{
  const f=fixture();f.life.onWakeDetected({wakePhrase:'Nova',sessionId:'recognizing'});
  f.life.resetSessionWatchdog(40000);
  assert.equal(f.life.commandInFlight,false);
  f.fire(40000);assert.equal(f.life.isSessionActive(),false);
});
test('stale renderer timeout cannot close a newer session',()=>{
  const source=fs.readFileSync(__dirname+'/desktop/ipc/index.cjs','utf8');
  const start=source.indexOf("  ipcMain.on('wake:timeout'");
  const end=source.indexOf('\n  });',start)+7;
  let handler;
  const life={isSessionActive:id=>id==='new',isLiveMode:false,isSpeaking:false,commandInFlight:false,
    endInteractionSession(){this.ended=true}};
  vm.runInNewContext(source.slice(start,end),{ipcMain:{on:(name,fn)=>handler=fn},wakeLifecycle:life,_isLiveMode:false,console:{log(){}}});
  handler({}, {sessionId:'old'});assert.equal(life.ended,undefined);
  handler({}, {sessionId:'new'});assert.equal(life.ended,true);
});

test('ended microphone tracks recover but live or intentionally paused tracks do not restart',()=>{
  const html=fs.readFileSync(__dirname+'/public/wake_background.html','utf8');
  const source=html.slice(html.indexOf('  function checkAudioHealth()'),html.indexOf('  window.__novaWakeDiagnostics'));
  let restarts=0,resumes=0;
  const state=vm.createContext({isPaused:false,audioInitInProgress:false,lastAudioFrameAt:Date.now(),Date,
    audioStream:{getAudioTracks:()=>[{readyState:'ended'}]},audioContext:{state:'running',resume:()=>{resumes++;return Promise.resolve()}},
    initAudioEngine:()=>{restarts++}});
  vm.runInContext(source,state);state.checkAudioHealth();assert.equal(restarts,1);
  state.audioInitInProgress=true;state.checkAudioHealth();assert.equal(restarts,1);
  state.audioInitInProgress=false;state.audioStream.getAudioTracks=()=>[{readyState:'live'}];state.checkAudioHealth();assert.equal(restarts,1);
  state.audioContext.state='suspended';state.checkAudioHealth();assert.equal(resumes,1);
  state.isPaused=true;state.audioStream=null;state.checkAudioHealth();assert.equal(restarts,1);
});
