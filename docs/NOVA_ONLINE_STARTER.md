# Optional Nova online setup

The online starter is a small Windows downloader for the existing Nova installer.
Its **initial download** must be below 100,000,000 bytes. The full version-specific
offline installer is a second download at setup time, including Electron, the
backend and local assets. Both downloads count toward bandwidth use. An offline
user can copy the full installer to their PC and install directly.

The starter asks before downloading, runs with user rights and writes only to its
private temporary directory. It checks the exact byte count and SHA-512 pinned
from the verified release metadata before launching setup. Cancellation, download
failure and verification failure leave the existing installation alone. The
normal installer manages app identity, shortcuts, data and upgrades.

## Upgrading from Nova 1.0.5

Use this fallback only once the newer release is public. Version 1.0.5 checks
after startup and installs verified updates on full exit. It does not have the
new restart prompt.

1. Save work and let active tasks finish. In Nova, open **Settings → System**
   and select **Check for updates**. Leave Nova running until the download
   completes. Use **Exit Nova** from the system tray, then reopen Nova using
   the same shortcut after setup finishes.
2. Check the installed version in Nova's System tab. A downloaded file or a
   closed window alone does not confirm an upgrade.
3. If the version did not change, exit Nova from the tray and use the
   [official release page](https://github.com/gauravmatariya/nova-releases/releases/latest).
   Download **Nova-Setup-<version>.exe** for the published release. Compare
   its SHA-256 with the release notes before opening it. Stop if the digest
   differs. The full installer also works when the small starter cannot
   reach GitHub from the target PC.
4. Run setup as the same Windows user. Keep the existing Nova folder and
   shortcut. Leave the existing app, account files and history in place.
   If setup asks for a different location or reports files in use, cancel,
   restart Windows, and retry using the same account and folder.
5. Reopen Nova. Check the version again, confirm your chats are present and
   test the wake overlay. If the version is unchanged, record the version,
   setup error and available disk space for support. Do not share credentials.

## Verification before release

Keep the release staged until an isolated Windows upgrade has confirmed the
old app exits, the same shortcut launches the new version, and accounts,
history and wake functionality survive. Check a tray-only session, an active
task, a cancelled download, a network interruption, corrupt bytes and a
failed installer launch. Confirm only one Nova entry remains in Installed Apps.
Preprocessing checks the setup script without running it. A previously staged
installer cannot validate a subsequent source change.

## Release workflow

Run from `frontend` on the Windows release machine. Leave the existing
Ed25519 signing identity in place. The existing offline-only workflow still
works without these optional steps.

1. Build and test the regular offline release with `npm run electron:build`.
2. Run `node --test tests/online_starter.test.cjs`. For a read-only check of
   the signed installer and NSIS preprocessing, run
   `node scripts/online-starter.cjs --preprocess`.
3. Run `npm run electron:online` to compile the optional downloader. Both
   `Nova-Online-<version>.exe` and `Nova-Online-<version>.json` are staged in
   `scratch/ship/online/v<version>/` at the repository root. The offline setup,
   blockmap and update feed in `frontend/dist_electron/` stay unchanged.
4. Run `node scripts/online-starter.cjs --verify` to check both binaries,
   sizes, digests and signed manifests. Before release, check cancellation and
   offline behavior on a disposable Windows test machine. Test the complete
   download against the versioned public URL once available. Confirm only the
   existing per-user Nova installation and shortcut remain after upgrading.
5. When approved for publication, use
   `python scripts/publish-windows.py --publish --online` to upload both
   starter artifacts and the three offline assets in one draft. The publisher
   checks all uploaded digests before publishing and refuses to replace an
   existing public version. Omit `--online` for an offline-only release.

The signed online manifest uses a separate signing context from the update
feed. This prevents substituting a starter for an auto-update. It is a detached
Ed25519 signature, separate from Windows Authenticode. Windows may display
publisher or reputation warnings. Distribute the starter only from the official
release URL. Keep the full offline installer available as a fallback.
