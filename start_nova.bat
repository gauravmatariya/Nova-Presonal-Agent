@echo off
title NOVA OS Launcher
color 0b

echo ===================================================
echo             NOVA AI PERSONAL AGENT
echo           Permanent Auto-Start Launcher
echo ===================================================
echo.

set ROOT_DIR=%~dp0
set BACKEND_DIR=%ROOT_DIR%backend
set FRONTEND_DIR=%ROOT_DIR%frontend

echo [1/3] Checking and cleaning ports 8000 and 5173...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":5173" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1

echo [2/3] Starting NOVA Backend (Port 8000)...
start "NOVA Backend Server" cmd /k "cd /d "%BACKEND_DIR%" && (if exist venv\Scripts\python.exe (venv\Scripts\python.exe main.py) else (python main.py))"

timeout /t 2 /nobreak >nul

echo [3/3] Starting NOVA Frontend (Port 5173)...
start "NOVA Frontend UI" cmd /k "cd /d "%FRONTEND_DIR%" && npm run dev"

timeout /t 3 /nobreak >nul

echo.
echo ===================================================
echo   NOVA is now running!
echo   Frontend: http://localhost:5173
echo   Backend:  http://127.0.0.1:8000
echo ===================================================
echo.
echo Opening browser...
start http://localhost:5173

exit /b 0
