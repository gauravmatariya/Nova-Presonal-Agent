'use strict';
// Developer-only first provisioning. Never distribute this CLI or pass credentials in argv.
const {openStore,loginDigest,passwordHash} = require('./desktop/services/accounts.cjs');
const {randomBytes,randomUUID} = require('node:crypto');
const {readFileSync} = require('node:fs');

async function main(){
  const {dir,name,login,password} = JSON.parse(readFileSync(0,'utf8').replace(/^\uFEFF/,''));
  if (!require('node:path').isAbsolute(dir) || !name?.trim()) throw Error();
  const salt = randomBytes(16).toString('hex');
  const verifier = await passwordHash(password,salt,8);
  const db = openStore(dir);
  try {
    const id = randomUUID();
    db.prepare("INSERT INTO accounts(id,login,name,salt,verifier,role,created) VALUES(?,?,?,?,?,'owner',?)")
      .run(id,loginDigest(login),name.trim(),salt,verifier,Date.now());
    console.log(JSON.stringify({id,role:'owner'}));
  } finally {db.close();}
}
main().catch(()=>{console.error('Owner provisioning failed. Check input, duplicate login or existing owner.');process.exitCode=1;});
