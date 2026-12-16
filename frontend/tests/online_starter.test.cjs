const {test} = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const {Readable} = require('node:stream');
const online = require('../scripts/online-starter.cjs');
const signature = require('../desktop/services/release_signature.cjs');
const pair = crypto.generateKeyPairSync('ed25519');

function fixture(t) {
  const pkg = require('../package.json');
  const {version} = pkg;
  const name = 'Nova-Setup-' + version + '.exe';
  const bytes = Buffer.from('test installer contents');
  const file = {url:name,size:bytes.length,sha512:crypto.createHash('sha512').update(bytes).digest('base64')};
  const info = {version,files:[file],path:name,sha512:file.sha512};
  info.novaSignature = crypto.sign(null, signature.payload(info), pair.privateKey).toString('base64');
  const data = {offline:bytes, online:Buffer.from('starter')};
  const content = file => path.basename(file) === name ? data.offline : data.online;
  t.mock.method(fs,'lstatSync',file=>({isFile:()=>true, size:content(file).length}));
  t.mock.method(fs,'createReadStream',file=>Readable.from([content(file)]));
  return {data, info, config:()=>online.parameters(pkg,info,pair.publicKey,'.')};
}

test('verify offline metadata and actual bytes before packaging',async t=>{
  const {data,info,config} = fixture(t);
  const expected = await config();
  assert.equal(expected.url,'https://github.com/gauravmatariya/nova-releases/releases/download/v'+info.version+'/'+info.path);
  data.offline[1] ^= 1;
  await assert.rejects(config(), /does not match/);
  info.files[0].size++;
  await assert.rejects(config(), /Invalid Nova installer signature/);
});

test('starter signature binds the small binary and full offline payload',async t=>{
  const {data,config} = fixture(t);
  const options = await config();
  const record = await online.manifest(options,'.');
  record.novaSignature = crypto.sign(null, online.payload(record), pair.privateKey).toString('base64');
  t.mock.method(fs,'readFileSync',()=>JSON.stringify(record));
  await online.verify(options,'.',pair.publicKey);
  assert.equal(signature.trusted(record,pair.publicKey),false);
  data.online[0] ^= 1;
  await assert.rejects(online.verify(options,'.',pair.publicKey),/verification failed/);
  data.online[0] ^= 1;
  record.installer.size++;
  await assert.rejects(online.verify(options,'.',pair.publicKey),/verification failed/);
  data.online = {length:100_000_000};
  await assert.rejects(online.manifest(options,'.'),/Invalid file or size/);
});

test('NSIS preprocessing binds version, URL, byte count and SHA-512 before a single launch',
    {skip:process.platform !== 'win32'},async()=>{
  const config = {
    name:'Nova-Online-9.9.9',version:'9.9.9',url:'https://example.invalid/installer.exe',
    installer:{path:'Nova-Setup-9.9.9.exe',size:123456,sha512:Buffer.alloc(64,0xac).toString('base64')},
  };
  const output = path.join(require('node:os').tmpdir(),crypto.randomUUID());
  const script = await online.compile(config,output,true);
  assert.equal(fs.existsSync(output),false);
  assert.ok(script.includes(config.url));
  assert.match(script,/StrCmp \$2 "123456" 0 unlockRejected/);
  assert.ok(script.includes('StrCmp $4 "'+'AC'.repeat(64)+'" verified'));
  assert.equal(script.match(/ExecWait/g).length,1);
  assert.equal(script.match(/INetC::get/g).length,1);
  assert.match(script,/\/CONNECTTIMEOUT 30 \/RECEIVETIMEOUT 60[^]+\/POPUP[^]+\/RESUME[^]+\/END/);
  assert.match(script,/StrCmp \$0 "Cancelled" cancelled[^]+cancelled:[^]+Delete "\$5"[^]+SetErrorLevel 1/);
  assert.match(script,/ExecWait[^]+IfErrors launchFailed[^]+CloseHandle[^]+Delete "\$5"[^]+SetErrorLevel \$6/);
  assert.match(script,/launchFailed:[^]+CloseHandle[^]+IDRETRY verify/);
  assert.doesNotMatch(script,/\/TIMEOUT=|\/WEAKSECURITY|\/NOCANCEL|\/SILENT/);
  assert.match(script,/INetC::get[^]+Goto cancelled[^]+StdUtils::HashFile[^]+rejected:[^]+Goto cancelled[^]+verified:[^]+ExecWait/);
  assert.doesNotMatch(script,/WriteReg|CreateShortCut|--package-file|RequestExecutionLevel admin/);
});

test('starter rejects other hosts, version mismatches and noncanonical output paths before preprocessing',
    {skip:process.platform !== 'win32'},async t=>{
  const {config}=fixture(t);
  const options=await config();
  for (const change of [
    {name:'../another'}, {url:'https://example.net/Nova.exe'},
    {url:options.url.replace('/v'+options.version+'/', '/v999.9.9/')},
    {installer:{...options.installer,path:'../another.exe'}},
  ]) {
    await assert.rejects(online.compile({...options,...change},'.',true),/Invalid starter|Untrusted online/);
  }
});
