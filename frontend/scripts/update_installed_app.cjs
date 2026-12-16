/**
 * update_installed_app.cjs
 * Safely updates the installed Nova desktop app with the new live speech transcript files,
 * updates app.asar and resources/public, and restarts Nova and its Python backend.
 */

const fs = require('fs');
const path = require('path');
const { execSync, spawn } = require('child_process');
const asar = require('@electron/asar');

const workspaceRoot = path.resolve(__dirname, '..', '..');
const frontendRoot = path.resolve(__dirname, '..');
const os = require('os');
const installedAppDir = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'Programs', 'Nova');
const installedResourcesDir = path.join(installedAppDir, 'resources');
const installedAsarPath = path.join(installedResourcesDir, 'app.asar');
const installedExePath = path.join(installedAppDir, 'Nova.exe');

async function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function runCmd(cmd) {
  try {
    return execSync(cmd, { stdio: 'pipe' }).toString();
  } catch (err) {
    return err.stdout ? err.stdout.toString() : err.message;
  }
}

async function stopRunningNovaAndPython() {
  console.log('[1/6] Gracefully stopping running Nova instances...');
  try {
    execSync(`"${installedExePath}" --close`, { stdio: 'ignore' });
  } catch (_) {}

  await sleep(1500);

  // Force-kill any lingering Nova.exe or python main.py
  console.log('[1/6] Ensuring all Nova.exe processes are terminated...');
  runCmd('taskkill /F /IM Nova.exe');

  console.log('[1/6] Ensuring previous Python backend instances are terminated...');
  // Find python processes running main.py
  try {
    const psOut = execSync('powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like \'*python*\' -and $_.CommandLine -like \'*main.py*\' } | Select-Object -ExpandProperty ProcessId"', { stdio: 'pipe' }).toString().trim();
    if (psOut) {
      const pids = psOut.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
      for (const pid of pids) {
        console.log(`Terminating python PID ${pid}...`);
        runCmd(`taskkill /F /PID ${pid}`);
      }
    }
  } catch (e) {
    console.warn('Process check warning:', e.message);
  }

  await sleep(1000);
}

function copyFileSafe(src, dst) {
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  fs.copyFileSync(src, dst);
  console.log(`Copied ${path.relative(workspaceRoot, src)} -> ${dst}`);
}

function copyDirRecursive(srcDir, dstDir) {
  if (!fs.existsSync(srcDir)) return;
  fs.mkdirSync(dstDir, { recursive: true });
  for (const file of fs.readdirSync(srcDir)) {
    const srcPath = path.join(srcDir, file);
    const dstPath = path.join(dstDir, file);
    if (fs.statSync(srcPath).isDirectory()) {
      copyDirRecursive(srcPath, dstPath);
    } else {
      fs.copyFileSync(srcPath, dstPath);
    }
  }
}

