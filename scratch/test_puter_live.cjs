const { app, BrowserWindow } = require('electron');
const fs = require('fs');
const path = require('path');

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    show: false,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: false,
    }
  });

  // Load an actual HTTP origin or data URL
  // Note: Puter.js might require an origin (not data: URL) or localStorage access
  await win.loadURL('http://127.0.0.1:8000/api/status');

  await win.webContents.executeJavaScript(`
    const s = document.createElement('script');
    s.src = 'https://js.puter.com/v2/';
    document.head.appendChild(s);
  `);

  await new Promise(r => setTimeout(r, 2500));

  try {
    const result = await win.webContents.executeJavaScript(`
      (async () => {
        const out = {};
        try {
          out.hasPuter = typeof window.puter !== 'undefined';
          out.hasAi = typeof window.puter?.ai !== 'undefined';
          
          try {
            out.engines = await window.puter.ai.txt2speech.listEngines();
          } catch (e) {
            out.enginesErr = JSON.stringify(e, Object.getOwnPropertyNames(e));
          }

          try {
            out.voices = await window.puter.ai.txt2speech.listVoices();
          } catch (e) {
            out.voicesErr = JSON.stringify(e, Object.getOwnPropertyNames(e));
          }

          try {
            // Test simple txt2speech
            console.log('Testing txt2speech...');
            const audio = await window.puter.ai.txt2speech('Hello Nova');
            out.audioCreated = !!audio;
            out.audioType = typeof audio;
            out.audioTag = audio?.tagName;
            out.audioSrc = audio?.src?.slice(0, 50);
            out.audioDuration = audio?.duration;
          } catch (e) {
            out.speechErr = JSON.stringify(e, Object.getOwnPropertyNames(e));
          }

          return out;
        } catch (err) {
          return { fatal: err.message, stack: err.stack };
        }
      })()
    `);

    fs.writeFileSync(path.join(__dirname, 'puter_result.json'), JSON.stringify(result, null, 2));
    console.log('Result written to puter_result.json');
  } catch (err) {
    fs.writeFileSync(path.join(__dirname, 'puter_result.json'), JSON.stringify({ error: err.message }, null, 2));
  } finally {
    app.quit();
  }
});
