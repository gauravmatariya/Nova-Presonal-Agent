import Link from "next/link";
import { ArrowRight, Download, Lock, Mic, ShieldCheck, Sparkles, Cpu } from "lucide-react";
import { NovaOrbInteractive } from "@/components/NovaOrbInteractive";
import { InteractiveShowcase } from "@/components/InteractiveShowcase";
import { CORE_FEATURES, HOW_IT_WORKS_STEPS } from "@/data/nova-catalog";
import { getReleaseInfo } from "@/lib/release";
import { formatBytes } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const release = await getReleaseInfo();

  return (
    <div className="mx-auto max-w-7xl px-4 pb-20 pt-10 sm:px-6 lg:px-8">
      {/* Hero */}
      <section className="grid items-center gap-12 py-8 lg:grid-cols-12">
        <div className="lg:col-span-6">
          <div className="inline-flex items-center gap-2 rounded-full border border-cyan-400/30 bg-cyan-400/10 px-3.5 py-1.5 font-mono-code text-xs text-cyan-300">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>v{release.version} · Windows 10/11 (x64) · {release.channel}</span>
          </div>

          <h1 className="mt-6 font-display text-4xl font-bold tracking-tight text-white sm:text-5xl lg:text-6xl">
            Your Personal{" "}
            <span className="nova-gradient-text">Voice &amp; Agent</span>{" "}
            OS for Windows
          </h1>

          <p className="mt-5 max-w-xl text-base leading-relaxed text-slate-300 sm:text-lg">
            Say &ldquo;Hey Nova&rdquo; in natural Hinglish or English to launch an intelligent voice companion,
            remember projects across days, research privately in the background, and coordinate 17
            specialized desktop agents under strict permission locks.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-4">
            <Link
              href="/download"
              className="nova-btn-primary inline-flex items-center gap-2.5 rounded-xl px-6 py-3.5 text-sm sm:text-base"
            >
              <Download className="h-4 w-4" aria-hidden="true" />
              <span>Download {release.productName} v{release.version}</span>
            </Link>
            <Link
              href="/#how-it-works"
              className="inline-flex items-center gap-2 rounded-xl border border-cyan-400/25 bg-white/5 px-5 py-3.5 text-sm font-semibold text-slate-100 transition hover:border-cyan-300/50 hover:bg-white/10"
            >
              <span>How Activation Works</span>
              <ArrowRight className="h-4 w-4 text-cyan-300" aria-hidden="true" />
            </Link>
          </div>

          <div className="mt-8 grid grid-cols-3 gap-4 border-t border-white/10 pt-6 text-xs text-slate-400">
            <div>
              <div className="font-mono-code text-cyan-300">2-Click / Hey Nova</div>
              <div className="mt-1">Quiet background wake layer</div>
            </div>
            <div>
              <div className="font-mono-code text-emerald-300">4-Click / Ctrl+Shift+N</div>
              <div className="mt-1">Full chat workspace &amp; history</div>
            </div>
            <div>
              <div className="font-mono-code text-violet-300">{formatBytes(release.installerSizeBytes)}</div>
              <div className="mt-1">Offline Vosk + Kokoro included</div>
            </div>
          </div>
        </div>

        <div className="lg:col-span-6">
          <NovaOrbInteractive />
        </div>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="mt-16 scroll-mt-24">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">
              Activation Architecture
            </span>
            <h2 className="mt-2 font-display text-2xl font-bold text-white sm:text-3xl">
              From Quiet Wake Layer to 17-Agent Execution
            </h2>
          </div>
          <Link href="/features" className="inline-flex items-center gap-1.5 text-sm font-semibold text-cyan-300 hover:text-cyan-200">
            <span>Inspect all 17 agents</span>
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>

        <div className="mt-8 grid gap-5 md:grid-cols-2 lg:grid-cols-4">
          {HOW_IT_WORKS_STEPS.map((step) => (
            <article key={step.badge} className="nova-glass nova-glass-hover rounded-2xl p-6">
              <div className="flex items-center justify-between">
                <span className="font-display text-2xl font-bold text-cyan-300">{step.badge}</span>
                <span className="rounded-full border border-violet-400/30 bg-violet-500/10 px-2.5 py-0.5 font-mono-code text-[11px] text-violet-200">
                  {step.trigger}
                </span>
              </div>
              <h3 className="mt-4 text-lg font-semibold text-white">{step.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-slate-300">{step.description}</p>
              <p className="mt-3 border-t border-white/10 pt-3 font-mono-code text-xs text-slate-400">
                {step.detail}
              </p>
            </article>
          ))}
        </div>
      </section>

      {/* Interactive Surface Preview */}
      <section className="mt-20">
        <InteractiveShowcase />
      </section>

      {/* Core Features Highlight */}
      <section className="mt-20">
        <div className="max-w-2xl">
          <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-emerald-300">
            Core Capabilities
          </span>
          <h2 className="mt-2 font-display text-2xl font-bold text-white sm:text-3xl">
            Designed for Real Hinglish Voice, Memory &amp; Privacy
          </h2>
        </div>

        <div className="mt-8 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {CORE_FEATURES.slice(0, 6).map((item) => (
            <div key={item.id} className="nova-glass nova-glass-hover rounded-2xl p-6">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono-code text-xs uppercase tracking-wider text-cyan-300">
                  {item.tag}
                </span>
                <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 font-mono-code text-[10px] uppercase text-emerald-300">
                  {item.status}
                </span>
              </div>
              <h3 className="mt-3 text-lg font-semibold text-white">{item.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-slate-300">{item.summary}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Security & Architecture Pillars */}
      <section className="nova-glass mt-20 rounded-3xl p-8 sm:p-10">
        <div className="grid gap-8 lg:grid-cols-3">
          <div className="flex gap-4">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-cyan-400/30 bg-cyan-400/10 text-cyan-300">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h3 className="font-semibold text-white">DPAPI + Per-Profile Isolation</h3>
              <p className="mt-1 text-sm text-slate-300">
                History, provider secrets, vector memory, and bookmarks stay separated per Windows Nova account under encrypted DPAPI storage.
              </p>
            </div>
          </div>
          <div className="flex gap-4">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-violet-400/30 bg-violet-500/10 text-violet-300">
              <Mic className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h3 className="font-semibold text-white">Offline Wake &amp; Kokoro Female Voice</h3>
              <p className="mt-1 text-sm text-slate-300">
                Runs offline Vosk wake word recognition and local Kokoro neural TTS with hardware barge-in and AEC protection.
              </p>
            </div>
          </div>
          <div className="flex gap-4">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-emerald-400/30 bg-emerald-400/10 text-emerald-300">
              <Cpu className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h3 className="font-semibold text-white">Eco, Balanced &amp; Performance Modes</h3>
              <p className="mt-1 text-sm text-slate-300">
                Pauses background animation loops when minimized and adapts polling, warm models, and FPS to your hardware profile.
              </p>
            </div>
          </div>
        </div>
        <div className="mt-8 flex flex-wrap items-center justify-between gap-4 border-t border-white/10 pt-6">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Lock className="h-4 w-4 text-cyan-300" aria-hidden="true" />
            <span>No bundled provider API keys • Session-token authenticated sidecar</span>
          </div>
          <Link href="/download" className="text-sm font-semibold text-cyan-300 hover:text-cyan-200">
            Inspect SHA-256 &amp; System Requirements →
          </Link>
        </div>
      </section>
    </div>
  );
}
