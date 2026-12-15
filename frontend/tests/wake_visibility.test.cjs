'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {EventEmitter} = require('node:events');
const {createWakeVisibility} = require('../desktop/services/wake_visibility.cjs');
const {WakeLifecycleController} = require('../desktop/services/wake_lifecycle.cjs');

test('full window suppresses background wake until minimize, native hide or tray opacity hide', () => {
  let enabled = true, win;
  const actions = [];
  const policy = createWakeVisibility({
    main:()=>win, enabled:()=>enabled,
    resume:()=>actions.push('resume'), pause:()=>actions.push('pause'),
    releaseCapture:()=>actions.push('release'), hideOverlay:()=>actions.push('hide'),
  });
  policy.sync();
  assert.deepEqual(actions,['resume']);
  win = Object.assign(new EventEmitter(),{
    minimized:false, visible:true, opacity:1,
    isDestroyed:()=>false, isMinimized(){return this.minimized},
    isVisible(){return this.visible}, getOpacity(){return this.opacity},
  });
  policy.watch(win);
  assert.equal(policy.allowed(),false);
  assert.deepEqual(actions.slice(1),['release','hide','pause']);
  win.minimized=true;
  win.emit('minimize');
  assert.equal(actions.at(-1),'resume');
  win.minimized=false;
  win.emit('restore');
  assert.equal(actions.at(-1),'pause');
  win.visible=false;
  win.emit('hide');
  assert.equal(actions.at(-1),'resume');
  win.visible=true;
  win.emit('show');
  assert.equal(actions.at(-1),'pause');
  win.opacity=0;
  policy.sync();
  assert.equal(policy.allowed(),true);
  enabled=false;
  policy.sync(true);
  assert.equal(actions.at(-1),'pause');
  assert.equal(policy.allowed(),false);
});

test('wake during collapse or recovery cannot be erased by a stale timer',async()=>{
  const life = new WakeLifecycleController();
  life.init({});
  try {
    life.onWakeDetected({wakePhrase:'Nova',sessionId:'a'});
    life.endInteractionSession({reason:'DISMISS_BTN'});
    assert.equal(life.onWakeDetected({wakePhrase:'Hey Noah',sessionId:'b'}),true);
    life.forceRecovery();
    assert.equal(life.onWakeDetected({wakePhrase:'Nova',sessionId:'c'}),true);
    await new Promise(r=>setTimeout(r,560));
    assert.equal(life.isSessionActive('c'),true);
  } finally { life.clearWorkspace(); }
});

test('work handed to main finishes once and resets on sign-out',()=>{
  const life = new WakeLifecycleController();
  life.init({});
  life.onWakeDetected({wakePhrase:'Nova',sessionId:'a'});
  const first=life.beginCommand(), second=life.beginCommand();
  life.handedToMain=true;
  life.finishCommand(first);
  assert.equal(life.isSessionActive('a'),true);
  life.finishCommand(second);
  assert.equal(life.isSessionActive('a'),false);
  life.clearWorkspace();
  assert.equal(life.handedToMain,false);
  assert.equal(life.onWakeDetected({wakePhrase:'Noah',sessionId:'b'}),true);
  life.clearWorkspace();
});
