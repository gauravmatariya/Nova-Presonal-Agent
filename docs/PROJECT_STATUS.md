# NOVA AI — Project Status Report

**Date:** 2026-12-14  
**Target Release:** Original `Nova` v1.0.0 (`com.nova.ai`, GUID `ca1ea168-9c17-5580-83ae-7894e1be3fd5`)  
**Installed Binary:** `%LOCALAPPDATA%\Programs\frontend\Nova.exe` (`EXE_MATCH=True`, `ASAR_MATCH=True`, `CORE_MATCH=True`)  
**Installer Artifact:** `G:\Nova Presonal Agent\frontend\dist_electron\Nova Setup 1.0.0.exe` (`760,561,664` bytes / `725.33 MB`, SHA-256 `3E251D1760F486CCAB3C06BF216D9F796DE362C4D5D608C4350E777BC32222A4`)

## Completed Milestones
1. **Original Software Preserved & Upgraded In Place:** Restored original `Nova` build config into `frontend\dist_electron`, rebuilt `nova_core.exe` and `Nova Setup 1.0.0.exe`, and upgraded `%LOCALAPPDATA%\Programs\frontend\Nova.exe` in place under original Registry GUID `ca1ea168-9c17-5580-83ae-7894e1be3fd5` and desktop shortcut `C:\Users\gaura\Desktop\Nova.exe` target (`Nova.lnk`).
2. **Owner Chat History & Providers Recovered:** Fixed the `safeStorage` context mismatch caused by the earlier `scratch/ship/owner-migrate.cjs` temp profile. Rebuilt `history.bin` (`492` conversations / `491` non-empty sessions / `1,669` messages) and `providers.bin` (`6` provider keys) inside `%APPDATA%\NovaAccounts\runtime`, verified read-only via the installed `app.asar`. All recovery backups under `recovery-*` and `%APPDATA%\frontend\nova_memory.db` remain intact.
3. **Permanent Global Window Controls & Error Boundaries:** `WindowControls.jsx` and `ErrorBoundary.jsx` (`level="app"`) keep Minimize, Maximize/Restore, Close, `Alt+F4`, and drag regions accessible on Login, Signup, Onboarding, History Loading/Recovery, Workspace, and Dashboard screens.
4. **Activation & Voice/Hinglish Enhancements:** Preserved 2-click wake arming, 4-click full window launch (including cold-start buffering), and compact eclipse wake overlay. Integrated Hinglish phonetic alias repair (`wake_engine.py`, `voice_engine.py`), TTS sanitization (`hinglish_speech.py`), fast Live controls, same-breath command fallback, sustained acoustic barge-in, and owner/overlay speaking sync.
5. **Agents, LangGraph, Memory & Security Hardening:**
   - Added explicit `WorkflowState` / `TaskLifecycleState` states and bounded `recover` retry graph in `backend/modules/execution/agent_workflow.py`.
   - Fixed `NovaOrchestrator` `REFOCUS` window manager imports (`modules.services.automation`) and per-graph cancellation (`task_id` scoping + epoch isolation).
   - Fixed `ReleaseGuardMiddleware` (applied at FastAPI module level, blocking `/api/multimodal/fusion` & camera by default, granular per-capability routing for `microphone`, `files`, `screen`, `automation`).
   - Added Memory Manager CRUD/Settings/Export APIs & React tab, Search Folders allowlist API & React UI, Eco/Balanced/Performance hardware mode controls, and account deletion for non-owner local users.
   - Added Supabase PostgreSQL + RLS migration schema (`supabase/migrations/001_nova_global_schema.sql`), `supabase_sync.py` offline-first adapter + server-side owner RBAC, and `electron-updater` GitHub integration.
6. **Official Next.js Website (`website/`):** Completed all 14 App Router routes including Home (interactive Nova orb), Features/17 Agents, live Download + SHA-256 verification, Changelog, Support FAQ, Sign-In, Owner Governance Gate, Privacy, Terms, `sitemap.xml`, and `robots.txt` (`tsc --noEmit` & `next build` clean).
7. **CI/CD Workflow:** Added `.github/workflows/nova-ci.yml`.