async function main() {
  console.log('========================================================');
  console.log('  NOVA PERSONAL AGENT: UPDATING INSTALLED APPLICATION');
  console.log('========================================================');

  // 1. Verify paths
  if (!fs.existsSync(installedResourcesDir)) {
    throw new Error(`Installed resources dir not found at: ${installedResourcesDir}`);
  }
  if (!fs.existsSync(installedAsarPath)) {
    throw new Error(`Installed app.asar not found at: ${installedAsarPath}`);
  }

  // 2. Stop running processes first to release file locks
  await stopRunningNovaAndPython();

  // 3. Update loose resources/public files
  console.log('\n[2/6] Updating resources/public loose overlay & background HTML...');
  const publicDir = path.join(installedResourcesDir, 'public');
  copyFileSafe(path.join(frontendRoot, 'public', 'wake_overlay.html'), path.join(publicDir, 'wake_overlay.html'));
  copyFileSafe(path.join(frontendRoot, 'public', 'wake_background.html'), path.join(publicDir, 'wake_background.html'));

  // 4. Extract app.asar, update with new files, repack
  console.log('\n[3/6] Extracting app.asar for patching...');
  const tempExtractDir = path.join(frontendRoot, '.asar_extract_staging');
  if (fs.existsSync(tempExtractDir)) {
    fs.rmSync(tempExtractDir, { recursive: true, force: true });
  }

  asar.extractAll(installedAsarPath, tempExtractDir);

  console.log('[3/6] Updating files in staging directory...');
  // Files to update in staging root
  const updates = [
    { src: path.join(frontendRoot, 'public', 'wake_overlay.html'), rel: 'public/wake_overlay.html' },
    { src: path.join(frontendRoot, 'public', 'wake_background.html'), rel: 'public/wake_background.html' },
    { src: path.join(frontendRoot, 'dist', 'wake_overlay.html'), rel: 'dist/wake_overlay.html' },
    { src: path.join(frontendRoot, 'dist', 'wake_background.html'), rel: 'dist/wake_background.html' },
    { src: path.join(frontendRoot, 'dist', 'index.html'), rel: 'dist/index.html' },
    { src: path.join(frontendRoot, 'src', 'components', 'WakeOverlay.jsx'), rel: 'src/components/WakeOverlay.jsx' }
  ];

  for (const item of updates) {
    if (fs.existsSync(item.src)) {
      copyFileSafe(item.src, path.join(tempExtractDir, item.rel));
      // Also update in .tmp_asar if present
      const tmpAsarPath = path.join(tempExtractDir, '.tmp_asar', item.rel);
      if (fs.existsSync(path.dirname(tmpAsarPath))) {
        fs.copyFileSync(item.src, tmpAsarPath);
      }
    }
  }

  // Copy dist/assets
  const srcAssets = path.join(frontendRoot, 'dist', 'assets');
  const dstAssets = path.join(tempExtractDir, 'dist', 'assets');
  copyDirRecursive(srcAssets, dstAssets);
  const tmpDstAssets = path.join(tempExtractDir, '.tmp_asar', 'dist', 'assets');
  if (fs.existsSync(path.dirname(tmpDstAssets))) {
    copyDirRecursive(srcAssets, tmpDstAssets);
  }

  // 5. Repack asar
  console.log('\n[4/6] Repacking app.asar...');
  const newAsarPath = path.join(frontendRoot, '.new_app.asar');
  if (fs.existsSync(newAsarPath)) {
    fs.unlinkSync(newAsarPath);
  }

  await asar.createPackageWithOptions(tempExtractDir, newAsarPath, {});
  console.log(`Repacked new app.asar successfully (${(fs.statSync(newAsarPath).size / 1024 / 1024).toFixed(2)} MB).`);

  // Clean staging
  fs.rmSync(tempExtractDir, { recursive: true, force: true });

  // 6. Backup original app.asar and swap in the new one
  console.log('\n[5/6] Replacing installed app.asar...');
  const backupAsarPath = path.join(installedResourcesDir, 'app.asar.bak_live_transcript');
  if (!fs.existsSync(backupAsarPath)) {
    fs.copyFileSync(installedAsarPath, backupAsarPath);
    console.log(`Created backup at: ${backupAsarPath}`);
  }

  fs.copyFileSync(newAsarPath, installedAsarPath);
  fs.unlinkSync(newAsarPath);
  console.log('Installed app.asar has been successfully updated!');

  // 7. Relaunch Nova
  console.log('\n[6/6] Relaunching Nova Personal Agent...');
  const child = spawn(installedExePath, [], {
    detached: true,
    stdio: 'ignore'
  });
  child.unref();

  console.log('Nova launched successfully. Waiting for process and backend stabilization...');
  await sleep(4000);

  // Check running status
  const runningNova = runCmd('powershell -NoProfile -Command "Get-Process -Name Nova -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id"').trim();
  const runningPy = runCmd('powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like \'*python*\' -and $_.CommandLine -like \'*main.py*\' } | Select-Object -ExpandProperty ProcessId"').trim();

  console.log('Running Nova PIDs:', runningNova.split(/\r?\n/).filter(Boolean).join(', ') || 'NONE');
  console.log('Running Python PID:', runningPy.split(/\r?\n/).filter(Boolean).join(', ') || 'NONE');

  console.log('\n========================================================');
  console.log('  UPDATE COMPLETE: Nova is now running with Live Speech Transcript!');
  console.log('========================================================');
}

main().catch((err) => {
  console.error('FAILED TO UPDATE INSTALLED APP:', err);
  process.exit(1);
});
