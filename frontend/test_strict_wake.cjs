'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/public/wake_background.html', 'utf8');
const context = vm.createContext({});
vm.runInContext(html.slice(html.indexOf('  var NOVA_LATIN'), html.indexOf('  function handleWakeDetected')), context);
test('standby rejects incomplete wake, embedded mentions and word prefixes', () => {
  for (const text of ['wake up','wack up','pick up nova','noahs','novation','supernova','we talked about noah','we talked about nova','किसी ने नोवा कहा']) {
    assert.equal(context.matchWakeWord(text), null, text);
  }
});
test('deliberate English/Hindi wake keeps full same-breath command', () => {
  for (const prefix of ['Hey Nova','Nova','Okay Nova','Wake up Nova','हे नोवा','Noah','Hey Noah','Novah','Hay Noah','Wack up Noah','हे नोआ']) {
    assert.equal(context.matchWakeWord(prefix + ', YouTube kholo').remainder, 'YouTube kholo');
    assert.equal(context.isWakeOnlyString(prefix), true);
    assert.equal(context.isWakeOnlyString(prefix + ', YouTube kholo'), false);
  }
});
