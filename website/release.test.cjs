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
