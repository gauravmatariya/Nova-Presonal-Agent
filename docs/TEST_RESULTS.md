# NOVA AI — Verified Test & Build Results

All results below were executed and observed directly after the corresponding code and build changes:

## 1. Backend Regression Suites (`pytest`, After Final Code Edits)
- **Command:** `pytest -q backend/tests/test_security_memory_recovery.py backend/tests/test_supabase_sync.py backend/tests/test_profile_plugin_storage.py backend/test_agent_workflow.py backend/test_parallel_execution_recovery.py backend/test_desktop_voice_plugins.py backend/test_supervisor_recovery.py backend/test_workflow_api_local.py backend/test_hinglish_speech.py backend/tests/test_live_voice_engine.py`
- **Result:** **83 passed, 0 failed** (36.75s)
- **Coverage:** Granular `ReleaseGuardMiddleware` permission enforcement & `/api/multimodal/fusion` 403 block, `/api/execute` confirmation gate, Memory Manager CRUD/Settings/Export, Search Folders allowlist, Resource Mode persistence, `AES256Vault` per-profile salt + no MD5 embeddings, LangGraph `WorkflowState` bounded retry, `NovaOrchestrator` per-graph cancel isolation, router WhatsApp/regex fixes, Supabase offline fallback & owner RBAC, parallel execution & profile isolation, Hinglish TTS sanitization, Live voice engine.

## 2. Frontend Node Unit Tests (After Final Code Edits)
- **Command:** `node --test test_interaction_authority.cjs test_live_transcript.cjs test_same_breath_command.cjs test_voice_playback_state.cjs test_fast_live_endpoint.cjs test_desktop_tts_timing.mjs test_accounts.cjs tests/history.test.mjs tests/history_recovery.test.mjs`
- **Result:** **35 passed, 0 failed** (12.34s)
- **Coverage:** Local auth, DPAPI remembered sessions, recovery code rotation, owner-only dashboard & suspension, non-owner verified `deleteAccount`, encrypted history schema & DB recovery, wake interaction authority, `Nova`/`Noah` same-breath commands, TTS timing & barge-in playback guards, fast Live endpoints.

## 3. Frozen PyInstaller Backend (`nova_core.exe`) Verification
- **`verify_packaged_binary.py`:** **PASSED** (`/health` 200 authenticated, unauthenticated `/health` rejected with HTTP `403`, `/api/tasks/interrupted` 200, clean process termination).
- **`smoke_frozen_desktop.py`:** **PASSED (`Failures: []`)** across `profile1` and `profile2` (unauthenticated 403 rejection, isolated user memory & JSON sync, wake diagnostics READY, 17-agent registry, LangGraph 4-node workflow `prepare -> execute -> verify -> recover`, offline Vosk STT, offline Kokoro TTS).

## 4. Packaged Electron & Installed Original Nova E2E Verification
- **Installed Smoke Test (`smoke-packaged.cjs` against `C:\Users\gaura\AppData\Local\Programs\frontend\resources`):** **PASSED (Exit 0, 20s)** on warm run (note: initial cold run immediately post-install hit `58s` timeout waiting on post-logout backend restart during first defender scan). Verified signup, onboarding, scoped 403 API enforcement, admin denial, history save/restore, logout isolation, authenticated `ws://127.0.0.1:8000/api/wake/stream`, 2-click vs 4-click `second-instance` activation, and non-zero dashboard count.
- **Installed Binary Hash Parity:** `%LOCALAPPDATA%\Programs\frontend\Nova.exe`, `resources\app.asar`, and `resources\backend\nova_core.exe` matched `frontend\dist_electron\win-unpacked` SHA-256 100%; Registry updated to `Nova 1.0.0` under `ca1ea168-9c17-5580-83ae-7894e1be3fd5`.
- **Real Owner Profile Decryption Check (`verify_real_owner_ro.cjs` under `%APPDATA%\NovaAccounts\runtime` via Electron DPAPI & installed `history_recovery.cjs`):** **Exit 0 (`REAL_OWNER_DECRYPT_OK`)** — unlocked `492` conversations (`491` non-empty, `1,669` messages) and `6` provider keys (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_API_KEY`).
- **Owner & Recovery Sandbox Suites (`verify-owner-dbg.cjs`, `verify-recovery-ui.cjs`):** Both exited `0` (global window controls on all tested views, wake-first 2-click cold start & 4-click window restore, temporary chat mode non-destructive behavior, DB recovery).

## 5. Website (`website/`) & Resource Mode Telemetry
- **`tsc --noEmit` & `next build`:** Exit `0` — all 14 Next.js App Router pages and API routes compiled cleanly with updated installer SHA-256 metadata.
- **Backend FastAPI Resource Mode Measurements (`bench_modes.py` via `TestClient`):**
  - `eco`: `poll_ms=2500`, `warm_models=False`, `fps=24`, `rss_mb=209.0`, `threads=23`, `cpu=0.0`
  - `balanced`: `poll_ms=1200`, `warm_models=True`, `fps=45`, `rss_mb=209.6`, `threads=23`, `cpu=0.0`
  - `performance`: `poll_ms=500`, `warm_models=True`, `fps=60`, `rss_mb=209.7`, `threads=23`, `cpu=0.0`
