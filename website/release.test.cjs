// Run with node --test release.test.cjs inside website/. Verifies offline vs online installer asset matching.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');

const releaseTsPath = path.resolve(__dirname, 'src/lib/release.ts');
const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname, 'src/data/release-manifest.json'), 'utf8'));
const formatSrc = fs.readFileSync(path.resolve(__dirname, 'src/lib/format.ts'), 'utf8');
const formatMod = {};
new Function('exports', 'require', ts.transpileModule(formatSrc, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText)(formatMod, require);

const releaseSrc = fs.readFileSync(releaseTsPath, 'utf8');
const releaseMod = {};
const customRequire = (spec) => {
  if (spec === '@/data/release-manifest.json') return { __esModule: true, default: manifest };
  if (spec === '@/lib/format') return formatMod;
  return require(spec);
};
new Function('exports', 'require', ts.transpileModule(releaseSrc, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText)(releaseMod, customRequire);

test('buildFromGitHubRelease keeps offline Nova-Setup strictly separate when Nova-Online sorts first', () => {
  const payload = releaseMod.buildFromGitHubRelease(
    {
      tag_name: 'v1.0.6',
      published_at: '2026-12-16T10:00:00Z',
      html_url: 'https://github.com/gauravmatariya/nova-releases/releases/tag/v1.0.6',
      body: 'SHA256: ' + 'f'.repeat(64),
      assets: [
        // Alphabetically Nova-Online sorts BEFORE Nova-Setup on GitHub Releases!
        {
          name: 'Nova-Online-1.0.6.exe',
          size: 220111,
          digest: 'sha256:' + 'a'.repeat(64),
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Online-1.0.6.exe',
        },
        {
          name: 'Nova-Online-1.0.6.json',
          size: 512,
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Online-1.0.6.json',
        },
        {
          name: 'Nova-Setup-1.0.6.exe',
          size: 792000123,
          digest: 'sha256:' + 'b'.repeat(64),
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Setup-1.0.6.exe',
        },
        {
          name: 'Nova-Setup-1.0.6.exe.blockmap',
          size: 820000,
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Setup-1.0.6.exe.blockmap',
        },
      ],
    },
    'gauravmatariya/nova-releases',
    'https://github.com/gauravmatariya/nova-releases/releases',
    'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Setup-1.0.6.exe',
    '2026-12-16T10:00:00.000Z'
  );

  assert.equal(payload.version, '1.0.6');
  assert.equal(payload.installerFilename, 'Nova-Setup-1.0.6.exe');
  assert.equal(payload.installerSizeBytes, 792000123);
  assert.equal(payload.sha256, 'B'.repeat(64));
  assert.equal(payload.downloadUrl, 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Setup-1.0.6.exe');
  assert.equal(payload.assetAvailable, true);

  assert.equal(payload.onlineInstaller.available, true);
  assert.equal(payload.onlineInstaller.filename, 'Nova-Online-1.0.6.exe');
  assert.equal(payload.onlineInstaller.sizeBytes, 220111);
  assert.equal(payload.onlineInstaller.sha256, 'A'.repeat(64));
  assert.equal(payload.onlineInstaller.downloadUrl, 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Online-1.0.6.exe');
  assert.equal(payload.onlineInstaller.manifestUrl, 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.6/Nova-Online-1.0.6.json');
});

test('offline-only 1.0.5 release keeps onlineInstaller unavailable without breaking offline asset', () => {
  const payload = releaseMod.buildFromGitHubRelease(
    {
      tag_name: 'v1.0.5',
      published_at: '2026-12-15T01:00:00Z',
      html_url: 'https://github.com/gauravmatariya/nova-releases/releases/tag/v1.0.5',
      assets: [
        {
          name: 'Nova-Setup-1.0.5.exe',
          size: 792689878,
          digest: 'sha256:2EE688A518492F3B1847C4631B96A8AF9C6613930803DDD377662C195CAB3879',
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.5/Nova-Setup-1.0.5.exe',
        },
        {
          name: 'Nova-Setup-1.0.5.exe.blockmap',
          size: 826000,
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.5/Nova-Setup-1.0.5.exe.blockmap',
        },
      ],
    },
    'gauravmatariya/nova-releases',
    'https://github.com/gauravmatariya/nova-releases/releases',
    'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.5/Nova-Setup-1.0.5.exe',
    '2026-12-15T02:00:00.000Z'
  );

  assert.equal(payload.installerFilename, 'Nova-Setup-1.0.5.exe');
  assert.equal(payload.assetAvailable, true);
  assert.equal(payload.onlineInstaller.available, false);
  assert.equal(payload.onlineInstaller.downloadUrl, null);
});

test('never recommend an incomplete, mixed-version, oversized or redirected setup', () => {
  const repo = 'gauravmatariya/nova-releases'
  const base = 'https://github.com/' + repo + '/releases/download/v1.0.6/'
  const asset = name => ({name, size: 1234, digest:'sha256:'+'b'.repeat(64), browser_download_url:base+name})
  const full = asset('Nova-Setup-1.0.6.exe')
  const small = asset('Nova-Online-1.0.6.exe')
  const manifest = asset('Nova-Online-1.0.6.json')
  const resolve = (assets, draft=false) => releaseMod.buildFromGitHubRelease(
    {assets, draft, tag_name:'v1.0.6', body:'SHA256: '+'a'.repeat(64)}, repo,'','','')
  for (const bad of [asset('Nova-Setup-1.0.5.exe'), asset('unrelated.exe'),
    {...full, size:0}, {...full, digest:''}, {...full,browser_download_url:'https://example.com/test.exe'}]) {
    const r = resolve([bad,small,manifest])
    assert.equal(r.downloadUrl, null)
    assert.equal(r.sha256, '')
    assert.equal(r.onlineInstaller.available,false)
  }
  for (const extra of [[small],[small,manifest,small],[{...small,size:100000000},manifest],
      [{...small,digest:''},manifest],[small,{...manifest,browser_download_url:base+'wrong.json'}]]) {
    const r = resolve([full,...extra])
    assert.equal(r.assetAvailable,true)
    assert.equal(r.onlineInstaller.downloadUrl,null)
  }
  assert.equal(resolve([full,small,manifest],true).assetAvailable,false)
})

test('v1.0.7 manifest defaults and GitHub Release asset pairing match verified offline and online installers', () => {
  assert.equal(manifest.version, '1.0.7');
  assert.equal(manifest.tag, 'v1.0.7');
  assert.equal(manifest.releaseDate, '2026-12-16');
  assert.equal(manifest.installerFilename, 'Nova-Setup-1.0.7.exe');
  assert.equal(manifest.installerSizeBytes, 743419548);
  assert.equal(formatMod.formatBytes(manifest.installerSizeBytes), '708.98 MiB');
  assert.equal(manifest.sha256, 'FE1453F218AA84E6C453C45F8E34CDE5EE30A913C91EBC490362C7582062D259');

  const payload = releaseMod.buildFromGitHubRelease(
    {
      tag_name: 'v1.0.7',
      published_at: '2026-12-16T07:30:00Z',
      html_url: 'https://github.com/gauravmatariya/nova-releases/releases/tag/v1.0.7',
      assets: [
        {
          name: 'Nova-Online-1.0.7.exe',
          size: 196486,
          digest: 'sha256:d32322505f1fef081deed9607935e337625d47d5cd06328b10b51c98b764b743',
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.7/Nova-Online-1.0.7.exe',
        },
        {
          name: 'Nova-Online-1.0.7.json',
          size: 512,
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.7/Nova-Online-1.0.7.json',
        },
        {
          name: 'Nova-Setup-1.0.7.exe',
          size: 743419548,
          digest: 'sha256:fe1453f218aa84e6c453c45f8e34cde5ee30a913c91ebc490362c7582062d259',
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.7/Nova-Setup-1.0.7.exe',
        },
        {
          name: 'Nova-Setup-1.0.7.exe.blockmap',
          size: 775999,
          browser_download_url: 'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.7/Nova-Setup-1.0.7.exe.blockmap',
        },
      ],
    },
    'gauravmatariya/nova-releases',
    'https://github.com/gauravmatariya/nova-releases/releases',
    'https://github.com/gauravmatariya/nova-releases/releases/download/v1.0.7/Nova-Setup-1.0.7.exe',
    '2026-12-16T07:46:00.000Z'
  );

  assert.equal(payload.version, '1.0.7');
  assert.equal(payload.tag, 'v1.0.7');
  assert.equal(payload.installerFilename, 'Nova-Setup-1.0.7.exe');
  assert.equal(payload.installerSizeBytes, 743419548);
  assert.equal(payload.sha256, 'FE1453F218AA84E6C453C45F8E34CDE5EE30A913C91EBC490362C7582062D259');
  assert.equal(payload.assetAvailable, true);
  assert.equal(payload.onlineInstaller.available, true);
  assert.equal(payload.onlineInstaller.filename, 'Nova-Online-1.0.7.exe');
  assert.equal(payload.onlineInstaller.sizeBytes, 196486);
  assert.equal(formatMod.formatBytes(payload.onlineInstaller.sizeBytes), '191.88 KiB');
  assert.equal(payload.onlineInstaller.sha256, 'D32322505F1FEF081DEED9607935E337625D47D5CD06328B10B51C98B764B743');
  assert.deepEqual(payload.releaseNotes, manifest.releaseNotes);
});
