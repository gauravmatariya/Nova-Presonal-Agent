import puppeteer from 'puppeteer';
import { spawn, execSync } from 'child_process';
import http from 'http';

const novaExe = 'C:\\Users\\gaura\\AppData\\Local\\Programs\\frontend\\Nova.exe';

function getNovaProcesses() {
  try {
    const raw = execSync(`powershell -Command "Get-Process -Name 'Nova', 'nova_core' -ErrorAction SilentlyContinue | Select-Object Id, ProcessName | ConvertTo-Json"`, { encoding: 'utf8' }).trim();
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [parsed];
  } catch {
    return [];
  }
}

function checkBackendHealth(retries = 35, delay = 600) {
  return new Promise(async (resolve) => {
    for (let i = 0; i < retries; i++) {
      const ok = await new Promise((res) => {
        const req = http.get('http://127.0.0.1:8000/api/nova/health', (r) => {
          res(r.statusCode === 200);
        });
        req.on('error', () => res(false));
        req.end();
      });
      if (ok) return resolve(true);
      await new Promise(r => setTimeout(r, delay));
    }
    resolve(false);
  });
}

function killLingering() {
  try {
    execSync(`powershell -Command "Stop-Process -Name 'Nova', 'nova_core' -Force -ErrorAction SilentlyContinue"`);
  } catch (_) {}
}

async function runTest() {
  console.log('=================================================================');
  console.log('  PHASE 2 — STEP 0.1: REAL CLOSE BUTTON [X] VERIFICATION TEST');
  console.log('=================================================================\n');

  // Baseline
  console.log('[Phase A] Checking baseline process count...');
  killLingering();
  await new Promise(r => setTimeout(r, 1000));
  const baseProcesses = getNovaProcesses();
  console.log(`  Baseline Nova processes: ${baseProcesses.length}`);
  if (baseProcesses.length !== 0) {
    throw new Error('Baseline cleanup failed');
  }

  // 1. Launch packaged Nova.exe with remote debugging
  console.log('\n[Phase B] Launching packaged Nova.exe with --remote-debugging-port=9222...');
  const child = spawn(novaExe, ['--remote-debugging-port=9222'], { detached: true, stdio: 'ignore' });
  child.unref();

  console.log('  Waiting for backend sidecar health on :8000...');
  const healthy = await checkBackendHealth(40, 800);
  if (!healthy) {
    throw new Error('Nova backend failed to reach healthy state');
  }
  console.log('  ✓ Nova backend sidecar is ONLINE (200 OK)');

  // 2. Enumerate Task Manager processes
  const running = getNovaProcesses();
  console.log(`\n[Phase C] Active Nova processes in Task Manager (${running.length} total):`);
  running.forEach(p => console.log(`  • [PID ${p.Id}] ${p.ProcessName}`));
  if (running.length < 2) {
    throw new Error('Expected at least Nova.exe and nova_core.exe to be running');
  }

  // 3. Connect via Puppeteer to test real user click on [X] button
  console.log('\n[Phase D] Connecting Puppeteer to live Nova.exe window...');
  const browser = await puppeteer.connect({
    browserURL: 'http://127.0.0.1:9222',
    defaultViewport: null
  });
  const pages = await browser.pages();
  console.log(`  Connected! Found ${pages.length} active window page(s).`);
  const page = pages.find(p => p.url().includes('index.html')) || pages[0];
  console.log(`  Targeting page: ${page.url()}`);

  // 4. Locate #nova-btn-close
  console.log('\n[Phase E] Locating Close Button [X] (#nova-btn-close)...');
  await page.waitForSelector('#nova-btn-close', { timeout: 10000 });
  console.log('  ✓ Real Close button found on screen.');

  // 5. Click the Close button [X]
  console.log('\n[Phase F] Simulating User Click on Close Button [X]...');
  await page.click('#nova-btn-close');
  console.log('  ✓ Click executed.');

  try {
    browser.disconnect();
  } catch (_) {}

  // 6. Monitor process termination
  console.log('\n[Phase G] Monitoring complete shutdown and process termination...');
  let remaining = [];
  const startTime = Date.now();
  for (let i = 0; i < 25; i++) {
    await new Promise(r => setTimeout(r, 400));
    remaining = getNovaProcesses();
    if (remaining.length === 0) break;
  }
  const duration = Date.now() - startTime;

  console.log(`  Termination wait duration: ${duration}ms`);
  console.log(`  Remaining Nova processes in Task Manager: ${remaining.length}`);

  if (remaining.length === 0) {
    console.log('  ✓ PASS: Zero Nova-owned processes remain in Task Manager!');
    console.log('  ✓ Nova.exe: COMPLETELY TERMINATED');
    console.log('  ✓ nova_core.exe: COMPLETELY TERMINATED');
    console.log('  ✓ Helper/utility processes: COMPLETELY TERMINATED');
  } else {
    remaining.forEach(p => console.error(`  FAIL: Still running: [PID ${p.Id}] ${p.ProcessName}`));
    throw new Error(`Shutdown incomplete! ${remaining.length} processes remaining.`);
  }

  // 7. Verify single instance lock released with immediate restart
  console.log('\n[Phase H] Testing Immediate Restart (verifying single-instance lock release)...');
  const child2 = spawn(novaExe, ['--remote-debugging-port=9222'], { detached: true, stdio: 'ignore' });
  child2.unref();

  const restartOk = await checkBackendHealth(35, 700);
  if (!restartOk) {
    throw new Error('Restart failed — single instance lock or backend port was not freed!');
  }
  console.log('  ✓ Immediate restart SUCCESSFUL! Backend healthy.');

  const running2 = getNovaProcesses();
  console.log(`  Active Nova processes after restart: ${running2.length}`);

  // 8. Test CLI --close invocation
  console.log('\n[Phase I] Testing CLI Close Command (Nova.exe --close)...');
  const closer = spawn(novaExe, ['--close'], { detached: true, stdio: 'ignore' });
  closer.unref();

  for (let i = 0; i < 25; i++) {
    await new Promise(r => setTimeout(r, 400));
    remaining = getNovaProcesses();
    if (remaining.length === 0) break;
  }
  console.log(`  Remaining Nova processes after --close: ${remaining.length}`);
  if (remaining.length !== 0) {
    throw new Error(`CLI --close failed! ${remaining.length} processes remaining.`);
  }
  console.log('  ✓ PASS: CLI --close cleanly terminated all Nova processes!');

  console.log('\n=================================================================');
  console.log('  PHASE 2 — STEP 0.1 REAL CLOSE BUTTON VERIFICATION: 100% PASS');
  console.log('=================================================================\n');
}

runTest().catch((err) => {
  console.error('\n❌ TEST FAILED:', err);
  killLingering();
  process.exit(1);
});
