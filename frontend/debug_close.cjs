const { spawn, execSync } = require('child_process');
const path = require('path');

const novaExe = path.join(__dirname, 'dist_electron', 'win-unpacked', 'Nova.exe');

console.log('Launching:', novaExe);
const proc = spawn(novaExe, [], { stdio: ['ignore', 'pipe', 'pipe'] });

proc.stdout.on('data', (d) => console.log('[STDOUT]', d.toString().trim()));
proc.stderr.on('data', (d) => console.log('[STDERR]', d.toString().trim()));

setTimeout(() => {
  console.log('\n--- Sending Close via PowerShell CloseMainWindow on all Nova PIDs ---');
  try {
    const out = execSync(`powershell -Command "Get-Process -Name 'Nova' | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { Write-Host 'PID:' $_.Id; $_.CloseMainWindow() }"`, { encoding: 'utf8' });
    console.log(out);
  } catch (e) {
    console.log('Error:', e.message);
  }
}, 5000);

setTimeout(() => {
  console.log('\n--- Checking processes after 10s ---');
  try {
    const procs = execSync(`powershell -Command "Get-Process -Name 'Nova', 'nova_core' -ErrorAction SilentlyContinue | Select-Object Id, ProcessName"`, { encoding: 'utf8' });
    console.log(procs || 'NONE (All stopped cleanly!)');
  } catch (e) {}
  process.exit(0);
}, 10000);
