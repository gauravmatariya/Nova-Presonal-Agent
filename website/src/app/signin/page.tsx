"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { KeyRound, Lock, ShieldCheck, Smartphone, Sparkles } from "lucide-react";

interface AuthStatusPayload {
  configured: boolean;
  mode: string;
  missingKeys: string[];
}

export default function SignInPage() {
  const [status, setStatus] = useState<AuthStatusPayload | null>(null);
  const [email, setEmail] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    fetch("/api/auth/status")
      .then((r) => r.json())
      .then((data) => setStatus(data))
      .catch(() => setStatus({ configured: false, mode: "local-desktop-only", missingKeys: ["SUPABASE_ENV"] }));
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!status?.configured) {
      setNotice(
        "Web cloud sync is in preview until NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY are connected. Sign in locally inside the Nova Windows desktop app."
      );
      return;
    }
    const supaUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
    const supaKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
    if (!supaUrl || !supaKey) return;
    try {
      const res = await fetch(`${supaUrl.replace(/\/+$/, "")}/auth/v1/otp`, {
        method: "POST",
        headers: { "Content-Type": "application/json", apikey: supaKey },
        body: JSON.stringify({ email }),
      });
      if (res.ok) {
        setNotice("Verification link sent to your email address.");
      } else {
        setNotice("Could not initiate sign-in. Check Supabase Auth provider configuration.");
      }
    } catch {
      setNotice("Network error reaching Supabase Auth endpoint.");
    }
  }

  return (
    <div className="mx-auto max-w-4xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <div className="nova-glass rounded-3xl p-8 sm:p-10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center gap-2 rounded-full border border-cyan-400/30 bg-cyan-400/10 px-3 py-1 font-mono-code text-xs text-cyan-200">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{status?.configured ? "Supabase Auth Connected" : "Local Desktop Auth Active"}</span>
          </div>
          <Link href="/download" className="text-xs font-semibold text-cyan-300 hover:underline">
            Download Desktop App →
          </Link>
        </div>

        <h1 className="mt-5 font-display text-3xl font-bold text-white">Nova Account Portal</h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-300">
          Your personal Nova accounts, DPAPI encrypted credentials, and 491+ conversation sessions live safely on your Windows PC under{" "}
          <code className="font-mono-code text-cyan-200">%APPDATA%\NovaAccounts</code>. Connect Supabase credentials to enable global cloud sign-in and optional cross-device sync.
        </p>

        <form onSubmit={handleSubmit} className="mt-8 max-w-md space-y-4">
          <label className="block text-sm font-medium text-slate-200">
            Email address
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="mt-2 w-full rounded-xl border border-cyan-400/25 bg-[#040a17] px-4 py-3 text-sm text-white placeholder-slate-500 focus:border-cyan-400 focus:outline-none"
            />
          </label>
          <button type="submit" className="nova-btn-primary w-full rounded-xl px-5 py-3 text-sm font-bold">
            {status?.configured ? "Send Magic Sign-In Link" : "Check Cloud Account Availability"}
          </button>
          {notice && (
            <p role="status" className="rounded-xl border border-cyan-400/25 bg-cyan-400/10 p-3.5 text-xs leading-relaxed text-cyan-100">
              {notice}
            </p>
          )}
        </form>

        <div className="mt-10 grid gap-4 border-t border-white/10 pt-8 sm:grid-cols-3">
          <div className="rounded-2xl border border-white/10 bg-white/5 p-4">
            <KeyRound className="h-4 w-4 text-cyan-300" aria-hidden="true" />
            <h2 className="mt-2 text-sm font-semibold text-white">Email &amp; Google OAuth</h2>
            <p className="mt-1 text-xs text-slate-400">Schema &amp; RLS ready via Supabase Auth migrations.</p>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/5 p-4">
            <Smartphone className="h-4 w-4 text-violet-300" aria-hidden="true" />
            <h2 className="mt-2 text-sm font-semibold text-white">Mobile OTP &amp; Devices</h2>
            <p className="mt-1 text-xs text-slate-400">Track registered PCs and revoke sessions anytime.</p>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/5 p-4">
            <Lock className="h-4 w-4 text-emerald-300" aria-hidden="true" />
            <h2 className="mt-2 text-sm font-semibold text-white">Owner Role Protected</h2>
            <p className="mt-1 text-xs text-slate-400">Admin analytics remain restricted to verified owner tokens.</p>
          </div>
        </div>

        <div className="mt-6 flex items-center gap-2 text-xs text-slate-400">
          <ShieldCheck className="h-4 w-4 text-emerald-300" aria-hidden="true" />
          <span>Mode: {status?.mode || "checking…"}</span>
        </div>
      </div>
    </div>
  );
}
