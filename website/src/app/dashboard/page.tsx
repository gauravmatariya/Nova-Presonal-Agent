import type { Metadata } from "next";
import Link from "next/link";
import { Lock, ShieldCheck } from "lucide-react";

export const metadata: Metadata = {
  title: "Owner Dashboard",
  description: "Restricted owner-only telemetry and release governance gate.",
};

export default function DashboardPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <div className="nova-glass rounded-3xl p-8 sm:p-10">
        <div className="inline-flex items-center gap-2 rounded-full border border-violet-400/35 bg-violet-500/10 px-3 py-1 font-mono-code text-xs text-violet-200">
          <Lock className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Owner Authorization Required</span>
        </div>

        <h1 className="mt-5 font-display text-3xl font-bold text-white">
          Private Owner Governance Gate
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-relaxed text-slate-300">
          Aggregate installation metrics, DAU/WAU/MAU telemetry, crash analytics, and release management are strictly
          isolated behind server-verified owner tokens (<code className="font-mono-code text-cyan-200">role = &apos;owner&apos;</code>) and PostgreSQL Row Level Security.
        </p>

        <div className="mt-8 rounded-2xl border border-emerald-400/25 bg-emerald-400/5 p-5 text-sm text-slate-200">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-300" aria-hidden="true" />
            <div>
              <strong className="text-white">Privacy Guarantee:</strong> Even for verified owner accounts, user chat logs, personal memories, local credentials, and files are never accessible from administrative dashboards.
            </div>
          </div>
        </div>

        <div className="mt-8 flex flex-wrap gap-4">
          <Link href="/signin" className="nova-btn-primary rounded-xl px-5 py-3 text-sm font-bold">
            Authenticate Owner Session
          </Link>
          <Link
            href="/"
            className="rounded-xl border border-white/15 bg-white/5 px-5 py-3 text-sm font-semibold text-slate-200 hover:bg-white/10"
          >
            Back to Home
          </Link>
        </div>
      </div>
    </div>
  );
}
