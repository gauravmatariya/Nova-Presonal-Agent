$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

Write-Host "Building Nova Core Backend in $scriptDir..."
$pyinstaller = Join-Path $scriptDir "venv\Scripts\pyinstaller.exe"
& $pyinstaller --name nova_core --noconfirm --onedir --hidden-import uvicorn --hidden-import fastapi --hidden-import pydantic --hidden-import psutil --hidden-import dotenv --hidden-import PIL --hidden-import cv2 --hidden-import pyautogui --hidden-import mss --hidden-import keyboard --collect-all uvicorn --collect-all fastapi --collect-all pydantic main.py

Write-Host "Done! Built executable is in dist/nova_core/nova_core.exe"
