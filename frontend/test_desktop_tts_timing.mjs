import {test} from 'node:test';
import assert from 'node:assert/strict';
import queue from './src/services/desktopTtsQueue.js';

test('main-window Speaking waits for decoded audio and source start', async () => {
  const states=[];
  let ready;
  const bufferPromise=new Promise(resolve=>{ready=resolve;});
  const source={connect(){},start(){states.push('audio-start');queueMicrotask(()=>this.onended());}};
  queue._getAudioContext=()=>({state:'running',createBufferSource:()=>source});
  queue._getVoiceController=()=>({notifyTtsPlaybackState:s=>states.push(s)});
  queue._analyser={frequencyBinCount:1,getByteFrequencyData(){}};
  queue._callbacks={onSentenceStart:()=>states.push('sentence-start')};
  queue._isStopped=false;queue._isStreamDone=false;
  queue._queue=[{id:1,text:'Hello',promise:bufferPromise}];
  const run=queue._playNext();
  assert.deepEqual(states,[]);
  ready({duration:1});
  await run;
  clearInterval(queue._ampInterval);
  assert.deepEqual(states,['audio-start','PLAYING','sentence-start']);
});
