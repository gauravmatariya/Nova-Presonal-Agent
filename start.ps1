$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "`n  ┌─────────────────────────────────────┐"
Write-Host "  │       NOVA OS v2.0 — Starting     │"
Write-Host "  └─────────────────────────────────────┘`n"

# ── Helper to Kill Port ──────────────────────────────────────
function Kill-Port {
    param([int]$Port)
    $Connections = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($Connections) {
        foreach ($Conn in $Connections) {
            $ProcId = $Conn.OwningProcess
            if ($ProcId) {
                Write-Host "Killing process $ProcId on port $Port"
                Stop-Process -Id $ProcId -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

# ── Backend ──────────────────────────────────────
Write-Host "▶  Starting NOVA Backend (port 8000)..."
Set-Location "$ScriptDir\backend"

if (Test-Path "venv\Scripts\Activate.ps1") {
    . "venv\Scripts\Activate.ps1"
} else {
    Write-Host "   ⚠️  No venv found. Creating one..."
    python -m venv venv
    . "venv\Scripts\Activate.ps1"
    pip install fastapi uvicorn psutil --quiet
}

Kill-Port 8000

# Start backend job
$BackendJob = Start-Job -ScriptBlock {
    param($Dir)
    Set-Location $Dir
    while ($true) {
        if (Test-Path ".\venv\Scripts\python.exe") {
            .\venv\Scripts\python.exe main.py
        } else {
            python main.py
        }
        Write-Host "⚠️ Backend crashed or stopped. Restarting in 2s..."
        Start-Sleep -Seconds 2
    }
} -ArgumentList "$ScriptDir\backend"

Write-Host "   ✅ Backend Job: $($BackendJob.Id) (Auto-restart enabled)"

# ── Frontend ─────────────────────────────────────
Write-Host "▶  Starting NOVA Frontend (port 5173)..."
Set-Location "$ScriptDir\frontend"

Kill-Port 5173

# Start frontend job
$FrontendJob = Start-Job -ScriptBlock {
    param($Dir)
    Set-Location $Dir
    while ($true) {
        if (Get-Command npm.cmd -ErrorAction SilentlyContinue) {
            npm.cmd run dev
        } else {
            npm run dev
        }
        Write-Host "⚠️ Frontend crashed or stopped. Restarting in 2s..."
        Start-Sleep -Seconds 2
    }
} -ArgumentList "$ScriptDir\frontend"

Write-Host "   ✅ Frontend Job: $($FrontendJob.Id) (Auto-restart enabled)"

# ── Done ─────────────────────────────────────────
Write-Host "`n  ✅ NOVA is starting up!"
Write-Host "  ─────────────────────────────────────────"
Write-Host "  Frontend  →  http://localhost:5173"
Write-Host "  Backend   →  http://localhost:8000"
Write-Host "  ─────────────────────────────────────────"
Write-Host "  Press Ctrl+C to stop both servers.`n"

Set-Location $ScriptDir

try {
    # Keep the script running to catch Ctrl+C
    while ($true) {
        Start-Sleep -Seconds 1
    }
} finally {
    Write-Host "`n  Shutting down NOVA..."
    Stop-Job -Id $BackendJob.Id -Force -ErrorAction SilentlyContinue
    Remove-Job -Id $BackendJob.Id -Force -ErrorAction SilentlyContinue
    Stop-Job -Id $FrontendJob.Id -Force -ErrorAction SilentlyContinue
    Remove-Job -Id $FrontendJob.Id -Force -ErrorAction SilentlyContinue
    Kill-Port 8000
    Kill-Port 5173
    Write-Host "Done."
}
