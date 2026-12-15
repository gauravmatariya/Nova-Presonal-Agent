import type { Metadata } from "next";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, Download, ExternalLink, ShieldAlert, Terminal } from "lucide-react";
import { getReleaseInfo } from "@/lib/release";
import { SYSTEM_REQUIREMENTS } from "@/data/nova-catalog";
import { CopyButton } from "@/components/CopyButton";
import { formatBytes, formatReleaseDate } from "@/lib/format";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Download Nova for Windows x64",
  description: "Download the verified Windows x64 Nova installer with live GitHub Releases metadata and SHA-256 verification.",
};

export default async function DownloadPage() {
  const release = await getReleaseInfo();
  const online = release.onlineInstaller;
  const hasOnline = Boolean(online?.available && online.downloadUrl);
  const shaCommand = `Get-FileHash ".\\${release.installerFilename}" -Algorithm SHA256`;
  const onlineShaCommand = online ? `Get-FileHash ".\\${online.filename}" -Algorithm SHA256` : "";

  return (
    <div className="mx-auto max-w-6xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <div className="max-w-3xl">
        <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">
          Windows Desktop Installer
        </span>
        <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-5xl">
          Download {release.productName} v{release.version}
        </h1>
        <p className="mt-4 text-base leading-relaxed text-slate-300">
          Upgrades existing Windows installations in place under <code className="font-mono-code text-cyan-200">%LOCALAPPDATA%\Programs\Nova\Nova.exe</code> while preserving all encrypted accounts, history, and wake settings.
        </p>
      </div>

      {/* Primary Download Card */}
      <section className="nova-glass mt-10 rounded-3xl p-7 sm:p-9">
        <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-center">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="rounded-full border border-cyan-400/40 bg-cyan-400/15 px-3 py-1 font-mono-code text-xs font-semibold text-cyan-200">
                {release.tag} · {release.platform}
              </span>
              <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-3 py-1 font-mono-code text-xs text-emerald-300">
                Source: {release.source}
              </span>
            </div>
            <h2 className="mt-4 font-display text-2xl font-bold text-white">
              {release.installerFilename}
            </h2>
            <p className="mt-2 max-w-2xl text-sm text-slate-300">{release.statusMessage}</p>
            <div className="mt-4 flex flex-wrap gap-6 font-mono-code text-xs text-slate-300">
              <span>Size: {formatBytes(release.installerSizeBytes)}</span>
              <span>Installed footprint: {release.installedFootprint}</span>
              <span>Released: {formatReleaseDate(release.releaseDate)}</span>
              <span>Disk required: {release.recommendedFreeSpace}</span>
            </div>
          </div>

          <div className="flex flex-col gap-3 sm:min-w-[270px]">
            {hasOnline && online?.downloadUrl && (
              <a
                href={online.downloadUrl}
                download={online.filename}
                className="nova-btn-primary inline-flex items-center justify-center gap-2.5 rounded-xl px-6 py-4 text-sm font-bold"
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>
                  Download Nova — Online Setup{online.sizeBytes ? ` (${formatBytes(online.sizeBytes)})` : ""}
                </span>
              </a>
            )}
            {release.downloadUrl ? (
              <a
                href={release.downloadUrl}
                download={release.installerFilename}
                className={
                  hasOnline
                    ? "inline-flex items-center justify-center gap-2 rounded-xl border border-cyan-400/35 bg-cyan-400/10 px-5 py-3 text-xs font-semibold text-cyan-200 transition hover:border-cyan-300/60"
                    : "nova-btn-primary inline-flex items-center justify-center gap-2.5 rounded-xl px-6 py-4 text-sm font-bold"
                }
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>Download Full Offline Installer ({formatBytes(release.installerSizeBytes)})</span>
              </a>
            ) : (
              <a
                href={release.releasesPageUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="nova-btn-primary inline-flex items-center justify-center gap-2.5 rounded-xl px-6 py-4 text-sm font-bold"
              >
                <ExternalLink className="h-4 w-4" aria-hidden="true" />
                <span>View GitHub Releases</span>
              </a>
            )}
            {hasOnline && (
              <p className="text-[11px] leading-relaxed text-slate-400">
                Online Setup verifies and downloads the {formatBytes(release.installerSizeBytes)} offline installer during setup.
              </p>
            )}
            {release.source === "github-releases" ? (
              <a
                href={release.releasesPageUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/5 px-4 py-2.5 text-xs font-medium text-slate-200 transition hover:border-cyan-300/40"
              >
                <span>Release Artifacts ({release.githubRepo})</span>
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
            ) : (
              <Link
                href="/changelog"
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/5 px-4 py-2.5 text-xs font-medium text-slate-200 transition hover:border-cyan-300/40"
              >
                <span>Release Notes &amp; Checksums (v{release.version})</span>
              </Link>
            )}
          </div>
        </div>

        {/* Checksum Verification */}
        <div className="mt-8 rounded-2xl border border-cyan-400/20 bg-[#040a17]/90 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 font-mono-code text-xs font-semibold text-cyan-300">
              <Terminal className="h-4 w-4" aria-hidden="true" />
              <span>SHA-256 Checksum — Full Offline Installer ({release.installerFilename})</span>
            </div>
            <CopyButton text={release.sha256} label="Copy SHA-256" />
          </div>
          <p className="mt-3 break-all font-mono-code text-xs text-slate-200">{release.sha256}</p>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-3">
            <code className="font-mono-code text-xs text-slate-400">{shaCommand}</code>
            <CopyButton text={shaCommand} label="Copy PowerShell Check" />
          </div>
          {hasOnline && online?.sha256 && (
            <div className="mt-4 border-t border-white/10 pt-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="font-mono-code text-xs font-semibold text-emerald-300">
                  SHA-256 Checksum — Online Setup ({online.filename})
                </span>
                <CopyButton text={online.sha256} label="Copy Online SHA-256" />
              </div>
              <p className="mt-2 break-all font-mono-code text-xs text-slate-200">{online.sha256}</p>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
                <code className="font-mono-code text-xs text-slate-400">{onlineShaCommand}</code>
                <CopyButton text={onlineShaCommand} label="Copy Online Check" />
              </div>
            </div>
          )}
        </div>

        {!release.codeSigned && (
          <div className="mt-6 flex items-start gap-3 rounded-2xl border border-amber-400/30 bg-amber-400/10 p-4 text-xs leading-relaxed text-amber-100">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
            <div>
              <strong className="font-semibold text-amber-200">Unsigned Preview Notice (Windows SmartScreen):</strong>{" "}
              This installer does not have a Windows publisher signature. Check its SHA-256 against the value above. If the values differ, do not run it.
            </div>
          </div>
        )}
      </section>

      <section className="nova-glass mt-8 rounded-2xl p-6">
        <h2 className="font-display text-lg font-semibold text-white">Set up voice and desktop tasks</h2>
        <ol className="mt-4 list-decimal space-y-2 pl-5 text-sm leading-6 text-slate-300">
          <li>Exit Nova from the tray before updating. Install over the existing copy and sign in on this PC.</li>
          <li>In Account → Permissions, enable Microphone and Background mode for voice. For desktop tasks, review Files and folders, Screen access and Desktop control. Save your choices.</li>
          <li>Allow microphone access for desktop apps in Windows. Minimize Nova, then say “Hey Nova”. The full window pauses background wake detection.</li>
          <li>Type “battery status” to test the local service. In version 1.0.4 or later, use Account → System → Device check to reconnect and check cloud availability.</li>
        </ol>
        <p className="mt-4 text-sm leading-6 text-slate-400">Wake detection, voice models and profile storage run on this PC. Cloud AI uses an internet connection and sends relevant prompts and context to Nova’s gateway and AI providers. No personal API key is required.</p>
      </section>

      {/* System Requirements */}
      <section className="mt-12 grid gap-6 md:grid-cols-2">
        {SYSTEM_REQUIREMENTS.map((group) => (
          <div key={group.tier} className="nova-glass rounded-2xl p-6">
            <h2 className="font-display text-lg font-semibold text-white">{group.tier}</h2>
            <dl className="mt-4 space-y-3 text-sm">
              {group.specs.map((spec) => (
                <div key={spec.label} className="border-t border-white/10 pt-3">
                  <dt className="font-mono-code text-xs text-cyan-300">{spec.label}</dt>
                  <dd className="mt-1 text-slate-200">{spec.value}</dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </section>

      {/* Release Notes & Pending Items */}
      <section className="mt-12 grid gap-6 md:grid-cols-2">
        <div className="nova-glass rounded-2xl p-6">
          <h2 className="font-display text-lg font-semibold text-white">What&apos;s Included</h2>
          <ul className="mt-4 space-y-2.5 text-sm text-slate-300">
            {release.releaseNotes.map((note) => (
              <li key={note} className="flex items-start gap-2.5">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-300" aria-hidden="true" />
                <span>{note}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="nova-glass rounded-2xl p-6">
          <h2 className="font-display text-lg font-semibold text-white">Pre-Launch Checklist</h2>
          <ul className="mt-4 space-y-2.5 text-sm text-slate-300">
            {release.pendingPublicLaunch.map((pending) => (
              <li key={pending} className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
                <span>{pending}</span>
              </li>
            ))}
          </ul>
          <div className="mt-6 border-t border-white/10 pt-4 text-xs text-slate-400">
            Need help upgrading? Check <Link href="/support" className="text-cyan-300 hover:underline">Support &amp; FAQ</Link>.
          </div>
        </div>
      </section>
    </div>
  );
}
