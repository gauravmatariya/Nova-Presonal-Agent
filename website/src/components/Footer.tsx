import Link from "next/link";
import manifest from "@/data/release-manifest.json";

export function Footer() {
  const repoUrl = `https://github.com/${manifest.githubRepo}`;

  return (
    <footer className="border-t border-cyan-400/15 bg-[#02050f]/95">
      <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
        <div className="grid gap-10 md:grid-cols-4">
          <div className="md:col-span-2">
            <div className="flex items-center gap-3">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-400/35 bg-cyan-500/10">
                <span className="h-3 w-3 rounded-full bg-gradient-to-tr from-[#00e5ff] via-[#8b5cf6] to-[#10ffaa]" />
              </span>
              <span className="font-display text-base font-bold tracking-[0.18em] text-[#eef6ff]">
                NOVA AI
              </span>
              <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 font-mono-code text-[11px] text-emerald-300">
                v{manifest.version} Preview
              </span>
            </div>
            <p className="mt-4 max-w-md text-sm leading-relaxed text-slate-400">
              Nova AI is a local-first personal desktop companion for Windows featuring “Hey Nova”
              offline wake detection, conversational Hinglish &amp; English Live mode, permission-gated
              desktop automation, and a 17-agent specialist orchestrator.
            </p>
            <p className="mt-3 font-mono-code text-xs text-slate-500">
              Local preview build • Unsigned installer • Cloud sync &amp; code signing are marked Preview/Upcoming.
            </p>
          </div>

          <div>
            <h2 className="font-display text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
              Product
            </h2>
            <ul className="mt-4 space-y-2.5 text-sm text-slate-300">
              <li>
                <Link href="/features" className="transition hover:text-cyan-300">
                  Features &amp; Agents
                </Link>
              </li>
              <li>
                <Link href="/download" className="transition hover:text-cyan-300">
                  Download Windows x64
                </Link>
              </li>
              <li>
                <Link href="/changelog" className="transition hover:text-cyan-300">
                  Release notes
                </Link>
              </li>
              <li>
                <Link href="/signin" className="transition hover:text-cyan-300">
                  Account Portal Preview
                </Link>
              </li>
            </ul>
          </div>

          <div>
            <h2 className="font-display text-xs font-semibold uppercase tracking-[0.16em] text-violet-300">
              Trust &amp; Help
            </h2>
            <ul className="mt-4 space-y-2.5 text-sm text-slate-300">
              <li>
                <Link href="/support" className="transition hover:text-cyan-300">
                  Support &amp; FAQ
                </Link>
              </li>
              <li>
                <Link href="/privacy" className="transition hover:text-cyan-300">
                  Privacy Policy
                </Link>
              </li>
              <li>
                <Link href="/terms" className="transition hover:text-cyan-300">
                  Terms of Service
                </Link>
              </li>
              <li>
                <Link href="/download" className="transition hover:text-cyan-300">
                  SHA-256 Verification
                </Link>
              </li>
            </ul>
          </div>
        </div>

        <div className="mt-10 flex flex-col items-start justify-between gap-4 border-t border-white/10 pt-6 text-xs text-slate-500 sm:flex-row sm:items-center">
          <p>
            © 2026 Nova AI Project. Built for Windows x64 in-place desktop upgrades.
          </p>
          <div className="flex flex-wrap items-center gap-4">
            <Link href="/privacy" className="hover:text-slate-300">
              Privacy Policy
            </Link>
            <Link href="/terms" className="hover:text-slate-300">
              Terms of Service
            </Link>
            <Link href="/support" className="hover:text-slate-300">
              Support
            </Link>
            <a
              href={repoUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-slate-300"
            >
              Source Repository
            </a>
          </div>
        </div>
      </div>
    </footer>
  );
}
