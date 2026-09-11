const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

const asar = require(path.resolve(__dirname, '../frontend/node_modules/@electron/asar'));

const installedAsarPath = 'C:/Users/gaura/AppData/Local/Programs/frontend/resources/app.asar';
const backupAsarPath = 'C:/Users/gaura/AppData/Local/Programs/frontend/resources/app.asar.bak_vfx';
const stagingDir = path.resolve(__dirname, 'asar_staging');
const newAsarPath = path.resolve(__dirname, 'new_app.asar');

const frontendDist = path.resolve(__dirname, '../frontend/dist');
const frontendDesktop = path.resolve(__dirname, '../frontend/desktop');
const frontendPublic = path.resolve(__dirname, '../frontend/public');
const novaPolicyPath = path.resolve(__dirname, '../config/novaVoicePolicy.json');

console.log('=== STARTING DESKTOP ASAR UPDATE ===\n');

// 1. Ensure fresh build in frontend
console.log('1. Building fresh frontend/dist...');
execSync('cmd /c npm run build', { cwd: path.resolve(__dirname, '../frontend'), stdio: 'inherit' });

// 2. Backup existing app.asar if not already backed up
console.log('2. Creating backup of installed app.asar...');
if (!fs.existsSync(backupAsarPath)) {
  fs.copyFileSync(installedAsarPath, backupAsarPath);
  console.log('Backup created at:', backupAsarPath);
} else {
  console.log('Backup already exists.');
}

// 3. Extract app.asar to staging
console.log('3. Extracting installed app.asar to staging directory...');
if (fs.existsSync(stagingDir)) {
  fs.rmSync(stagingDir, { recursive: true, force: true });
}
fs.mkdirSync(stagingDir, { recursive: true });

asar.extractAll(installedAsarPath, stagingDir);
console.log('Extracted app.asar to:', stagingDir);

// 4. Helper to copy recursive
function copyDirRecursive(src, dest) {
  if (!fs.existsSync(dest)) fs.mkdirSync(dest, { recursive: true });
  const entries = fs.readdirSync(src, { withFileTypes: true });
  for (const entry of entries) {
    const srcPath = path.join(src, entry.name);
    const destPath = path.join(dest, entry.name);
    if (entry.isDirectory()) {
      copyDirRecursive(srcPath, destPath);
    } else {
      fs.copyFileSync(srcPath, destPath);
    }
  }
}

// Helper to remove files matching pattern
function removeFilesMatching(dir, regex) {
  if (!fs.existsSync(dir)) return;
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const entry of entries) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      removeFilesMatching(fullPath, regex);
    } else if (regex.test(entry.name)) {
      console.log('Removing old file:', fullPath);
      fs.unlinkSync(fullPath);
    }
  }
}

// 5. Update dist in staging (and in .tmp_asar if present)
console.log('4. Updating dist in staging with latest 3D WebGL VFX build...');
const stagingDist = path.join(stagingDir, 'dist');
if (fs.existsSync(stagingDist)) fs.rmSync(stagingDist, { recursive: true, force: true });
copyDirRecursive(frontendDist, stagingDist);

// Also update .tmp_asar/dist if it exists inside staging
const tmpAsarDist = path.join(stagingDir, '.tmp_asar', 'dist');
if (fs.existsSync(tmpAsarDist)) {
  fs.rmSync(tmpAsarDist, { recursive: true, force: true });
  copyDirRecursive(frontendDist, tmpAsarDist);
}

// 6. Update desktop services/controllers in staging
console.log('5. Updating desktop directory in staging...');
const stagingDesktop = path.join(stagingDir, 'desktop');
copyDirRecursive(frontendDesktop, stagingDesktop);

const tmpAsarDesktop = path.join(stagingDir, '.tmp_asar', 'desktop');
if (fs.existsSync(tmpAsarDesktop)) {
  copyDirRecursive(frontendDesktop, tmpAsarDesktop);
}

// 7. Update public in staging
console.log('6. Updating public directory in staging...');
const stagingPublic = path.join(stagingDir, 'public');
copyDirRecursive(frontendPublic, stagingPublic);

const tmpAsarPublic = path.join(stagingDir, '.tmp_asar', 'public');
if (fs.existsSync(tmpAsarPublic)) {
  copyDirRecursive(frontendPublic, tmpAsarPublic);
}

// 8. Copy voice policy config
console.log('7. Copying novaVoicePolicy.json into staging...');
const stagingConfig = path.join(stagingDir, 'config');
fs.mkdirSync(stagingConfig, { recursive: true });
fs.copyFileSync(novaPolicyPath, path.join(stagingConfig, 'novaVoicePolicy.json'));

const tmpAsarConfig = path.join(stagingDir, '.tmp_asar', 'config');
fs.mkdirSync(tmpAsarConfig, { recursive: true });
fs.copyFileSync(novaPolicyPath, path.join(tmpAsarConfig, 'novaVoicePolicy.json'));

// 9. Remove any old standby/processing/speaking jpg files
console.log('8. Purging any old static JPG files from staging...');
removeFilesMatching(stagingDir, /(standby|processing|speaking).*\.(jpg|png|webp)/i);

// 10. Repack app.asar
console.log('9. Repacking new app.asar...');
if (fs.existsSync(newAsarPath)) fs.unlinkSync(newAsarPath);

// Pack staging into newAsarPath
asar.createPackage(stagingDir, newAsarPath).then(() => {
  console.log('10. New app.asar created successfully!');
  const newSize = fs.statSync(newAsarPath).size;
  console.log(`New app.asar size: ${(newSize / (1024 * 1024)).toFixed(2)} MB`);

  // 11. Overwrite installed app.asar
  console.log('11. Overwriting installed app.asar at:', installedAsarPath);
  fs.copyFileSync(newAsarPath, installedAsarPath);
  console.log('OVERWRITE COMPLETE ✅');

  // Copy policy to resources as well
  fs.copyFileSync(novaPolicyPath, 'C:/Users/gaura/AppData/Local/Programs/frontend/resources/novaVoicePolicy.json');

  console.log('\n=== DESKTOP APP UPDATED SUCCESSFULLY WITH 3D WEBGL VFX! ===');
}).catch(err => {
  console.error('Error during asar pack:', err);
  process.exit(1);
});
