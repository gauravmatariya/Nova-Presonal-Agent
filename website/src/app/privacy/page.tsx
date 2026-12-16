import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Privacy Policy",
  description: "Local-first privacy model, per-account storage, and optional online speech recognition for Nova AI.",
};

export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <article className="nova-glass space-y-6 rounded-3xl p-8 sm:p-10">
        <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">Trust &amp; Privacy</span>
        <h1 className="font-display text-3xl font-bold text-white">Privacy Policy</h1>
        <p className="text-sm leading-relaxed text-slate-300">
          Nova AI is engineered as a local-first Windows desktop assistant. Your personal conversations, memory facts,
          and settings are isolated per local profile inside <code className="font-mono-code text-cyan-200">%APPDATA%\NovaAccounts\profiles</code>.
        </p>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">1. Encryption &amp; Device Permissions</h2>
          <p className="text-sm text-slate-300">
            Windows protects saved sessions and the private device key. Use Permissions to choose whether Nova can access your microphone, files, screen and desktop controls. Wake-word detection runs on your PC.
          </p>
        </section>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">2. User-Controlled Memory &amp; Erasure</h2>
          <p className="text-sm text-slate-300">
            Inside Nova&apos;s Account → Memory drawer you can inspect, edit, or delete any saved fact, enable Temporary Chat mode, export your personal data as JSON, or permanently delete a local user account and its profile folder.
          </p>
        </section>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">3. Cloud AI and optional speech recognition</h2>
          <p className="text-sm text-slate-300">
            For online answers, Nova sends your request and relevant context to its gateway and AI providers.
            If you enable online command transcription, recorded commands may also go to a speech provider.
            You can turn this off and keep local wake detection. The gateway uses a device identifier and
            network address to check requests and limit usage. You do not need a personal API key.
          </p>
        </section>
      </article>
    </div>
  );
}
