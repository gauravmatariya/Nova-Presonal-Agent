import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { build } from 'vite';
import payload from '../scripts/check-desktop-payload.cjs';
import asar from '@electron/asar';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const root = fileURLToPath(new URL('../', import.meta.url));
test('publisher refuses old Windows builds before any upload', () => {
  for (const name of ['\\dist\\models\\nova.vrm','/desktop/window/hologram.cjs','dist/reference/movie.mp4'])
    assert.throws(()=>payload.checkPayload([name],null,root),/Obsolete/);
  assert.throws(()=>payload.checkPayload([],null,root),/Stale packaged file/);
});

test('publisher compares native ASAR paths and rejects changed bytes', async t => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(),'nova-archive-'));
  t.after(()=>fs.rmSync(base,{recursive:true,force:true}));
  const folder = path.join(base,'source');
  const archive = path.join(base,'test.asar');
  for (const file of ['desktop/main/index.cjs','dist/assets/test.js']) {
    const target = path.join(folder,file);
    fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.writeFileSync(target,'fixture');
  }
  await asar.createPackage(folder,archive);
  payload.checkArchive(archive,folder);
  fs.writeFileSync(path.join(folder,'desktop/main/index.cjs'),'changed');
  assert.throws(()=>payload.checkArchive(archive,folder),/Stale packaged file/);
});

test('production frontend keeps the wake orb and omits avatar and reference media', async () => {
  const {output} = await build({root, build:{write:false}, logLevel:'error'});
  const files = new Map(output.map(item=>[item.fileName,item]));
  for (const file of ['wake_overlay.html','wake_background.html',
    'wake-orb.js','wake-surface.css','favicon.svg']) assert.ok(files.has(file),file);
  assert.deepEqual([...files.keys()].filter(name=>/\.vrm$|\.mp4$|^reference\//.test(name)),[]);
  assert.ok(!output.some(item => /HologramView|NovaCompanion|three-vrm/.test(item.fileName)));
  const app = output.find(item=>item.facadeModuleId?.endsWith('/src/App.jsx'));
  const initial = new Set([app.fileName]);
  for (const name of initial) {
    const bundle = files.get(name);
    assert.doesNotMatch(bundle.code,/WebGLRenderer|VRMLoaderPlugin|DesktopTTSQueue/);
    for (const child of bundle.imports) initial.add(child);
  }
  assert.ok(!app.dynamicImports.some(name=>name.includes('HologramView')));
  assert.ok(app.dynamicImports.some(name=>name.includes('WakeOverlay')));
  const size = item=>Buffer.byteLength(item.code || item.source);
  console.log('Initial chat JS bytes', [...initial].reduce((n,name)=>n+size(files.get(name)),0),
    'total renderer bytes',output.reduce((n,item)=>n+size(item),0));
});
