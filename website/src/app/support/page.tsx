import type { Metadata } from "next";
import Link from "next/link";
import { FaqAccordion } from "@/components/FaqAccordion";
import { FAQ_ITEMS } from "@/data/nova-catalog";
import { LifeBuoy, Terminal } from "lucide-react";

export const metadata: Metadata = {
  title: "Support & FAQ",
  description: "Installation help, Hinglish voice wake troubleshooting, privacy storage explanations, and recovery guides.",
};

export default function SupportPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <div className="max-w-3xl">
        <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">
          Help &amp; Diagnostics
        </span>
        <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-5xl">
          Support &amp; Troubleshooting
        </h1>
        <p className="mt-4 text-base leading-relaxed text-slate-300">
          Guides for Windows x64 in-place upgrades, two-click &amp; four-click activation, offline wake troubleshooting, and encrypted conversation recovery.
        </p>
      </div>

      <section className="mt-10">
        <FaqAccordion items={FAQ_ITEMS} showFilters />
      </section>

      <section className="nova-glass mt-12 grid gap-6 rounded-3xl p-7 md:grid-cols-2">
        <div>
          <div className="flex items-center gap-2 font-mono-code text-xs uppercase tracking-wider text-cyan-300">
            <Terminal className="h-4 w-4" aria-hidden="true" />
            <span>Quick Recovery Shortcuts</span>
          </div>
          <ul className="mt-4 space-y-2.5 text-sm text-slate-300">
            <li><strong className="text-white">2 Clicks:</strong> Activates background &ldquo;Hey Nova&rdquo; wake layer.</li>
            <li><strong className="text-white">4 Clicks (&le;550 ms):</strong> Opens full Nova workspace &amp; history.</li>
            <li><strong className="text-white">Ctrl+Shift+N:</strong> Show or hide the main Nova window.</li>
            <li><strong className="text-white">Ctrl+Shift+V:</strong> Toggle Live continuous voice interaction.</li>
          </ul>
        </div>
        <div>
          <div className="flex items-center gap-2 font-mono-code text-xs uppercase tracking-wider text-violet-300">
            <LifeBuoy className="h-4 w-4" aria-hidden="true" />
            <span>Download &amp; Checksum Help</span>
          </div>
          <p className="mt-4 text-sm leading-relaxed text-slate-300">
            Always verify the installer SHA-256 checksum on the Download page before installing preview releases.
            If chat history ever shows a storage mismatch after a profile move, click <strong>Recover from Local Database</strong> right inside Nova&apos;s recovery panel — your SQLite database is never overwritten.
          </p>
          <div className="mt-4">
            <Link href="/download" className="text-sm font-semibold text-cyan-300 hover:underline">
              Go to Download &amp; SHA-256 Verification →
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
