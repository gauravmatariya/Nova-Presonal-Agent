'use strict';

// Optional small first download. The existing signed offline installer stays
// authoritative for install, upgrade, uninstallation and electron-updater.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {execFileSync} = require('node:child_process');
const {trusted} = require('../desktop/services/release_signature.cjs');
const MAX_STARTER_BYTES = 10_000_000;

async function checksum(file, limit = 0x7fffffff) {
  const stats = fs.lstatSync(file);
  if (!stats.isFile() || !stats.size || stats.size > limit) throw Error('Invalid file or size: ' + path.basename(file));
  const digest = crypto.createHash('sha512');
  for await (const chunk of fs.createReadStream(file)) digest.update(chunk);
  return {path:path.basename(file), size:stats.size, sha512:digest.digest('base64')};
}

async function parameters(pkg, info, key, dir) {
  const {version, build} = pkg;
  const feed = build.publish[0];
  if (!trusted(info, key) || info.version !== version || build.appId !== 'com.nova.ai' ||
      build.productName !== 'Nova' || build.win?.executableName !== 'Nova' ||
      build.nsis?.guid !== 'ca1ea168-9c17-5580-83ae-7894e1be3fd5' ||
      build.nsis?.shortcutName !== 'Nova' || build.nsis?.perMachine !== false ||
      build.nsis?.allowElevation !== false || feed.provider !== 'github' ||
      feed.owner !== 'gauravmatariya' || feed.repo !== 'nova-releases') {
    throw Error('Invalid Nova installer signature, version or feed');
  }
  const installer = await checksum(path.join(dir,info.path));
  if (installer.size !== info.files[0].size || installer.sha512 !== info.sha512) {
    throw Error('Offline installer does not match signed metadata');
  }
  return {
    version, installer, name:'Nova-Online-' + version,
    url:'https://github.com/' + feed.owner + '/' + feed.repo + '/releases/download/v' + version + '/' + info.path,
  };
}

// Domain separation prevents an online starter signature being used as an
// update signature. The starter is never a replacement for the full installer.
function payload(record) {
  const {version, path, size, sha512, installer} = record;
  return Buffer.from(JSON.stringify(['com.nova.ai','online-win-x64-v1',version,path,size,sha512,
    installer.path,installer.size,installer.sha512]));
}

async function manifest(config, dir) {
  const {version, name, installer} = config;
  const binary = await checksum(path.join(dir, name + '.exe'), MAX_STARTER_BYTES - 1);
  return {version, ...binary, installer};
}

async function verify(config, dir, key) {
  const expected = await manifest(config, dir);
  const record = JSON.parse(fs.readFileSync(path.join(dir, config.name + '.json'),'utf8'));
  const signature = Buffer.from(record.novaSignature, 'base64');
  if (!crypto.verify(null, payload(record), key, signature) ||
      !payload(expected).equals(payload(record))) {
    throw Error('Online installer verification failed');
  }
}

