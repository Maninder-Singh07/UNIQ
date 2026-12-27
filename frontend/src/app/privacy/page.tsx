import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/site";

const PRIVACY_DESC =
  "What UniQ beta stores today, what it does not, and what must exist before real documents or personal data are accepted.";
export const metadata: Metadata = {
  title: "Privacy and data (beta)",
  description: PRIVACY_DESC,
  alternates: { canonical: `${SITE_URL}/privacy` },
  openGraph: { title: "Privacy and data (beta)", description: PRIVACY_DESC, url: `${SITE_URL}/privacy` },
  twitter: { title: "Privacy and data (beta)", description: PRIVACY_DESC },
};

export default function PrivacyPage() {
  return (
    <article className="panel mx-auto max-w-3xl space-y-5 p-6 sm:p-10">
      <h1 className="font-serif text-3xl font-semibold">Privacy and data in UniQ beta</h1>
      <p>
        UniQ is in beta. Today there is no account, no consent flow and no
        private document storage, so UniQ does not accept real documents or
        identifiable personal data. Use fictional or anonymised details only.
        If you are under 18, use UniQ only with a parent or guardian.
      </p>
      <section className="well p-4">
        <h2 className="font-serif text-xl font-semibold">What happens to what you type</h2>
        <ul className="mt-2 list-disc space-y-2 pl-5">
          <li>Your profile answers stay in your own browser storage so a reload does not lose them. Start over clears the profile on this device.</li>
          <li>Search answers are sent to the UniQ server to compute your shortlist. They are not saved as an account profile.</li>
          <li>Feedback and programme-correction messages are stored so they can be acted on. Do not put documents, phone numbers or identity details in them.</li>
          <li>Analytics records only aggregate counts of a few funnel steps (for example a shortlist starting or completing) on the UniQ server. No cookie, no person profile, no location lookup, and none of your grades, budget, scores or documents. Counts reset when the server restarts.</li>
        </ul>
      </section>
      <h2 className="font-serif text-xl font-semibold">Before real data is accepted</h2>
      <p>
        Document upload, SOP generation on real documents and applications stay
        switched off on the server until all of these exist and are tested:
        sign-in, per-user private storage, a clear consent notice with purpose
        and retention period, deletion on request, and ownership checks so one
        user can never read another user&apos;s data. The switch stays closed
        until then, even if a page looks ready.
      </p>
      <h2 className="font-serif text-xl font-semibold">Your choices</h2>
      <p>
        You can clear UniQ data from this browser at any time with Start over
        and your browser&apos;s site-data controls. To ask about a feedback or
        correction message you sent, use the Feedback link in the footer and
        describe it; do not send identity documents.
      </p>
      <p className="text-xs text-ink-faint">
        This page describes the beta as it works today. It will be replaced by
        a full consent notice before accounts or document storage launch.
      </p>
      <Link href="/" className="inline-block rounded-lg bg-blue px-5 py-3 font-semibold text-white">
        Back to UniQ
      </Link>
    </article>
  );
}
