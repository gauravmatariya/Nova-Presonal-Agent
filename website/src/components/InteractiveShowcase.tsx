"use client";

import { useState } from "react";
import {
  Bot,
  CheckCircle2,
  ExternalLink,
  KeyRound,
  Maximize2,
  Minus,
  Search,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";

type SurfaceTab = "wake" | "research" | "workspace" | "account";

const SURFACES: Array<{
  id: SurfaceTab;
  label: string;
  subtitle: string;
}> = [
  {
    id: "wake",
    label: "Compact Wake Overlay",
    subtitle: "Summoned by “Hey Nova” or 2 clicks on desktop shortcut",
  },
  {
    id: "research",
    label: "Research Reader",
    subtitle: "Expands inline with synthesized findings and publisher links",
  },
  {
    id: "workspace",
    label: "Main Workspace",
    subtitle: "Full window via 4 clicks (<550 ms) or Ctrl+Shift+N",
  },
  {
    id: "account",
    label: "Local Account & Permissions",
    subtitle: "Per-profile isolation & 7 explicit Windows device toggles",
  },
];

export function InteractiveShowcase() {
  const [tab, setTab] = useState<SurfaceTab>("wake");

  return (
    <div className="nova-glass rounded-3xl p-5 sm:p-8">
      <div className="flex flex-wrap gap-2 border-b border-white/10 pb-5" role="tablist">
        {SURFACES.map((surface) => {
          const active = surface.id === tab;
          return (
            <button
              key={surface.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(surface.id)}
              className={`rounded-xl px-4 py-2 text-left transition ${
                active
                  ? "border border-cyan-400/50 bg-cyan-400/15 text-white shadow-[0_0_20px_rgba(0,229,255,0.12)]"
                  : "border border-white/10 bg-white/[0.03] text-slate-300 hover:border-white/25 hover:text-white"
              }`}
            >
              <span className="block text-xs font-semibold sm:text-sm">{surface.label}</span>
              <span className="mt-0.5 hidden text-[11px] text-slate-400 md:block">
                {surface.subtitle}
              </span>
            </button>
          );
        })}
      </div>

      <div className="mt-6 rounded-2xl border border-cyan-400/15 bg-[#020612] p-5 sm:p-7">
        {tab === "wake" && (
          <div className="mx-auto max-w-xl">
            <div className="mb-5 flex items-center justify-between text-xs text-slate-400">
              <span className="font-mono-code uppercase tracking-wider text-emerald-300">
                Surface: wake_overlay.html
              </span>
              <span>Floating Bottom Anchor • Non-intrusive</span>
            </div>
            <div className="mx-auto flex flex-col items-center">
              <div className="relative -mb-3 flex h-24 w-44 items-center justify-center">
                <div className="h-20 w-20 rounded-full border border-cyan-400/50 bg-[radial-gradient(circle_at_35%_30%,rgba(0,229,255,0.55),rgba(139,92,246,0.35),#030712_75%)] shadow-[0_0_40px_rgba(0,229,255,0.45)]" />
                <div className="pointer-events-none absolute h-8 w-44 -rotate-12 rounded-full border border-cyan-300/45 shadow-[0_0_16px_rgba(0,229,255,0.35)]" />
              </div>

              <div className="w-full max-w-md rounded-2xl border border-cyan-400/35 bg-[#081229]/95 p-3.5 shadow-[0_20px_50px_rgba(0,0,0,0.65)]">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <Sparkles className="h-4 w-4 text-cyan-300" aria-hidden="true" />
                    <span className="font-mono-code text-[11px] font-semibold tracking-[0.14em] text-emerald-300">
                      LIVE • HINGLISH READY
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 font-mono-code text-[10px]">
                    <span className="rounded border border-emerald-400/50 bg-emerald-400/15 px-2 py-1 text-emerald-200">
                      Live
                    </span>
                    <span className="rounded border border-white/15 bg-white/5 px-2 py-1 text-slate-300">
                      Pause
                    </span>
                    <span className="rounded border border-white/15 bg-white/5 px-2 py-1 text-slate-300">
                      ×
                    </span>
                  </div>
                </div>
                <p className="mt-2.5 text-sm font-medium text-[#eef6ff]">
                  “Tell me about local CLIP photo search — aur Goa photos dikhao”
                </p>
                <div className="mt-2.5 h-0.5 w-full overflow-hidden rounded-full bg-white/10">
                  <div className="h-full w-2/3 bg-gradient-to-r from-cyan-400 via-violet-400 to-emerald-400" />
                </div>
              </div>
            </div>
          </div>
        )}

        {tab === "research" && (
          <div className="mx-auto max-w-2xl">
            <div className="mb-4 flex items-center justify-between text-xs text-slate-400">
              <span className="font-mono-code uppercase tracking-wider text-violet-300">
                Surface: #research-reader
              </span>
              <span>Trigger: “Sources dikhao” • Zero paid API needed</span>
            </div>
            <div className="rounded-2xl border border-violet-400/30 bg-[#091228] p-5">
              <div className="flex items-center gap-2 text-xs font-medium text-cyan-300">
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
                <span>RESEARCH SYNTHESIS</span>
              </div>
              <h3 className="mt-2 text-xl font-semibold text-[#eef6ff]">
                Local CLIP Photo Search &amp; Search Backends
              </h3>
              <p className="mt-2 text-sm leading-relaxed text-slate-300">
                Nova indexes allowed folders listed in{" "}
                <code className="font-mono-code text-cyan-200">%LOCALAPPDATA%\Nova\search-folders.txt</code>{" "}
                using quantized CLIP ViT-B/32 ONNX weights on CPU, while web synthesis supports
                DuckDuckGo/Bing fallback or your local SearXNG loopback instance.
              </p>

              <div className="mt-4 border-t border-white/10 pt-3">
                <p className="font-mono-code text-[11px] uppercase tracking-wider text-slate-400">
                  Publisher Citations
                </p>
                <div className="mt-2 space-y-2">
                  {[
                    { host: "docs.searxng.org", title: "SearXNG JSON Search API Documentation" },
                    { host: "huggingface.co", title: "Xenova/clip-vit-base-patch32 ONNX Weights" },
                  ].map((src) => (
                    <div
                      key={src.host}
                      className="flex items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5"
                    >
                      <div>
                        <span className="block font-mono-code text-[11px] text-cyan-300">
                          {src.host}
                        </span>
                        <span className="text-xs font-medium text-slate-200">{src.title}</span>
                      </div>
                      <span className="inline-flex items-center gap-1 rounded-lg border border-cyan-400/30 bg-cyan-400/10 px-2.5 py-1 font-mono-code text-[11px] text-cyan-200">
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        Copy link
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {tab === "workspace" && (
          <div className="mx-auto max-w-3xl overflow-hidden rounded-2xl border border-cyan-400/25 bg-[#050c1f]">
            {/* Window Titlebar preserving Close, Minimize, Maximize/Restore */}
            <div className="flex items-center justify-between border-b border-white/10 bg-[#030816] px-4 py-2.5">
              <div className="flex items-center gap-2.5">
                <span className="h-2.5 w-2.5 rounded-full bg-cyan-400 shadow-[0_0_8px_#00e5ff]" />
                <span className="font-display text-xs tracking-[0.14em] text-[#eef6ff]">
                  NOVA • WORKSPACE
                </span>
                <span className="rounded bg-white/5 px-2 py-0.5 font-mono-code text-[10px] text-slate-400">
                  Ctrl+Shift+N
                </span>
              </div>
              <div className="flex items-center gap-2 text-slate-400" aria-label="Window controls preview">
                <span className="inline-flex h-6 w-6 items-center justify-center rounded border border-white/10">
                  <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                <span className="inline-flex h-6 w-6 items-center justify-center rounded border border-white/10">
                  <Maximize2 className="h-3 w-3" aria-hidden="true" />
                </span>
                <span className="inline-flex h-6 w-6 items-center justify-center rounded border border-rose-400/30 text-rose-300">
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
              </div>
            </div>

            <div className="grid gap-4 p-4 sm:grid-cols-3">
              <div className="rounded-xl border border-white/10 bg-white/[0.02] p-3">
                <p className="font-mono-code text-[11px] uppercase tracking-wider text-cyan-300">
                  Chats (Local Profile)
                </p>
                <div className="mt-2.5 space-y-1.5 text-xs">
                  <div className="rounded-lg border border-cyan-400/30 bg-cyan-400/10 px-2.5 py-2 text-cyan-100">
                    Pinned • Project Refactor Checklist
                  </div>
                  <div className="rounded-lg bg-white/[0.03] px-2.5 py-2 text-slate-300">
                    Goa Photos &amp; OCR Receipts
                  </div>
                  <div className="rounded-lg bg-white/[0.03] px-2.5 py-2 text-slate-400">
                    SearXNG Research Notes
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-white/10 bg-white/[0.02] p-3 sm:col-span-2">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-violet-300">
                    <Bot className="h-4 w-4" aria-hidden="true" />
                    Master Orchestrator → 17-Agent Registry
                  </span>
                  <span className="font-mono-code text-[10px] text-emerald-300">
                    VERIFIED HANDOFF
                  </span>
                </div>
                <div className="mt-3 space-y-2 text-xs text-slate-300">
                  <div className="rounded-lg border border-white/10 bg-[#07122b] p-2.5">
                    <span className="font-mono-code text-cyan-300">1. prompt_creator_agent</span>
                    <p className="mt-1 text-slate-400">
                      Scoped AssignmentPacket with required resources and LOW risk tier.
                    </p>
                  </div>
                  <div className="rounded-lg border border-white/10 bg-[#07122b] p-2.5">
                    <span className="font-mono-code text-emerald-300">2. developer_agent + testing_qa_agent</span>
                    <p className="mt-1 text-slate-400">
                      Executed patch inside isolated worker SQLite context; verified checks.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {tab === "account" && (
          <div className="mx-auto grid max-w-3xl gap-5 sm:grid-cols-2">
            <div className="rounded-2xl border border-cyan-400/20 bg-[#07122b] p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-cyan-300">
                <KeyRound className="h-4 w-4" aria-hidden="true" />
                <span>LOCAL ACCOUNT GATE</span>
              </div>
              <p className="mt-2 text-sm font-semibold text-[#eef6ff]">
                Profile Separation on This PC
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                Each local profile stores chats under{" "}
                <code className="font-mono-code text-cyan-200">%APPDATA%\NovaAccounts\profiles</code>.
                Remembered sessions and migrated keys use Windows Credential Manager / DPAPI.
                Single-use recovery codes are shown once on account creation.
              </p>
            </div>

            <div className="rounded-2xl border border-emerald-400/20 bg-[#07122b] p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                <span>7 GRANULAR PERMISSIONS</span>
              </div>
              <ul className="mt-2.5 space-y-1.5 text-xs text-slate-300">
                {[
                  "Microphone + Background mode → Hey Nova wake",
                  "Files + Screen + Desktop control → OS automation",
                  "Launch at sign-in & Notifications → Optional toggles",
                  "Camera capture → Disabled in current preview",
                ].map((line) => (
                  <li key={line} className="flex items-start gap-2">
                    <CheckCircle2
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400"
                      aria-hidden="true"
                    />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
