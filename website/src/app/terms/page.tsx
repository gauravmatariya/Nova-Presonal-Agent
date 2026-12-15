import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Terms of Service",
  description: "Usage guidelines and software preview notice for Nova AI.",
};

export default function TermsPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 pb-20 pt-12 sm:px-6 lg:px-8">
      <article className="nova-glass space-y-6 rounded-3xl p-8 sm:p-10">
        <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-cyan-300">Legal Notice</span>
        <h1 className="font-display text-3xl font-bold text-white">Terms of Service</h1>
        <p className="text-sm leading-relaxed text-slate-300">
          Nova AI desktop software executes commands and automation workflows locally on your Windows PC strictly under your granted permissions and confirmation prompts.
        </p>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">1. User Responsibility &amp; Confirmation</h2>
          <p className="text-sm text-slate-300">
            You are responsible for actions executed via your AI provider keys and granted system permissions. Destructive actions require explicit confirmation and should be reviewed carefully before approval.
          </p>
        </section>
        <section className="space-y-2 border-t border-white/10 pt-5">
          <h2 className="text-lg font-semibold text-white">2. Software Releases &amp; Checksums</h2>
          <p className="text-sm text-slate-300">
            Only download official installers from verified project releases and confirm the published SHA-256 hash prior to execution. Unassigned preview builds display a Windows SmartScreen notice until Authenticode code signing is added.
          </p>
        </section>
      </article>
    </div>
  );
}
