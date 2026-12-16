const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const html=fs.readFileSync(__dirname+'/public/wake_background.html','utf8');
function fixture(){
  const timers=[],events=[];
  const state=vm.createContext({Date,Math,console:{log(){}},log(){},
    isSpeaking:false,isPaused:false,isTranscribing:false,isCommandCaptureActive:false,isLiveModeActive:false,
    lastWakeTime:0,DEBOUNCE_MS:2000,activeSessionId:null,waitingForPostWakeCommand:false,
    isCapturing:true,activePcm:['first command syllables'],preRoll:['pre-roll'],wakeWs:null,
    pendingWakeCommand:'',postWakeTimeout:null,
    setTimeout(fn,ms){timers.push({fn,ms});return timers.length},clearTimeout(){},
    sendToMain:(channel,data)=>events.push({channel,data})});
  vm.runInContext(html.match(/const COMMAND_SILENCE_SHORT_MS\s*=\s*\d+;/)[0],state);
  vm.runInContext(html.slice(html.indexOf('  var NOVA_LATIN'),html.indexOf('  function sendToMain')),state);
  return {state,events,timers};
}
test('local wake keeps the in-flight audio for a same-breath command',()=>{
  const {state}=fixture();
  state.handleWakeDetected({rawText:'Nova YouTube kholo',sessionId:'local',engine:'VOSK_LOCAL_OFFLINE'});
  assert.equal(state.isCapturing,true);
  assert.equal(state.activePcm[0],'first command syllables');
});
test('final recognized wake-plus-command dispatches once after the silence interval',()=>{
  const {state,events,timers}=fixture();
  state.handleWakeDetected({rawText:'Hey Noah YouTube kholo',sessionId:'cloud',engine:'WEB_AUDIO_WHISPER'});
  assert.equal(events.filter(e=>e.channel==='wake:command-captured').length,0);
  assert.equal(timers[0].ms,1500);timers[0].fn();timers[0].fn();
  const commands=events.filter(e=>e.channel==='wake:command-captured');
  assert.equal(commands.length,1);assert.equal(commands[0].data.command,'YouTube kholo');
});
test('active transcription owns dispatch when the wake timer expires',()=>{
  const {state,events,timers}=fixture();
  state.handleWakeDetected({rawText:'Nova YouTube kholo',sessionId:'busy',engine:'WEB_AUDIO_WHISPER'});
  state.isTranscribing=true;
  timers[0].fn();
  assert.equal(events.filter(e=>e.channel==='wake:command-captured').length,0);
});
test('Close or a newer session invalidates the delayed same-breath command',()=>{
  const {state,events,timers}=fixture();
  state.handleWakeDetected({rawText:'Nova YouTube kholo',sessionId:'old',engine:'WEB_AUDIO_WHISPER'});
  state.activeSessionId='new';timers[0].fn();
  assert.equal(events.filter(e=>e.channel==='wake:command-captured').length,0);
});