async function compile(config, dir, preprocessOnly) {
  if (process.platform !== 'win32') throw Error('Run on Windows with the Electron build toolchain');
  const {installer,version,name,url} = config;
  if (!/^\d+\.\d+\.\d+$/.test(version) || name !== 'Nova-Online-'+version ||
      installer?.path !== 'Nova-Setup-'+version+'.exe' || !Number.isSafeInteger(installer?.size) ||
      installer.size <= 0 || installer.size > 0x7fffffff) {
    throw Error('Invalid starter installer metadata');
  }
  const shaHex = Buffer.from(String(installer.sha512 || ''), 'base64').toString('hex').toUpperCase();
  if (shaHex.length !== 128) throw Error('Invalid SHA-512 checksum for starter');
  const publicUrl = 'https://github.com/gauravmatariya/nova-releases/releases/download/v'+version+'/'+installer.path;
  if (url !== publicUrl && !(preprocessOnly && url === 'https://example.invalid/installer.exe')) {
    throw Error('Untrusted online installer download URL');
  }
  const {getMakeNsisPath,getNsisPluginsPath} = require('app-builder-lib/out/toolsets/windows');
  const {nsisTemplatesDir} = require('app-builder-lib/out/targets/nsis/nsisUtil');
  const nsis = await getMakeNsisPath();
  const plugins = await getNsisPluginsPath();
  const options = {
    PLUGINS:path.join(plugins,'x86-unicode'),
    STDUTILS:path.join(nsisTemplatesDir,'include','StdUtils.nsh'),
    OUTPUT:path.join(dir,name+'.exe'), VERSION:version, URL:url, INSTALLER:installer.path,
    SIZE:installer.size, DOWNLOAD_MB:Math.ceil(installer.size / 1e6),
    SHA512:shaHex,
  };
  const args = Object.entries(options).map(([k,v]) => '/D'+k+'='+v);
  const env = {...process.env,...nsis.env};
  let temporary;
  try {
    if (preprocessOnly) {
      // NSIS 3.0 /PPO skips Unicode and !addplugindir instructions, resolving
      // plugin names only against the default ANSI path. Stage the plugin DLLs
      // in a disposable tool directory for preprocessing; never alter the cache.
      args.push('/SAFEPPO','/OUTPUTCHARSET','UTF8');
      temporary = fs.mkdtempSync(path.join(require('node:os').tmpdir(),'nova-nsis-check-'));
      fs.cpSync(path.join(env.NSISDIR,'Stubs'),path.join(temporary,'Stubs'),{recursive:true});
      const pluginDir = path.join(temporary,'Plugins','x86-ansi');
      fs.mkdirSync(pluginDir,{recursive:true});
      for (const module of ['INetC.dll','StdUtils.dll','System.dll']) {
        const base = module === 'System.dll' ? path.join(env.NSISDIR,'Plugins') : plugins;
        fs.copyFileSync(path.join(base,'x86-unicode',module),path.join(pluginDir,module));
      }
      env.NSISDIR = temporary;
    }
    return execFileSync(nsis.path, [...args,path.join(__dirname,'online-starter.nsi')], {
      windowsHide:true, encoding:'utf8', env,
    });
  } finally {
    if (temporary) {
      const actual=fs.realpathSync(temporary);
      if (path.dirname(actual) !== fs.realpathSync(require('node:os').tmpdir()) ||
          !path.basename(actual).startsWith('nova-nsis-check-')) throw Error('Unrecognized temporary directory');
      fs.rmSync(actual,{recursive:true,force:true});
    }
  }
}

async function main() {
  const pkg = require('../package.json');
  const key = require('../desktop/services/release_key.json');
  const base = path.resolve(__dirname,'../dist_electron');
  const info = require('js-yaml').load(fs.readFileSync(path.join(base,'latest.yml'),'utf8'));
  const config = await parameters(pkg,info,key,base);
  const dir = path.resolve(__dirname,'../../scratch/ship/online/v'+config.version);
  if (process.argv.includes('--preprocess')) {
    await compile(config,dir,true);
    console.log('Verified signed offline installer and preprocessed NSIS source only.');
    return;
  }
  if (!process.argv.includes('--verify')) {
    fs.mkdirSync(dir,{recursive:true});
    await compile(config,dir,false);
    const record = await manifest(config,dir);
    record.novaSignature = require('./sign-release.cjs').sign(payload(record));
    fs.writeFileSync(path.join(dir,config.name+'.json'),JSON.stringify(record,null,2)+'\n');
  }
  await verify(config,dir,key);
  console.log('Verified online starter:',config.name,'in',dir);
  console.log('Additional download during setup:',config.installer.size,'bytes.');
}

module.exports = {parameters, payload, manifest, verify, compile};
if (require.main === module) main().catch(error => {
  console.error(error.message);
  process.exitCode=1;
});
