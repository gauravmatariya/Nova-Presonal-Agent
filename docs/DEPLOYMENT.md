# NOVA AI — Deployment & Release Runbook

## 1. Windows Build Environment Constraints
- **System Drive Caution:** Ensure `TEMP`, `TMP`, `npm_config_cache`, `ELECTRON_CACHE`, `ELECTRON_BUILDER_CACHE`, and `PYINSTALLER_CONFIG_DIR` point to `G:\Nova Presonal Agent\scratch\...` when `C:` free space is limited.

## 2. Rebuilding Frozen Backend (`nova_core.exe`)
```powershell
$root = "G:\Nova Presonal Agent"
$ship = Join-Path $root "scratch\ship"
$tmp = (New-Item -ItemType Directory -Force (Join-Path $ship "tmp")).FullName
$env:TEMP = $tmp; $env:TMP = $tmp; $env:PYINSTALLER_CONFIG_DIR = $tmp; $env:PYTHONUTF8 = '1'
& "$root\backend\venv\Scripts\python.exe" -m PyInstaller --noconfirm --distpath "$ship\dist" --workpath "$ship\work" "$root\backend\nova_core.spec"
```
Verify frozen backend against clean isolated profiles:
```powershell
& "$root\backend\venv\Scripts\python.exe" "$root\backend\tests\smoke_frozen_desktop.py" "$ship\dist\nova_core\nova_core.exe"
```

## 3. Rebuilding Original Nova Windows Installer
```powershell
Set-Location "G:\Nova Presonal Agent\frontend"
npm.cmd run build
npx.cmd electron-builder --win nsis --x64 --publish never
```
Artifacts appear inside `G:\Nova Presonal Agent\frontend\dist_electron\`:
- `win-unpacked\Nova.exe`
- `Nova Setup <version>.exe`
- `Nova Setup <version>.exe.blockmap`
- `latest.yml`

## 4. Publishing Installer & Auto-Updater Feed (GitHub Releases)
1. Compute installer SHA-256:
   `Get-FileHash "G:\Nova Presonal Agent\frontend\dist_electron\Nova Setup 1.0.0.exe" -Algorithm SHA256`
2. Update `website/src/data/release-manifest.json` with exact `sha256` and `installerSizeBytes`.
3. Create GitHub Release tag (e.g. `v1.0.0`) on `gauravmatariya/Nova-Presonal-Agent` attaching `Nova Setup 1.0.0.exe`, `Nova Setup 1.0.0.exe.blockmap`, and `latest.yml`.
4. `electron-updater` checks GitHub Releases asynchronously after desktop startup when packaged (`NOVA_DISABLE_AUTOUPDATE=1` disables checks for offline test runs).

## 5. Authenticode Signing (Pre-Public Production Recommendation)
- Set `WIN_CSC_LINK` & `WIN_CSC_KEY_PASSWORD` in CI or local secure environment and enable `"signAndEditExecutable": true` before public mass distribution to eliminate Windows SmartScreen warnings.
