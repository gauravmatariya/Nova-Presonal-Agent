'use strict';
const fs = require('node:fs');
const path = require('node:path');
const asar = require('@electron/asar');

function checkPayload(files, read, root) {
  const names = new Set(files.map(name => name.replaceAll('\\','/').replace(/^\//,'')));
  if ([...names].some(name => /\.vrm$|^desktop\/window\/hologram\.cjs$|^dist\/reference\//i.test(name)))
    throw Error('Obsolete avatar or reference media in Windows package. Rebuild the original Nova app.');
  for (const directory of ['desktop','dist']) {
    const folder = path.join(root,directory);
    for (const relative of fs.readdirSync(folder,{recursive:true})) {
      const local = path.join(folder,relative);
      if (!fs.statSync(local).isFile()) continue;
      const file = directory + '/' + relative.replaceAll('\\','/');
      if (!names.has(file) || !fs.readFileSync(local).equals(read(file)))
        throw Error('Stale packaged file: ' + file);
    }
  }
}
function checkArchive(archive, root) {
  checkPayload(asar.listPackage(archive), name => asar.extractFile(archive,path.normalize(name)),root);
}
if (require.main === module) {
  const root = path.resolve(__dirname,'..');
  const archive = path.join(root,'dist_electron/win-unpacked/resources/app.asar');
  checkArchive(archive,root);
  console.log('Desktop package matches current desktop and renderer files.');
}
module.exports = {checkPayload,checkArchive};
