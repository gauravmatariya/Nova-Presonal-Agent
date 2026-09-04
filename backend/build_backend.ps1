$ErrorActionPreference = "Stop"

Write-Host "Building Nova Core Backend..."
.\venv\Scripts\pyinstaller.exe --name nova_core --noconfirm --onedir --hidden-import uvicorn --hidden-import fastapi --hidden-import pydantic --hidden-import psutil --hidden-import dotenv --hidden-import PIL --hidden-import cv2 --hidden-import pyautogui --hidden-import mss --hidden-import keyboard --collect-all uvicorn --collect-all fastapi --collect-all pydantic main.py

Write-Host "Done! Built executable is in dist/nova_core/nova_core.exe"
