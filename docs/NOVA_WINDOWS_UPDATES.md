# Nova for Windows

Version 1.0.1 is the bootstrap release. Exit the old app, run the installer once over the existing installation, then launch Nova normally. Do not uninstall first. The old 0.0.0 app checked a private repository and had no download action.

- Public binaries only — https://github.com/gauravmatariya/nova-releases/releases/latest
- The source repository stays separate. Never publish the unpacked app, user directories, caches, .env files or signing material.
- Checks start after 20 seconds, repeat every six hours and run after resume. Connection failures retry after 30 minutes. Settings > System shows progress and allows a manual check.
- Nova verifies a pinned Ed25519 signature covering the target, version, filename, size and SHA-512, then electron-updater verifies the file during download. The installer itself does not yet have Windows Authenticode signing. Users should check the bootstrap installer SHA-256 against the release before running it.
- Updates apply at normal app exit. No forced restart during work. Keep at least 5 GB free on the installation and cache drives. Update cache lives under %LOCALAPPDATA%\frontend-updater. Local accounts and workspaces stay under %APPDATA%\NovaAccounts.
- In an emergency set NOVA_DISABLE_AUTOUPDATE=1 before starting Nova. Publish a higher signed patch version for a corrective release. Do not overwrite published files.
- GPU display acceleration depends on Chromium and the graphics driver. Eco uses local CPU. Balanced and Performance can use DirectML for the CLIP text encoder. Speech and image models use CPU. Performance depends on hardware. Online research and configured external providers still use network services.

## Release checklist

Build on the designated Windows release account. Preserve the encrypted key at %LOCALAPPDATA%\NovaRelease\signing.dpapi and the Windows profile that protects it. The public key is frontend/desktop/services/release_key.json. Do not regenerate the pair. Losing access to the private key requires a new manually installed trust bootstrap. Never commit the secret.

1. Increment frontend/package.json and its lockfile to the same stable version. Keep the application ID, NSIS GUID and installed directory unchanged. Prepare a clean release configuration without provider credentials. Review the release notes in frontend/scripts/publish-windows.py for each version.
2. Run the following from the repository root with the existing backend build environment and model files. Install the pinned GPU overlay per backend/build_backend.ps1 if missing.

~~~powershell
$env:TEMP = (New-Item -ItemType Directory -Force scratch/ship/tmp).FullName
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force scratch/tmp | Out-Null
./backend/build_backend.ps1
if ($LASTEXITCODE) { throw 'Backend failed' }
backend\venv\Scripts\python.exe scratch/ship/smoke.py
if ($LASTEXITCODE) { throw 'Backend tests failed' }
Push-Location frontend
try {
  node --test tests/*.test.*
  if ($LASTEXITCODE) { throw 'Tests failed' }
  npm.cmd run electron:build
  if ($LASTEXITCODE) { throw 'Windows build failed' }
} finally { Pop-Location }
~~~

3. Verify the packaged app with isolated profiles, inspect artifacts for personal data, confirm version and test the upgrade before publishing. Never use a CI placeholder backend. Ensure only one release upload is running.
4. With release approval, run the following from the repository root. Python 3.11+ and requests are required. Git Credential Manager supplies GitHub authentication for the release owner. The script uploads a draft and verifies all three GitHub asset hashes before publishing.

~~~powershell
backend\venv\Scripts\python.exe frontend/scripts/publish-windows.py --publish
~~~

5. Verify the public GitHub feed in an unauthenticated session and the installed System panel. Update website release metadata and publish separately if authorized. Users on 1.0.1 or newer receive only published releases, never unpublished local source changes.
