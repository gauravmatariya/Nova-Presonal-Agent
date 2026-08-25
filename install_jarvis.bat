@echo off
echo Installing NOVA JARVIS dependencies...
cd /d "h:\Nova Presonal Agent\backend"
venv\Scripts\pip.exe install playwright elevenlabs pycryptodome cryptography pywhatkit websockets
echo.
echo Installing Playwright Chromium browser...
venv\Scripts\python.exe -m playwright install chromium
echo.
echo [DONE] All JARVIS dependencies installed!
pause
