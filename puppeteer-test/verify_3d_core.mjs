import puppeteer from 'puppeteer';
import { spawn } from 'child_process';
import path from 'path';

const ARTIFACT_DIR = 'C:\\Users\\gaura\\.gemini\\antigravity-ide\\brain\\1878ccf8-ad52-4e72-8ee3-fea951a36730';
const FRONTEND_DIR = 'g:\\Nova Presonal Agent\\frontend';

async function waitPort(url, timeout = 10000) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    try {
      const res = await fetch(url);
      if (res.ok || res.status < 500) return true;
    } catch (_) {}
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error(`Timeout waiting for ${url}`);
}

(async () => {
  console.log('=== STARTING 3D PROCEDURAL CORE VERIFICATION ===');
  
  // Start vite preview server
  const previewProcess = spawn('cmd.exe', ['/c', 'npx vite preview --port 5174'], {
    cwd: FRONTEND_DIR,
    stdio: 'pipe',
  });

  previewProcess.stdout.on('data', d => console.log(`[Vite] ${d.toString().trim()}`));
  previewProcess.stderr.on('data', d => console.log(`[Vite ERR] ${d.toString().trim()}`));

  try {
    await waitPort('http://localhost:5174');
    console.log('  ✓ Vite preview server is ready at http://localhost:5174');

    const browser = await puppeteer.launch({
      headless: 'new',
      executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
      args: ['--no-sandbox', '--disable-setuid-sandbox', '--use-gl=angle', '--enable-webgl', '--ignore-gpu-blocklist']
    });

    const page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 800 });

    await page.goto('http://localhost:5174', { waitUntil: 'networkidle2' });

    // Wait for canvas to be mounted
    await page.waitForSelector('#nova-cinematic-hud-root canvas', { timeout: 10000 });
    console.log('  ✓ #nova-cinematic-hud-root canvas mounted');

    // 1. IDLE State: Capture after 2 seconds of smooth animation
    await new Promise(r => setTimeout(r, 2000));
    await page.screenshot({ path: path.join(ARTIFACT_DIR, 'core_idle_refined.png') });
    console.log('  ✓ IDLE state screenshot captured (core_idle_refined.png)');

    // 2. SPEAKING State: Simulate TTS voice amplitude
    await page.evaluate(() => {
      window.__novaMouth = 0.85;
    });
    await new Promise(r => setTimeout(r, 1500));
    await page.screenshot({ path: path.join(ARTIFACT_DIR, 'core_speaking_refined.png') });
    console.log('  ✓ SPEAKING audio-reactive state captured (core_speaking_refined.png)');

    // 3. Close browser
    await browser.close();
    console.log('=== VERIFICATION COMPLETED SUCCESSFULLY ===');
  } finally {
    previewProcess.kill('SIGTERM');
    spawn('cmd.exe', ['/c', 'taskkill /F /T /PID ' + previewProcess.pid]);
  }
  process.exit(0);
})();
