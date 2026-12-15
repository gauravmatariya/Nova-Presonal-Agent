import type { Metadata } from "next";
import Link from "next/link";
import { CheckCircle2, Cpu, ShieldCheck } from "lucide-react";
import { CORE_FEATURES, SPECIALIST_AGENTS } from "@/data/nova-catalog";

export const metadata: Metadata = {
  title: "Features & 17 Agents",
  description: "Explore Nova voice wake, natural Hinglish Live mode, memory manager, permission gates, and 17 specialist agents.",
};

export default function FeaturesPage() {
  return (
    <div className="mx-auto max-w-7xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <div className="max-w-3xl">
        <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">
          Platform Architecture
        </span>
        <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-5xl">
          Capabilities &amp; Specialist Orchestration
        </h1>
        <p className="mt-4 text-base leading-relaxed text-slate-300">
          Nova coordinates speech recognition, persistent conversation and project memory, permission-controlled
          desktop automation, and a LangGraph-backed 17-agent worker registry.
        </p>
      </div>

      <section className="mt-12 grid gap-6 md:grid-cols-2">
        {CORE_FEATURES.map((item) => (
          <article key={item.id} className="nova-glass rounded-2xl p-6">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono-code text-xs uppercase tracking-wider text-cyan-300">{item.tag}</span>
              <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 font-mono-code text-[10px] uppercase text-emerald-300">
                {item.status}
              </span>
            </div>
            <h2 className="mt-3 text-xl font-semibold text-white">{item.title}</h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-300">{item.summary}</p>
            <ul className="mt-4 space-y-2 border-t border-white/10 pt-4 text-xs text-slate-300">
              {item.highlights.map((hl) => (
                <li key={hl} className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-300" aria-hidden="true" />
                  <span>{hl}</span>
                </li>
              ))}
            </ul>
          </article>
        ))}
      </section>

      <section className="mt-16">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-violet-300">
              Multi-Agent Supervisor
            </span>
            <h2 className="mt-2 font-display text-2xl font-bold text-white sm:text-3xl">
              17 Registered Specialist Agents
            </h2>
          </div>
          <div className="inline-flex items-center gap-2 rounded-xl border border-cyan-400/20 bg-cyan-400/10 px-4 py-2 font-mono-code text-xs text-cyan-200">
            <Cpu className="h-4 w-4" aria-hidden="true" />
            <span>Supervised via LangGraph + NovaOrchestrator</span>
          </div>
        </div>

        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {SPECIALIST_AGENTS.map((agent) => (
            <div key={agent.id} className="nova-glass rounded-xl p-5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono-code text-[11px] text-cyan-300">{agent.id}</span>
                <span className="rounded bg-white/5 px-2 py-0.5 font-mono-code text-[10px] text-slate-300">
                  {agent.domain}
                </span>
              </div>
              <h3 className="mt-2 text-base font-semibold text-white">{agent.name}</h3>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-300">{agent.role}</p>
            </div>
          ))}
        </div>

        <div className="nova-glass mt-10 flex flex-wrap items-center justify-between gap-4 rounded-2xl p-6">
          <div className="flex items-center gap-3 text-sm text-slate-200">
            <ShieldCheck className="h-5 w-5 text-emerald-300" aria-hidden="true" />
            <span>Granular permission enforcement ensures file, screen, and desktop actions stay locked until authorized.</span>
          </div>
          <Link href="/download" className="nova-btn-primary rounded-xl px-5 py-2.5 text-sm">
            Get Nova for Windows
          </Link>
        </div>
      </section>
    </div>
  );
}
