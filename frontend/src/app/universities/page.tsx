import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { UniversitySearch } from "@/components/search/UniversitySearch";
import { SITE_URL } from "@/lib/site";

export const metadata: Metadata = {
  title: "Search your own university",
  description:
    "Search a university you already have in mind and see what UniQ holds for it: checked programmes with dates, eligibility match from published requirements, and the full cost breakup. Not an admission chance.",
  alternates: { canonical: `${SITE_URL}/universities` },
};

/**
 * Own-university search. The query can arrive from the home page
 * search box as ?q= and ?country=, read on the server so the first
 * render already carries the student's words.
 */
export default function UniversitiesPage({
  searchParams,
}: {
  searchParams?: { q?: string; country?: string };
}) {
  const initialQuery = typeof searchParams?.q === "string" ? searchParams.q.slice(0, 120) : "";
  const initialCountry =
    typeof searchParams?.country === "string" ? searchParams.country.slice(0, 80) : "";

  return (
    <div className="mx-auto min-w-0 max-w-3xl">
      <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-deep">
        Your university, checked honestly
      </p>
      <h1 className="mt-2 font-serif text-[32px] font-semibold leading-[1.15] tracking-tight sm:text-[40px]">
        Search a university you already have in mind.
      </h1>
      <p className="mt-3 max-w-2xl text-[15px] leading-[1.8] text-ink-soft">
        UniQ shows what it actually holds for that university, counted separately: 126
        verified programmes at 115 institutions, checked on official pages with the date
        shown, plus 481 identity-verified institutions across 28 countries labelled
        &ldquo;Identity verified, programmes not yet verified&rdquo;. For identity-verified
        institutions only the name, city, country and official site are checked; programmes,
        fees, eligibility and deadlines are unknown. The eligibility match is a checklist
        score, never an admission chance.
      </p>

      <div className="panel mt-6 p-5 sm:p-6">
        <Suspense fallback={<div className="skeleton h-24" />}>
          <UniversitySearch
            mode="full"
            initialQuery={initialQuery}
            initialCountry={initialCountry}
          />
        </Suspense>
      </div>

      <p className="mt-5 text-sm leading-relaxed text-ink-soft">
        Not sure which university fits?{" "}
        <Link href="/" className="font-semibold text-blue-deep underline underline-offset-4">
          Start from your profile
        </Link>{" "}
        and let UniQ check eligibility and budget first, or{" "}
        <Link href="/ask" className="font-semibold text-blue-deep underline underline-offset-4">
          ask the UniQ pilot
        </Link>{" "}
        a question with sources shown.
      </p>
    </div>
  );
}
