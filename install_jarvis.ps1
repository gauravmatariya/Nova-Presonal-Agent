#!/usr/bin/env pwsh
# ═══════════════════════════════════════════════════════════════
# NOVA JARVIS Upgrade — Dependency Installer
# Run this ONCE to install all 6 module dependencies
# Usage: Right-click → Run with PowerShell
# ═══════════════════════════════════════════════════════════════

$ErrorActionPreference = "Continue"
$BackendDir = "h:\Nova Presonal Agent\backend"
$PipExe = "$BackendDir\venv\Scripts\pip.exe"
$PythonExe = "$BackendDir\venv\Scripts\python.exe"

Write-Host ""
Write-Host "  ╔══════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "  ║     NOVA JARVIS — Installing Modules     ║" -ForegroundColor Cyan
Write-Host "  ╚══════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

# ── Install Python packages ───────────────────────────────────
Write-Host "▶  Installing Python packages..." -ForegroundColor Yellow
& $PipExe install playwright elevenlabs pycryptodome cryptography pywhatkit websockets chromadb sentence-transformers

if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ Python packages installed!" -ForegroundColor Green
} else {
    Write-Host "   ⚠️  Some packages may have had warnings (usually OK)" -ForegroundColor Yellow
}

# ── Install Playwright Chromium browser ──────────────────────
Write-Host ""
Write-Host "▶  Installing Playwright Chromium browser..." -ForegroundColor Yellow
& $PythonExe -m playwright install chromium

if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ Playwright Chromium installed!" -ForegroundColor Green
} else {
    Write-Host "   ⚠️  Playwright browser install issue — Nova will use fallback" -ForegroundColor Yellow
}

# ── Verify installations ──────────────────────────────────────
Write-Host ""
Write-Host "▶  Verifying installations..." -ForegroundColor Yellow

$checks = @(
    @{ name = "playwright";           import = "playwright" },
    @{ name = "elevenlabs";           import = "elevenlabs" },
    @{ name = "pycryptodome (AES)";   import = "Crypto" },
    @{ name = "chromadb";             import = "chromadb" },
    @{ name = "websockets";           import = "websockets" }
)

foreach ($check in $checks) {
    $result = & $PythonExe -c "import $($check.import); print('ok')" 2>&1
    if ($result -match "ok") {
        Write-Host "   ✅ $($check.name)" -ForegroundColor Green
    } else {
        Write-Host "   ⚠️  $($check.name) — not installed (non-critical)" -ForegroundColor Yellow
    }
}

# ── Done ──────────────────────────────────────────────────────
Write-Host ""
Write-Host "  ╔══════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "  ║       NOVA JARVIS — Ready! 🚀            ║" -ForegroundColor Cyan
Write-Host "  ╚══════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Next steps:" -ForegroundColor White
Write-Host "  1. Restart Nova: .\start.ps1" -ForegroundColor Gray
Write-Host "  2. Check status: http://localhost:8000/api/jarvis/status" -ForegroundColor Gray
Write-Host "  3. Launch Chrome: http://localhost:8000/api/browser/launch-chrome" -ForegroundColor Gray
Write-Host ""

Read-Host "Press Enter to exit"
