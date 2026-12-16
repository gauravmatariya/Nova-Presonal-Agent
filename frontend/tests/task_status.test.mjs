import test from 'node:test';
import assert from 'node:assert/strict';
import { taskProgress, taskOutcome } from '../src/services/taskStatus.js';
import { askBrainStream, abortBrainRequest } from '../src/services/brain.js';
import { DesktopTTSQueue } from '../src/services/desktopTtsQueue.js';

const encode = events => events.map(e => 'data: '+JSON.stringify(e)).join('\n\n');

test('progress survives split UTF-8, heartbeats and duplicate terminal events', async t => {
  const bytes = new TextEncoder().encode(encode([
    {type:'status',message:'Preparing'},
    {type:'task_progress',text:'फ़ाइल check kar rahi hoon',completed:1,total:2},
    {type:'progress',status:'RUNNING'},
    {type:'done',full_text:'Check required',status:'NEEDS_USER',success:false,goals:[
      {goal:'Find file',state:'COMPLETED'}, {goal:'Edit file',state:'NEEDS_USER',error:'private'},
    ]},
    {type:'done',full_text:'Duplicate'},
  ]));
  t.mock.method(globalThis,'fetch', async url => url.endsWith('/health') ? new Response() :
    new Response(new ReadableStream({start(controller) {
      for (let i=0; i<bytes.length; i+=3) controller.enqueue(bytes.slice(i,i+3));
      controller.close();
    }})));
  const phases = [], outcomes = [];
  const ok = await askBrainStream('test', {
    onProgress(message,counts) { phases.push(taskProgress(phases.at(-1),message,counts)); },
    onDone(_,meta) { outcomes.push(taskOutcome(meta)); },
  });
  assert.equal(ok,true);
  assert.deepEqual(phases.map(p=>p.label),['Preparing','फ़ाइल check kar rahi hoon']);
  assert.deepEqual(phases.at(-1).counts,{completed:1,total:2});
  assert.deepEqual(outcomes,[{label:'Needs your input',items:[
    {title:'Find file',label:'Completed'}, {title:'Edit file',label:'Needs your input'},
  ]}]);
});

test('a partial stream fails once without retrying the action', async t => {
  let calls = 0;
  t.mock.method(globalThis,'fetch', async url => {
    if (url.endsWith('/health')) return new Response();
    calls++;
    return new Response(encode([{type:'sentence',text:'Started'}]));
  });
  const partial = [];
  const ok = await askBrainStream('test', {onSentence:text=>partial.push(text),onDone:()=>partial.push('done')});
  assert.equal(ok,false);
  assert.equal(calls,1);
  assert.deepEqual(partial,['Started']);
});

test('finishing an aborted stream cannot detach a newer one', async t => {
  const streams = [], replies = [];
  t.mock.method(globalThis,'fetch', async (url, options) => {
    if (url.endsWith('/health')) return new Response();
    return new Response(new ReadableStream({start(controller) {
      streams.push({controller,signal:options.signal});
    }}));
  });
  const callbacks = {onDone:text=>replies.push(text)};
  const first = askBrainStream('one',callbacks);
  await new Promise(resolve=>setImmediate(resolve));
  const second = askBrainStream('two',callbacks);
  await new Promise(resolve=>setImmediate(resolve));
  const finish = stream => stream.controller.enqueue(new TextEncoder().encode(encode([{type:'done',full_text:'late'}])+'\n'));
  finish(streams[0]);
  await first;
  abortBrainRequest();
  assert.equal(streams[1].signal.aborted,true);
  finish(streams[1]);
  await second;
  assert.deepEqual(replies,[]);
});

test('no fake progress, success or metadata for plain chat', () => {
  const phase = taskProgress(null,'Checking files',{completed:0,total:2,goalId:'one'});
  assert.equal(taskProgress(phase,'RUNNING'),phase);
  assert.equal(taskProgress(phase,'Other task',{completed:3,total:2,goalId:'two'}).counts,null);
  assert.equal(taskOutcome({success:true}),null);
  assert.equal(taskOutcome({status:'SUCCESS',success:false}).label,'Incomplete');
  assert.equal(taskOutcome({success:false,status:'CANCELLED'}).label,'Cancelled');
});

test('stopping while a clip decodes does not play or drain the replacement session', async () => {
  const queue = new DesktopTTSQueue();
  const clips = [];
  let starts = 0, ends = 0;
  queue._getAudioContext = () => ({createBufferSource() { starts++; throw Error('unexpected stale clip'); }});
  queue._fetchAndDecode = item => new Promise(resolve=>clips.push({item,resolve}));
  queue.startSession({onEnd:()=>ends++});
  queue.enqueue('Old response');
  queue.startSession({onEnd:()=>ends++});
  queue.enqueue('New response');
  queue.setStreamComplete();
  assert.equal(clips[0].item.abortCtrl.signal.aborted,true);
  clips[0].resolve({});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(starts,0);
  assert.equal(ends,0);
  clips[1].resolve(null);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(ends,1);
});

test('typed audio starts only on playback and keeps Live Mode off', async () => {
  const queue = new DesktopTTSQueue();
  const events = [];
  queue.setVoiceController({isLiveMode:()=>false, notifyTtsPlaybackState:state=>events.push(state)});
  queue._analyser = {frequencyBinCount:1};
  queue._getAudioContext = () => ({createBufferSource() {
    return {connect(){}, start() { events.push('start'); queueMicrotask(()=>this.onended()); }};
  }});
  queue._fetchAndDecode = async () => ({});
  queue.startSession({onSentenceStart:()=>events.push('speaking'),onEnd:()=>events.push('done')});
  queue.enqueue('Typed response');
  queue.setStreamComplete();
  assert.deepEqual(events,['IDLE']);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(events,['IDLE','start','speaking','ENDING','done']);
});

test('askBrainStream forwards needs_user and event.error causes cleanly', async t => {
  const errs = [], prompts = [];
  t.mock.method(globalThis, 'fetch', async url => url.endsWith('/health') ? new Response() :
    new Response(encode([
      { type: 'needs_user', message: 'Click fullscreen button on player.' },
      { type: 'error', error: 'Player blocked without user gesture.' },
    ])));
  const ok = await askBrainStream('test', {
    onNeedsUser: msg => prompts.push(msg),
    onError: msg => errs.push(msg),
  });
  assert.equal(ok, false);
  assert.deepEqual(prompts, ['Click fullscreen button on player.']);
  assert.deepEqual(errs, ['Player blocked without user gesture.']);
});
