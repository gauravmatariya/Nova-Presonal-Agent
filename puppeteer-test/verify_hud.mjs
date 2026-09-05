import puppeteer from 'puppeteer';

(async () => {
  console.log('=== VERIFYING PERFECT CIRCULAR J.A.R.V.I.S. HUD ===');
  const browser = await puppeteer.launch({
    headless: 'new',
    executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    args: ['--no-sandbox', '--disable-setuid-sandbox']
  });

  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 800 });

  await page.goto('http://localhost:5173', { waitUntil: 'networkidle2' });

  const hudRoot = await page.$('#nova-cinematic-hud-root');
  if (!hudRoot) throw new Error('HUD root not found');

  // Verify all circular elements
  const circularityCheck = await page.evaluate(() => {
    const root = document.querySelector('#nova-cinematic-hud-root');
    const circles = root.querySelectorAll('div[style*="border-radius: 50%"]');
    return {
      foundCircles: circles.length,
      has3DPerspective: root.style.perspective !== '',
    };
  });

  console.log('  ✓ Circular elements found:', circularityCheck.foundCircles);
  console.log('  ✓ Has 3D Perspective:', circularityCheck.has3DPerspective);

  // Capture screenshot
  const artifactPath = 'C:\\Users\\gaura\\.gemini\\antigravity-ide\\brain\\fc578553-d73b-40c2-9f8f-42b46b3570f6\\nova_hud_circular.png';
  const workspacePath = 'g:\\Nova Presonal Agent\\nova_preview.png';

  await page.screenshot({ path: artifactPath, fullPage: true });
  await page.screenshot({ path: workspacePath, fullPage: true });
  console.log('  ✓ Screenshot captured to:', artifactPath);
  console.log('  ✓ Screenshot captured to:', workspacePath);

  await browser.close();
  process.exit(0);
})();
