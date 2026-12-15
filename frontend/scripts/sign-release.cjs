// Keep the Ed25519 secret outside the repo, encrypted for this Windows account.
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const {execFileSync} = require('node:child_process');
const {payload,trusted} = require('../desktop/services/release_signature.cjs');
const home = path.join(process.env.LOCALAPPDATA,'NovaRelease');
const secret = path.join(home,'signing.dpapi');
const pin = path.join(__dirname,'../desktop/services/release_key.json');
function protect(data,op) {
  return execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',
    "$ErrorActionPreference='Stop';Add-Type -AssemblyName System.Security;[Convert]::ToBase64String([Security.Cryptography.ProtectedData]::"+op+"([Convert]::FromBase64String([Console]::In.ReadToEnd()),$null,'CurrentUser'))"],
    {input:data,windowsHide:true,encoding:'utf8'}).trim();
}
function sign(data) {
  const key=crypto.createPrivateKey({key:Buffer.from(protect(fs.readFileSync(secret,'utf8'),'Unprotect'),'base64'),format:'der',type:'pkcs8'});
  const signature=crypto.sign(null,data,key);
  if(!crypto.verify(null,data,require(pin),signature)) throw Error('Signing key mismatch');
  return signature.toString('base64');
}
module.exports={sign};
if(require.main!==module) return;
if(process.argv.includes('--init')){
  if(fs.existsSync(pin) || fs.existsSync(secret)) throw Error('Existing signing identity. Refusing to replace.');
  fs.mkdirSync(home,{recursive:true});
  const pair=crypto.generateKeyPairSync('ed25519');
  fs.writeFileSync(secret,protect(pair.privateKey.export({type:'pkcs8',format:'der'}).toString('base64'),'Protect'),{flag:'wx'});
  fs.writeFileSync(pin,JSON.stringify(pair.publicKey.export({type:'spki',format:'pem'}))+'\n',{flag:'wx'});
} else {
  const dir=path.resolve(__dirname,'../dist_electron');
  const yml=path.join(dir,'latest.yml');
  const yaml=require('js-yaml');
  const info=yaml.load(fs.readFileSync(yml,'utf8'));
  const data=payload(info);
  if(info.version!==require('../package.json').version) throw Error('Stale version');
  const installer=path.join(dir,info.path);
  if(!fs.statSync(installer+'.blockmap').size || fs.statSync(installer).size!==info.files[0].size) throw Error('Missing or incomplete artifacts');
  const hash=crypto.createHash('sha512');
  const input=fs.createReadStream(installer);
  input.on('data',c=>hash.update(c));
  input.on('end',()=>{
    if(hash.digest('base64')!==info.sha512) throw Error('Bad checksum');
    info.novaSignature=sign(data);
    if(!trusted(info,require(pin))) throw Error('Signing key mismatch');
    fs.writeFileSync(yml,yaml.dump(info,{lineWidth:-1}));
    console.log('Verified and signed',info.path);
  });
}
