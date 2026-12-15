import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Privacy Policy",
  description: "Local-first privacy model, per-account storage, and opt-in sync controls for Nova AI.",
};

export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <article className="nova-glass space-y-6 rounded-3xl p-8 sm:p-10">
        <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">Trust &amp; Privacy</span>
        <h1 className="font-display text-3xl font-bold text-white">Privacy Policy</h1>
        <p className="text-sm leading-relaxed text-slate-300">
          Nova AI is engineered as a local-first Windows desktop assistant. Your personal conversations, memory facts,
          voice bookmarks, and provider keys are isolated per local profile inside <code className="font-mono-code text-cyan-200">%APPDATA%\NovaAccounts\profiles</code>.
        </p>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">1. Encryption &amp; Device Permissions</h2>
          <p className="text-sm text-slate-300">
            Remembered sessions, encrypted chat history, and AI provider credentials are protected with Windows DPAPI via Electron <code className="font-mono-code">safeStorage</code> and per-profile AES-256-GCM salts for the local vault. Microphone, Files, Screen, Desktop Control, and Notifications stay off until you explicitly toggle them on.
          </p>
        </section>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">2. User-Controlled Memory &amp; Erasure</h2>
          <p className="text-sm text-slate-300">
            Inside Nova&apos;s Account → Memory drawer you can inspect, edit, or delete any saved fact, enable Temporary Chat mode, export your personal data as JSON, or permanently delete a local user account and its profile folder.
          </p>
        </section>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">3. Opt-In Cloud Sync &amp; Zero Secret Bundling</h2>
          <p className="text-sm text-slate-300">
            Nova installers do not ship embedded telemetry trackers or owner API keys. When hosted Supabase cloud sync is configured by the user, messages and memories are encrypted client-side before sync and protected by strict Row Level Security (<code className="font-mono-code">auth.uid() = user_id</code>).
          </p>
        </section>
      </article>
    </div>
  );
}
