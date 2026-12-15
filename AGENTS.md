# Nova project preferences

- Upgrade the original Electron app in place. Preserve its identity, shortcut, data and wake overlay. Do not create a separate Nova Desktop app or duplicate installation.
- Nova 1.0.1 is the upgrade baseline. Keep one Nova installation and one current installer in frontend/dist_electron. Increment versions only for updates to this same app. After verifying each replacement release, remove superseded local installer and blockmap files from the output directory. Preserve recovery backups and published release assets.
- The current shortcut targets `%LOCALAPPDATA%\Programs\Nova\Nova.exe`. Verify the installed path before updating. Build updates from source into `frontend\dist_electron`. Check the current packaging configuration against the original before releasing.
- After first-run authentication and permission setup, two clicks activate the background wake layer. Four clicks open the full app. “Hey Nova” opens the compact overlay.
- Only the verified owner may see or access the admin dashboard. Keep it out of the default startup flow.
- Keep Close, Minimize and Maximize/Restore available on all main-window screens, including loading and error states. Preserve accounts, conversation history and recovery backups.
