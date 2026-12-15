# NOVA AI — Development Handover Guide

## Key Workspace Paths
- **Repository Root:** `G:\Nova Presonal Agent`
- **Frontend & Electron Shell:** `G:\Nova Presonal Agent\frontend` (`dist_electron\` build output)
- **Backend FastAPI + Agents:** `G:\Nova Presonal Agent\backend` (`venv\`, `build_backend.ps1`, `nova_core.spec`)
- **Official Website (Next.js):** `G:\Nova Presonal Agent\website`
- **Supabase Global Schema:** `G:\Nova Presonal Agent\supabase\migrations\001_nova_global_schema.sql`
- **CI/CD Workflow:** `G:\Nova Presonal Agent\.github\workflows\nova-ci.yml`
- **Verified Owner & Baseline Backups:** `G:\Nova Presonal Agent\scratch\backups\initial-20261214` & `original-nova-20261214`

## First-Launch Owner Sign-In Note
- During earlier pre-handover runs, the `remembered` table in `%APPDATA%\NovaAccounts\accounts.sqlite` was cleared on sign-out (`remembered: 0`), while the owner account (`8439ef5d-4f83-4d4f-997d-0e1f915d60ce`), all `491` sessions / `1,669` messages (`history.bin` + `nova_memory.db`), and `6` provider keys (`providers.bin`) remain preserved and readable.
- On your next launch of `Nova`, sign in with your owner credentials and check **Remember Me** so subsequent 2-click / 4-click launches arm wake-first startup automatically.

## Pending External / User Actions
1. **Duplicate Cleanup Confirmation:** `G:\Nova Desktop` is absent on disk. The previous Codex session's duplicate build folder `G:\Nova Presonal Agent\release\` (`Nova-Setup-1.0.0-x64.exe`, `.sha256`, `README.md`) was retained untouched pending owner confirmation before removal.
2. **Git History Cleanup Before GitHub Push:** `git ls-files` shows `18` `backend/nova_*.db` files and legacy `frontend/dist_nbr_redesign/win-unpacked/` were tracked in earlier commits before `.gitignore` hardening. Clean/untrack them cleanly (e.g., `git rm --cached`) before pushing to GitHub.
3. **Cloud & Release Publishing (External Accounts Required):**
   - `gh`, `vercel`, `supabase`, and `mongosh` CLIs are not installed globally on this PC.
   - Connect Vercel (`website/` root) with `GITHUB_RELEASE_REPO`, `NEXT_PUBLIC_SITE_URL`, and optional Supabase public keys (`NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`).
   - Upload `frontend\dist_electron\Nova Setup 1.0.0.exe`, `.blockmap`, and `latest.yml` to a GitHub Release tag (`v1.0.0`) so both `/download` and `electron-updater` fetch live binaries.
   - Sign future public installers with an Authenticode code-signing certificate (`WIN_CSC_LINK`) to remove Windows SmartScreen prompts.
4. **Live Hardware Validation:** Verify physical microphone wake detection ("Hey Nova" / "Nova" / "Noah"), sleep/resume cycles, Google Chrome `Gaurav` profile interaction, and multi-day project continuation manually on your laptop audio hardware.
