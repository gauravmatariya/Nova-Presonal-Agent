'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {EventEmitter}=require('node:events');

test('Speaking follows actual playback acknowledgement; stale events cannot restart it',async()=>{
  let callback, packet, visible=true, started=0;
  const states=[];
  const module={exports:{}};
  const background={sendTtsStop(){},notifySpeakingStart(){},notifySpeakingDone(){},
    getWakeBackgroundWindow:()=>({}),sendPlayMp3:data=>{packet=data;}};
  vm.runInNewContext(fs.readFileSync(__dirname+'/desktop/services/nova_voice_manager.cjs','utf8'),{
    module,Buffer,__dirname,process:{env:{}},console:{log(){},warn(){},error(){}},
    setTimeout,clearTimeout,setInterval,clearInterval,
    require:name=>name==='fs'?{existsSync:()=>false}:name==='http'?{
      request(url,opts,cb){callback=cb;const req=new EventEmitter();
        Object.assign(req,{write(){},end(){},destroy(){}});return req;}
    }:name==='electron'?{BrowserWindow:{getAllWindows:()=>[{
      isDestroyed:()=>false,isVisible:()=>visible,isMinimized:()=>false,
      webContents:{getURL:()=> 'wake_overlay.html'}
    }]}}:name.endsWith('wake_background.cjs')?background:
    name.endsWith('wake_lifecycle.cjs')?{wakeLifecycle:{isSessionActive:()=>true,
      onSpeakingStart(){started++;},onSpeakingDone(){}}}:require(name)
  });
  const voice=module.exports;
  const options={sessionId:'active',isLiveMode:true,overlayBridge:{
    sendToOverlay:(channel,data)=>states.push(data.state)}};
  const pending=voice.speak('A prepared local voice reply',()=>{},options);
  assert.equal(started,0);
  const response=new EventEmitter();response.statusCode=200;response.headers={'content-type':'audio/wav'};
  callback(response);response.emit('data',Buffer.alloc(400));response.emit('end');
  assert.equal(packet.mimeType,'audio/wav');
  assert.equal(states.includes('LIVE_SPEAKING'),false);
  voice.handleMp3PlaybackStarted({id:'stale'});
  assert.equal(started,0);
  voice.handleMp3PlaybackStarted({id:packet.id});
  voice.handleMp3PlaybackStarted({id:packet.id});
  assert.equal(started,1);
  assert.equal(states.at(-1),'LIVE_SPEAKING');
  voice.handleMp3PlaybackDone({id:packet.id});
  await pending;
  voice.handleMp3PlaybackStarted({id:packet.id});
  assert.equal(started,1);
});
