import type { Metadata } from "next";
import Link from "next/link";
import { CheckCircle2, Clock } from "lucide-react";
import { CHANGELOG_RELEASES } from "@/data/nova-catalog";
import { getReleaseInfo } from "@/lib/release";
import { formatBytes, formatReleaseDate } from "@/lib/format";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Changelog & Release History",
  description: "Track Nova desktop builds, upgrades, security improvements, and verification milestones.",
};

export default async function ChangelogPage() {
  const live = await getReleaseInfo();

  return (
    <div className="mx-auto max-w-5xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">
            Release Timeline
          </span>
          <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-5xl">
            Nova Changelog
          </h1>
        </div>
        <Link href="/download" className="nova-btn-primary rounded-xl px-5 py-2.5 text-sm">
          Download Latest (v{live.version})
        </Link>
      </div>

      <div className="mt-10 space-y-8">
        {CHANGELOG_RELEASES.map((entry, idx) => (
          <article key={entry.version} className="nova-glass rounded-3xl p-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <h2 className="font-display text-2xl font-bold text-white">v{entry.version}</h2>
                <span className="rounded-full border border-cyan-400/35 bg-cyan-400/10 px-3 py-1 font-mono-code text-xs text-cyan-200">
                  {entry.badge}
                </span>
              </div>
              <span className="font-mono-code text-xs text-slate-400">
                {formatReleaseDate(idx === 0 ? live.releaseDate : entry.date)} · {idx === 0 ? formatBytes(live.installerSizeBytes) : entry.sizeLabel}
              </span>
            </div>

            <p className="mt-4 text-sm leading-relaxed text-slate-300">{entry.summary}</p>
            <p className="mt-2 font-mono-code text-xs text-slate-400">
              Installer: {idx === 0 ? live.installerFilename : entry.installer} · SHA-256: {idx === 0 ? live.sha256 : entry.sha256}
            </p>

            <div className="mt-6 grid gap-6 border-t border-white/10 pt-6 md:grid-cols-2">
              <div>
                <h3 className="font-mono-code text-xs uppercase tracking-wider text-emerald-300">Added &amp; Improved</h3>
                <ul className="mt-3 space-y-2 text-xs leading-relaxed text-slate-300">
                  {entry.added.map((item) => (
                    <li key={item} className="flex items-start gap-2">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-300" aria-hidden="true" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="font-mono-code text-xs uppercase tracking-wider text-cyan-300">Verified &amp; Next</h3>
                <ul className="mt-3 space-y-2 text-xs leading-relaxed text-slate-300">
                  {entry.verified.map((item) => (
                    <li key={item} className="flex items-start gap-2">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan-300" aria-hidden="true" />
                      <span>{item}</span>
                    </li>
                  ))}
                  {entry.upcoming.map((item) => (
                    <li key={item} className="flex items-start gap-2 text-slate-400">
                      <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" aria-hidden="true" />
                      <span>Upcoming: {item}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
