import type { Metadata } from "next";
import { ProfileWizard } from "@/components/profile/ProfileWizard";
import { UniversitySearch } from "@/components/search/UniversitySearch";
import { ShieldCheck, Scale, Wallet } from "lucide-react";
import { SITE_URL } from "@/lib/site";

/** Canonical for the home page only (sub-pages must not canonicalise here). */
export const metadata: Metadata = {
  alternates: { canonical: `${SITE_URL}/` },
};

/**
 * Home — a split editorial landing: the promise on the left, the guided
 * wizard on the right. Nothing dashboard-like about it.
 */
export default function HomePage() {
  const jsonLd = [
    {
      "@context": "https://schema.org",
      "@type": "Organization",
      name: "UniQ",
      url: SITE_URL,
    },
    {
      "@context": "https://schema.org",
      "@type": "WebSite",
      name: "UniQ",
      url: SITE_URL,
    },
  ];
  return (
    <>
    {jsonLd.map((block, i) => (
      <script
        key={i}
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(block) }}
      />
    ))}
    <div className="grid min-w-0 items-start gap-6 lg:grid-cols-[5fr,7fr] lg:gap-10">
      <section className="hero-ink relative min-w-0 overflow-hidden rounded-xl p-5 pb-24 text-[#F7F3EC] shadow-raised sm:p-9 sm:pb-9 lg:top-24">
        <p className="text-xs font-bold uppercase tracking-[0.18em] text-[#B9975B]">
          — &nbsp;Beta · Eligibility first
        </p>
        <span
          aria-hidden
          className="pointer-events-none absolute -right-4 -top-10 select-none font-serif text-[220px] font-semibold leading-none text-white/[0.05]"
        >
          Q
        </span>
        <div aria-hidden className="route-line relative mt-6 hidden h-px w-full sm:block" />
        <div className="relative mt-4 hidden flex-wrap gap-2 sm:flex">
          {["London", "Toronto", "Melbourne", "Berlin", "Singapore"].map((c) => (
            <span
              key={c}
              className="rounded-full border border-white/20 px-3 py-1 text-xs font-semibold text-[#EDE6D6]"
            >
              {c}
            </span>
          ))}
        </div>
        <h1 className="relative mt-4 pb-2 pr-3 font-serif text-[32px] font-semibold leading-[1.12] tracking-tight sm:mt-6 sm:pb-4 sm:text-[44px] lg:text-[48px]">
          Universities that
          <br />
          fit your grades
          <br />
          and budget,{" "}
          <em className="font-medium">
            ranked
            <br />
            <span className="signature-underline">honestly</span>
          </em>
          .
        </h1>
        <p className="mt-3 max-w-md text-[15px] leading-relaxed text-[#D8D0C2] sm:mt-4 sm:leading-[1.8]">
          Tell us your course, grades and budget, per year or total for the whole course. UniQ checks eligibility and budget first, then
          orders the rest budget-first. Some programmes are checked on official pages, with the date
          shown. The rest use labelled estimates, so confirm them on the official course page.
        </p>
        <a
          href="#profile-wizard"
          className="relative mt-5 flex min-h-[44px] max-w-xs items-center justify-center rounded-md bg-[#F7F3EC] px-5 py-2.5 text-sm font-bold text-[#0D0C0A]"
        >
          Start the shortlist
        </a>
        <p className="relative mt-3 text-[13px] leading-relaxed text-[#CFC6B4] lg:hidden">
          Budget can be entered per year or as a total for the whole course.
        </p>
        <p className="relative mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm font-semibold">
          <a href="/sample" className="inline-flex min-h-[44px] items-center text-[#F7F3EC] underline underline-offset-4">
            See a sample report first
          </a>
          <a href="/for-counsellors" className="inline-flex min-h-[44px] items-center text-[#F7F3EC] underline underline-offset-4">
            For counsellors and coaching
          </a>
        </p>
        <ul className="mt-8 hidden space-y-4 lg:block">
          {[
            {
              icon: <ShieldCheck className="h-5 w-5 text-green" aria-hidden />,
              title: "Eligibility before ranking",
              text: "Options that fail a requirement in UniQ data are separated out, with the blocker named. Meeting a listed requirement does not guarantee admission.",
            },
            {
              icon: <Wallet className="h-5 w-5 text-amber" aria-hidden />,
              title: "Honest about money",
              text: "Over-budget options are labelled plainly. Costs are estimates unless marked checked on the official page.",
            },
            {
              icon: <Scale className="h-5 w-5 text-blue-deep" aria-hidden />,
              title: "Reasons, not a chance percentage",
              text: "Reasons and blockers are shown on results. UniQ shows no admission percentage.",
            },
          ].map((f) => (
            <li key={f.title} className="flex min-w-0 gap-3.5">
              <span className="mt-0.5 flex h-10 w-10 flex-none items-center justify-center rounded-md bg-[#F7F3EC]">
                {f.icon}
              </span>
              <div className="min-w-0">
                <p className="font-serif text-[16px] font-semibold text-white">{f.title}</p>
                <p className="mt-0.5 text-sm leading-relaxed text-[#CFC6B4]">{f.text}</p>
              </div>
            </li>
          ))}
        </ul>
        <div className="relative mt-9 hidden lg:block" aria-hidden>
          <div className="priority-scale">
            {[10, 14, 10, 18, 10, 14, 10, 22, 10, 14, 10, 18, 26].map((h, i) => (
              <i key={i} className={i === 12 ? "on" : ""} style={{ height: h }} />
            ))}
          </div>
          <p className="mt-2 text-[11px] uppercase tracking-[0.18em] text-[#A79E8A]">
            Eligibility first, then budget
          </p>
        </div>
        <dl className="mt-7 hidden grid-cols-3 gap-4 border-t border-white/15 pt-6 lg:grid">
          {[
            ["0", "chance percentages"],
            ["Beta", "estimates labelled"],
            ["Dated", "official-page checks"],
          ].map(([n, l]) => (
            <div key={l}>
              <dt className="font-serif text-3xl font-semibold text-white">{n}</dt>
              <dd className="mt-1 text-xs leading-snug text-[#CFC6B4]">{l}</dd>
            </div>
          ))}
        </dl>
        <p className="relative mt-6 hidden border-t border-white/15 pt-5 text-[13px] leading-relaxed text-[#CFC6B4] lg:block">
          <span className="font-serif italic text-white">How the order is decided —</span>{" "}
          eligibility gate first, then budget-first order with a plain label. Always confirm final
          figures on official university sites.
        </p>
      </section>
      <ProfileWizard />
    </div>

    <section aria-label="Search your own university" className="panel mt-6 p-5 sm:p-7">
      <div className="grid items-start gap-5 lg:grid-cols-[5fr,7fr] lg:gap-10">
        <div className="min-w-0">
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-deep">
            Already have one in mind?
          </p>
          <h2 className="mt-2 font-serif text-2xl font-semibold leading-tight sm:text-3xl">
            Search your own university first.
          </h2>
          <p className="mt-2 text-sm leading-[1.8] text-ink-soft">
            See what UniQ holds for it: 126 verified programmes checked on official pages,
            plus 481 identity-verified institutions across 28 countries whose programmes are
            not yet verified, so their fees and eligibility stay unknown. The eligibility
            match is a checklist score, never an admission chance.
          </p>
          <p className="mt-2 text-sm leading-[1.8] text-ink-soft">
            Or{" "}
            <a href="/ask" className="font-semibold text-blue-deep underline underline-offset-4">
              ask the UniQ pilot
            </a>{" "}
            a question and get an answer with its source and checked date.
          </p>
        </div>
        <UniversitySearch mode="compact" />
      </div>
    </section>
    </>
  );
}
