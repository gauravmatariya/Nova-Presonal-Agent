# NOVA AI v1.0.0 — Release Notes

- **Installer:** `Nova Setup 1.0.0.exe` (`760,561,664` bytes / `725.33 MB`)
- **SHA-256:** `3E251D1760F486CCAB3C06BF216D9F796DE362C4D5D608C4350E777BC32222A4`
- **Upgrade Target:** In-place upgrade for `%LOCALAPPDATA%\Programs\frontend\Nova.exe` (`ca1ea168-9c17-5580-83ae-7894e1be3fd5`)

## Highlights
- Resolves the post-login blank workspace / `"Chat history unavailable. Retry"` DPAPI storage-context mismatch with non-destructive SQLite recovery, timestamped backups, temporary chat fallback, and Provider reconfiguration UI.
- Adds global Minimize, Maximize/Restore, and Close controls plus top-level `ErrorBoundary` recovery outside auth/workspace loaders.
- Restores original wake-first startup (2-click background wake arming, 4-click full app launch with cold-start buffering, and `Hey Nova` / `Noah` compact animated eclipse overlay).
- Adds user-controlled Memory Manager (`Memory` tab: view/edit/delete facts, pause/temporary mode, JSON export), Authorized Search Folders & Eco/Balanced/Performance profile controls (`System` tab), and self-service local account deletion for non-owner users.
- Hardens `ReleaseGuardMiddleware` with least-privilege permission checks (`microphone`, `files`, `screen`, `automation`), camera/multimodal fusion lock, explicit `/api/execute` confirmation gate, per-profile `AES256Vault` salts, LangGraph `WorkflowState` bounded retries, and per-graph task cancellation.
- Ships official `website/` Next.js app, `supabase/migrations/001_nova_global_schema.sql`, `electron-updater` GitHub integration, and `.github/workflows/nova-ci.yml`.
