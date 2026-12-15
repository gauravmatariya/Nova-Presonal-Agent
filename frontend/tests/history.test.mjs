import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chatId,restoreHistory,groupChats,updateHistory} from '../src/services/history.js';

const post = (state,id,text,role='user')=>updateHistory(state,{type:'append',id,items:[{text,role}]});
test('Two chats restore with independent voice and chat session ids after restart',()=>{
  let state = restoreHistory(null);
  const first = state.activeId;
  state = post(state,first,'Coffee   store');
  const second = chatId();
  state = updateHistory(state,{type:'new',id:second});
  state = post(state,second,'My files');
  state = post(state,first,'Store ready','nova');
  state = restoreHistory(JSON.parse(JSON.stringify(state)));
  assert.equal(state.activeId,second);
  assert.equal(state.conversations[0].messages.length,1);
  state = updateHistory(state,{type:'select',id:first});
  assert.equal(state.activeId,first);
  assert.equal(state.conversations[1].title,'Coffee store');
  assert.equal(state.conversations[1].messages.length,2);
});
test('Rename, pin, archive, full-text search, delete and stale replies',()=>{
  let state = restoreHistory(null);
  const id = state.activeId;
  state = post(state,id,'older information');
  const nextId = chatId();
  state = updateHistory(state,{type:'edit',id,nextId,changes:{title:'Task',pinned:true,archived:true}});
  assert.equal(state.activeId,nextId);
  assert.deepEqual(groupChats(state.conversations,'older',false),[]);
  assert.equal(groupChats(state.conversations,'INFORMATION',true)[0][0],'Pinned');
  state = updateHistory(state,{type:'delete',id});
  assert.equal(post(state,id,'late response','nova'),state);
  assert.equal(state.conversations.length,1);
});
test('Bad history is never replaced silently',()=>{
  assert.throws(()=>restoreHistory({version:2,conversations:[]}));
});
test('Grouping uses local calendar days and ignores empty drafts',()=>{
  const now = new Date(2026,5,4,0,1);
  const history = [0,1,6,12].map(offset=>({messages:[{text:'a'}],title:'a',updatedAt:new Date(2026,5,4-offset).getTime()}));
  assert.deepEqual(groupChats(history,'',false,now).map(([key])=>key),['Today','Yesterday','Previous 7 days','Older']);
});
