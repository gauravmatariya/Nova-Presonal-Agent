# NOVA AI — System Architecture

## 1. Original Desktop Application Identity
- **Application Name:** `Nova` (`appId: com.nova.ai`)
- **Build Output:** `G:\Nova Presonal Agent\frontend\dist_electron`
- **Installed Binary (In-Place Upgrade Target):** `%LOCALAPPDATA%\Programs\frontend\Nova.exe`
- **NSIS Installer Identity:** `ca1ea168-9c17-5580-83ae-7894e1be3fd5` (`Nova Setup 1.0.0.exe`)

## 2. Activation & Window Lifecycle
- **First Run / Expired Session:** Immediately opens main Electron window for local Login / Signup (`AccountGate.jsx`) followed by 7 explicit Windows permissions (`Microphone`, `Background mode`, `Launch at sign-in`, `Files and folders`, `Screen access`, `Desktop control`, `Notifications`).
- **2 Clicks (Desktop Shortcut Double-Click):** For authenticated users with `microphone && background` permissions, arms `wake_background.html` quietly without opening the full window.
- **4 Clicks (Two Launches within Multi-Click Window):** Cold-start deadline (`coldStartWakeDeadline`) + single-instance `second-instance` handler opens the full Nova workspace (`NovaMainApp`).
- **"Hey Nova" / "Noah" Wake Word:** Opens the original compact bottom eclipse overlay (`public/wake_overlay.html` + `public/wake-orb.js`) while preserving standby when only the overlay is closed.
- **Global Window Controls:** `WindowControls.jsx` mounts outside `<AccountGate>` and `<Suspense>` so Minimize, Maximize/Restore, Close, and `Alt+F4` remain usable across loading, error, onboarding, history recovery, and crash `ErrorBoundary` states.

## 3. Data & Per-Account Isolation
- **Account Store:** `%APPDATA%\NovaAccounts\accounts.sqlite` (scrypt password verification, rate limiting, single-use recovery codes, DPAPI-sealed `remembered` sessions in `%APPDATA%\NovaAccounts\runtime` context).
- **Per-Profile Directory:** `%APPDATA%\NovaAccounts\profiles\<account-id>\` stores isolated `history.bin`, `providers.bin`, `nova_memory.db`, `nova_user_memory.json`, `nova_vault.db` (per-profile `.vault_salt`), `nova_chroma/`, `voice-bookmarks.sqlite3`, `clip-v1.sqlite3`, `search-folders.txt`, `memory_settings.json`, `resource_mode.json`, and `recovery-*` backups.

## 4. Intelligence, Orchestrator & LangGraph Workflow
- **Workflow Engine (`backend/modules/execution/agent_workflow.py`):** LangGraph `StateGraph` (`prepare` -> `execute` -> `verify` -> optional bounded `recover` retry loop) tracking explicit `WorkflowState` / `TaskLifecycleState` (`QUEUED`, `PLANNING`, `RUNNING`, `WAITING_FOR_USER`, `VERIFYING`, `RETRYING`, `RECOVERING`, `COMPLETED`, `FAILED`, `CANCELLED`).
- **Master Orchestrator (`backend/modules/execution/nova_orchestrator.py`):** DAG scheduler with per-graph cancellation (`_cancel_event` + `_cancel_epoch`), resource locking, state-aware `RecoveryEngine` (`modules.services.automation.get_window_manager`), and 17 registered specialist agents (`backend/modules/core/agent_registry.py`).

## 5. Voice & Hinglish Pipeline
- **Wake Layer:** Offline Vosk model + phonetic Hinglish alias repair (`Nova`, `Hey Nova`, `Noah`, `Hey Noah`) in `wake_background.html`, `wake_engine.py`, and `voice_engine.py`.
- **TTS Output:** Consistent local female voice (`kokoro-local`), markdown/emoji/URL sanitization (`hinglish_speech.py`), sustained loud barge-in support, and AEC speaking notifications (`notifyWakeSpeakingStart` / `notifyWakeSpeakingDone`).

## 6. Cloud Schema & Official Website
- **Website (`website/`):** Next.js 16 + TypeScript + Tailwind v4 app resolving live Windows installer downloads & SHA-256 checksums via `/api/release` (GitHub Releases + manifest fallback).
- **Supabase Global Schema (`supabase/migrations/001_nova_global_schema.sql`):** PostgreSQL schema + RLS separating user data (`auth.uid() = user_id`), device sessions, opt-in AES-256-GCM synced messages/memories, and owner-only aggregate analytics (`get_nova_owner_stats`).
