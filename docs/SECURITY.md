# NOVA AI — Security & Privacy Architecture

## 1. Local Sidecar Authentication & Least Privilege (`ReleaseGuardMiddleware`)
- Electron generates a 64-hex ephemeral session token per launch (`NOVA_SESSION_TOKEN`), passes it via process environment, and injects `X-Nova-Session` into all renderer loopback calls (`127.0.0.1` HTTP & WebSocket).
- `ReleaseGuardMiddleware` (`backend/modules/release_guard.py`) pops `NOVA_SESSION_TOKEN` from `os.environ` into memory so child automation processes never inherit it, and rejects unauthenticated requests across HTTP & WebSocket with HTTP `403` / WebSocket `1008`.
- **Granular Capability Enforcement:**
  - Microphone / Wake / Live routes require `microphone === true`.
  - Plugin / Search Folder / File routes require `files === true`.
  - Screen / OCR / Vision routes require `screen === true`.
  - Desktop execution / OS / Browser automation routes require `automation === true`.
  - Camera & Multimodal Fusion (`/api/camera/*`, `/api/multimodal/*`) remain denied unless `camera === true`.
- Destructive `/api/execute` actions (`delete_file`, `close_app`, `execute_command`) return `CONFIRMATION_REQUIRED` unless explicitly confirmed.

## 2. DPAPI & Cryptographic Isolation
- Electron `safeStorage` (Windows DPAPI under `%APPDATA%\NovaAccounts\runtime`) seals `history.bin`, `providers.bin`, and `accounts.sqlite` remembered tokens.
- Recovery from storage-context mismatches (`historyRecover`) creates timestamped backups before rebuilding `history.bin` from `nova_memory.db` and never silently overwrites corrupt/foreign encrypted files with empty chat history.
- `AES256Vault` generates a random 16-byte per-profile `.vault_salt` (`0600`) for new vaults while preserving backwards-compatible decryption for pre-existing vaults.

## 3. Owner Privileges & Governance Boundaries
- Owner role is checked server/main-process side (`user.role === 'owner'` locally, and `public.nova_is_owner()` + JWT/service verification in `supabase_sync.py`).
- Normal users never receive the Dashboard navigation button or owner APIs.
- Owner aggregate telemetry includes zero access to private chat transcripts, memories, files, or provider keys.

## 4. Known Boundaries & Secret Hygiene
- Application-level profile folders inside Windows `%APPDATA%` protect separate Nova accounts on the same Nova runtime, but do **not** act as an OS sandbox against another person logged into the same Windows user account with filesystem permissions. Use separate Windows user accounts on shared laptops.
- Zero `.env`, API keys, `.sqlite`, or personal `.db` artifacts are packaged inside `app.asar` or `nova_core.exe` (`frontend/package.json` excludes `!**/.env*`, `!**/*.db`, `!**/*.sqlite*`).
- Legacy provider keys previously present in older dev logs/code must be treated as rotated/revoked via provider consoles and re-entered safely inside **Account -> Providers**.
