import type { Metadata } from "next";
import Link from "next/link";
import { ChatPanel } from "@/components/chat/ChatWidget";
import { SITE_URL } from "@/lib/site";

export const metadata: Metadata = {
  title: "Ask UniQ",
  description:
    "Ask UniQ about courses, countries, fees, English requirements and deadlines. Pilot answers show their sources and checked dates, and say so when UniQ does not know. No admission promise.",
  alternates: { canonical: `${SITE_URL}/ask` },
};

/**
 * Ask UniQ page: the full-size home of the chat pilot. The same panel
 * floats as a widget on every other page.
 */
export default function AskPage() {
  return (
    <div className="mx-auto min-w-0 max-w-3xl">
      <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-deep">
        UniQ pilot · Sources shown
      </p>
      <h1 className="mt-2 font-serif text-[32px] font-semibold leading-[1.15] tracking-tight sm:text-[40px]">
        Ask about studying abroad, get an answer with its source.
      </h1>
      <p className="mt-3 max-w-2xl text-[15px] leading-[1.8] text-ink-soft">
        UniQ answers from checked programme data where it can, shows the official page it read and
        the date it checked, and says plainly when it does not know. If you have filled in your
        profile, answers are shaped around your course, English score and budget. Only those
        details are sent, and nothing here promises admission.
      </p>

      <div className="mt-6">
        <ChatPanel variant="page" />
      </div>

      <div className="mt-6 grid gap-4 sm:grid-cols-2">
        <section className="panel p-5">
          <h2 className="font-serif text-lg font-semibold">Already have a university in mind?</h2>
          <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
            Search it by name and see what UniQ holds: checked programmes, eligibility match and
            the full cost breakup where the data exists.
          </p>
          <Link
            href="/universities"
            className="mt-2 inline-flex min-h-[44px] items-center text-sm font-semibold text-blue-deep underline underline-offset-4"
          >
            Search your own university
          </Link>
        </section>
        <section className="panel p-5">
          <h2 className="font-serif text-lg font-semibold">Want a shortlist instead?</h2>
          <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
            Tell UniQ your course, grades and budget. Eligibility and budget are checked first,
            then the rest is ordered budget-first with plain labels.
          </p>
          <Link
            href="/"
            className="mt-2 inline-flex min-h-[44px] items-center text-sm font-semibold text-blue-deep underline underline-offset-4"
          >
            Start the shortlist
          </Link>
        </section>
      </div>
    </div>
  );
}
