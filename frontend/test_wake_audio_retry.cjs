'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync(__dirname+'/public/wake_background.html','utf8');
const rms=chunks=>Math.sqrt(chunks.reduce((n,c)=>n+c.reduce((s,x)=>s+x*x,0),0)/chunks.reduce((n,c)=>n+c.length,0));
const silence=()=>new Float32Array(1600);
const voice=()=>new Float32Array(1600).fill(.04);
const shortName=()=>[silence(),silence(),voice(),voice(),...Array.from({length:6},silence)];
function fixture(){
  const calls=[],waiters=[];
  const s=vm.createContext({Float32Array,Date,BASE_RMS_THRESHOLD:.028,MIN_UTTERANCE_RMS:.030,
    computeAverageRMS:rms,isSpeaking:false,isPaused:false,isCommandCaptureActive:false,
    waitingForPostWakeCommand:false,isLiveModeActive:false,captureGeneration:0,
    isTranscribing:false,pendingUtterance:null,pendingWakeCommand:'',wsConnected:false,lastSttTime:0,log(){},warn(){},sendToMain(){},
    downsampleBuffer:x=>x,encodeWAV:x=>x,matchWakeWord:()=>null,
    transcribeAudio(blob,command){calls.push({blob,command});return new Promise(r=>waiters.push(r))}});
  vm.runInContext(html.slice(html.indexOf('  function hasSustainedSpeech'),html.indexOf('  function releaseMicrophoneHardware')),s);
  return {s,calls,waiters};
}
test('short spoken name survives silence padding; quiet noise and isolated clicks do not',()=>{
  const {s}=fixture();
  assert.ok(rms(shortName())<.03);
  assert.equal(s.hasSustainedSpeech(shortName(),16000),true);
  assert.equal(s.hasSustainedSpeech([voice(),...Array.from({length:9},silence)],16000),false);
  assert.equal(s.hasSustainedSpeech([new Float32Array(16000).fill(.02)],16000),false);
});
test('busy recognition retains and processes the latest short wake attempt',async()=>{
  const {s,calls,waiters}=fixture();
  const first=s.processUtterance(shortName(),16000);
  await s.processUtterance(shortName(),16000);
  assert.equal(calls.length,1);assert.ok(s.pendingUtterance);
  waiters.shift()('');await first;
  assert.equal(calls.length,2);assert.equal(calls[1].command,false);
  waiters.shift()('');await new Promise(setImmediate);
  assert.equal(s.isTranscribing,false);
});
test('Close invalidates queued audio instead of waking from an old attempt',async()=>{
  const {s,calls,waiters}=fixture();
  const first=s.processUtterance(shortName(),16000);
  await s.processUtterance(shortName(),16000);s.captureGeneration++;
  waiters.shift()('');await first;
  assert.equal(calls.length,1);assert.equal(s.pendingUtterance,null);
});
test('standby queued audio is never reinterpreted as an authorized command',async()=>{
  const {s,calls,waiters}=fixture();
  const first=s.processUtterance(shortName(),16000);
  await s.processUtterance(shortName(),16000);s.isCommandCaptureActive=true;
  waiters.shift()('');await first;assert.equal(calls.length,1);
});

test('standby cloud traffic is bounded when offline wake is connected',async()=>{
  const {s,calls}=fixture();s.wsConnected=true;s.lastSttTime=Date.now();
  await s.processUtterance(shortName(),16000);assert.equal(calls.length,0);
});
