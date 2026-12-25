"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Download, Trophy } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { api } from "@/lib/api";
import { downloadCsv } from "@/lib/utils";
import { useProfile } from "@/hooks/useProfile";
import { Button, buttonClasses } from "@/components/ui/Button";
import { AnalysisCard } from "@/components/ui/Panels";
import { BudgetTag, FitBlock, Logo, Tag } from "@/components/university/Bits";
import { budgetBasisLabel, budgetBasisOf, budgetFact } from "@/lib/budget";

/**
 * Backend `reasons` are fragments without terminal punctuation
 * (e.g. "In your preferred country (USA)"), so joining them with a
 * plain space produced one run-on sentence. Terminate each fragment
 * before joining; leave already-punctuated ones untouched.
 */
function asSentences(items: string[]): string {
  return items
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => (/[.!?]$/.test(s) ? s : `${s}.`))
    .join(" ");
}

/** Comparison — a light editorial matrix with best-in-row marks. */
export default function ComparePage() {
  const router = useRouter();
  const { profile, compareKeys, clearCompare, hydrated } = useProfile();

  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["compare", compareKeys, profile],
    queryFn: () => api.compare({ ...profile, keys: compareKeys }),
    enabled: hydrated && compareKeys.length >= 2,
  });

  if (hydrated && compareKeys.length < 2) {
    return (
      <div className="panel mx-auto max-w-md p-10 text-center">
        <p className="font-serif text-2xl font-semibold">Pick at least two universities</p>
        <p className="mt-2 text-sm leading-relaxed text-ink-soft">
          Tap “Compare” on two or more cards, then come back here.
        </p>
        <Link href="/results" className={buttonClasses("primary", "mt-6")}>
          Back to your matches
        </Link>
      </div>
    );
  }
  if (isLoading || !hydrated)
    return (
      <div>
        <div className="skeleton h-[70vh]" aria-hidden />
        <p className="mt-3 text-center text-sm text-ink-faint" role="status" aria-live="polite">
          Loading your comparison…
        </p>
      </div>
    );
  if (isError || !data || !data.results?.length) {
    return (
      <div className="panel mx-auto max-w-md p-10 text-center">
        <p className="font-serif text-2xl font-semibold">Comparison didn&apos;t load</p>
        <p className="mt-2 text-sm text-ink-soft">
          Your selection is kept in this browser. Try again in a moment.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <Button variant="primary" onClick={() => refetch()}>
            Try again
          </Button>
          <Link href="/results" className={buttonClasses("outline")}>
            Back to your matches
          </Link>
        </div>
      </div>
    );
  }

  const results = data.results;
  const droppedCount = compareKeys.length - results.length;
  const basis = budgetBasisOf(profile);
  const basisWords = budgetBasisLabel(basis);
  // A pick is only crowned when it is both eligible and within the
  // stated budget (audit item 16). Conditional, undetermined or
  // over-budget options are shown side by side with no winner.
  const best =
    results.find(
      (r) => r.eligibilityStatus === "eligible" && r.budgetStatus === "within"
    ) ?? null;
  const anyEligible = results.some((r) => r.eligibilityStatus === "eligible");
  const anyWithin = results.some((r) => r.budgetStatus === "within");
  const noPickReason = !anyEligible && !anyWithin
    ? `None of these is both eligible on the listed requirements and within your budget (${basisWords}).`
    : !anyEligible
      ? "None of these is fully eligible on the listed requirements yet. Conditions or missing checks are named on each card below."
      : `The eligible options here are over your budget (${basisWords}), so none is presented as the pick.`;

  const anyQs = results.some((r) => !r.verified && r.university.qsRank);
  const rows: { label: string; values: (string | number)[]; bestIdx?: number }[] = [
    { label: "Match label", values: results.map((r) => r.fitLabel) },
    {
      label: "Data status",
      values: results.map((r) =>
        r.verified
          ? `Checked on official page${r.verified.checkedOn ? `, ${r.verified.checkedOn}` : ""}`
          : "Estimate data, not checked on official page"
      ),
    },
    {
      label: "Eligibility",
      values: results.map((r) =>
        r.eligibilityStatus === "eligible"
          ? "Meets listed requirements"
          : r.eligibilityStatus === "conditional"
            ? "Conditions to meet"
            : r.eligibilityStatus === "ineligible"
              ? "Does not meet listed requirements"
              : "Cannot be determined"
      ),
    },
    {
      label: `Budget (${basisWords})`,
      values: results.map((r) =>
        r.budgetStatus === "within"
          ? `Within budget (${basisWords})`
          : r.budgetStatus === "stretch"
            ? `Slightly over budget (${basisWords})`
            : `Over budget (${basisWords})`
      ),
    },
    {
      label: "QS rank (approx., unverified)",
      values: results.map((r) =>
        r.verified
          ? "Not checked"
          : r.university.qsRank
            ? `~#${r.university.qsRank}`
            : "Not in UniQ data"
      ),
      bestIdx: anyQs
        ? results.reduce(
            (bi, r, i, a) =>
              !r.verified &&
              (r.university.qsRank ?? 1e9) <
                (a[bi].verified ? 1e9 : (a[bi].university.qsRank ?? 1e9))
                ? i
                : bi,
            results.findIndex((r) => !r.verified && r.university.qsRank)
          )
        : undefined,
    },
    {
      label: "Tuition (see note)",
      values: results.map((r) => r.tuitionDisplay || "Not published"),
    },
    { label: "Living (see note)", values: results.map((r) => r.livingDisplay || "Not published") },
    { label: "Total (see note)", values: results.map((r) => r.totalDisplay || "Not published") },
    {
      label: "Duration",
      values: results.map((r) =>
        r.verified
          ? r.verified.durationLabel || "Not confirmed"
          : `${r.university.durationYears} yrs (est.)`
      ),
    },
    {
      label: "IELTS listed",
      values: results.map((r) =>
        r.verified
          ? r.verified.ieltsOverall != null
            ? `${r.verified.ieltsOverall} overall`
            : "Not published"
          : r.university.ieltsRequired
            ? `${r.university.ieltsRequired} (est.)`
            : "Not in UniQ data"
      ),
    },
    {
      label: "Co-op / internship",
      values: results.map((r) =>
        r.verified
          ? "Not checked"
          : r.university.internshipSupport
            ? "Mentioned in UniQ data (unverified)"
            : "Not mentioned in UniQ data"
      ),
    },
    {
      label: "Scholarships",
      values: results.map((r) =>
        r.verified
          ? "Not checked"
          : r.university.scholarships.length
            ? "Names in UniQ data (unverified)"
            : "None in UniQ data"
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <Button variant="link" onClick={() => router.push("/results")} className="min-h-[44px] px-0">
          <ArrowLeft className="h-4 w-4" /> Back to your matches
        </Button>
        <Button variant="link" onClick={clearCompare} className="min-h-[44px] px-0 text-red">
          Clear selection
        </Button>
      </div>

      {best ? (
        <>
          <header className="panel relative overflow-hidden p-7">
            <span className="absolute inset-y-0 left-0 w-1 bg-green" aria-hidden />
            <p className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.16em] text-green">
              <Trophy className="h-4 w-4" aria-hidden /> First eligible pick within your budget
              ({basisWords})
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-4">
              <Logo university={best.university} size={52} />
              <div className="min-w-0 flex-1">
                <h1 className="font-serif text-3xl font-semibold tracking-tight">
                  {best.university.name}
                </h1>
                <p className="mt-1 text-sm text-ink-soft">
                  {best.university.city}, {best.university.country} · {best.fitLabel} · Budget{" "}
                  {budgetFact(profile)}
                </p>
              </div>
              <FitBlock label={best.fitLabel} />
            </div>
          </header>
          <AnalysisCard title="Why this pick leads your selection">
            {asSentences(best.reasons.slice(0, 4)) ||
              "No reasons were returned for this pick. Check the official course page before deciding."}
          </AnalysisCard>
        </>
      ) : (
        <>
          <header className="panel relative overflow-hidden p-7">
            <p className="text-xs font-bold uppercase tracking-[0.16em] text-ink-faint">
              Your selection, side by side
            </p>
            <h1 className="mt-3 font-serif text-3xl font-semibold tracking-tight">
              No clear pick in this selection
            </h1>
            <p className="mt-2 max-w-2xl text-sm leading-relaxed text-ink-soft">
              {noPickReason} Your budget is {budgetFact(profile)}. Compare the conditions and
              costs below, and check the official course page before deciding.
            </p>
          </header>
          <AnalysisCard title="How to read this comparison">
            Eligibility and budget are shown separately for each option. An option with
            conditions to meet, a check UniQ could not finish, or a cost over your budget (
            {basisWords}) is not presented as a winner.
          </AnalysisCard>
        </>
      )}

      {droppedCount > 0 && (
        <p className="rounded-md border border-amber/25 bg-amber-wash px-4 py-3 text-sm text-amber" role="status">
          {droppedCount} of your picks could not be loaded for comparison and {droppedCount === 1 ? "is" : "are"} not shown below. Go back to your matches and pick again if that looks wrong.
        </p>
      )}
      <div className="panel max-w-full overflow-x-auto" tabIndex={0} role="region" aria-label="Comparison table, scrollable">
        <table className="w-full min-w-[560px] text-sm">
          <thead>
            <tr className="border-b border-line bg-card">
              <th scope="col" className="sticky left-0 z-10 bg-card p-3.5 text-left font-serif text-[15px] shadow-[2px_0_4px_rgba(28,25,23,0.06)]">
                Criteria
              </th>
              {results.map((r) => (
                <th scope="col" key={r.university.key} className="p-3.5 text-left font-serif text-[15px]">
                  {r.university.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-b border-line last:border-0">
                <th scope="row" className="sticky left-0 z-10 bg-card p-3.5 text-left text-xs font-bold uppercase tracking-wide text-ink-faint shadow-[2px_0_4px_rgba(28,25,23,0.06)]">
                  {row.label}
                </th>
                {row.values.map((v, i) => (
                  <td
                    key={i}
                    className={`min-w-[160px] break-words p-3.5 align-top ${row.bestIdx === i ? "font-bold text-green" : "text-ink-soft"}`}
                  >
                    {row.bestIdx === i ? <span aria-label="Best in this row">★ </span> : ""}
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-ink-faint">
        ★ = lowest approximate QS rank in UniQ data among your selection; QS ranks here are
        unverified and no year is shown. Tuition, living and total use each programme&apos;s own
        basis: verified totals can be for the whole programme, while unverified figures are rough
        yearly estimates. Confirm on the official course page.
      </p>

      <div className="grid gap-4 md:grid-cols-2">
        {results.map((r, i) => (
          <article key={r.university.key} className="panel p-5">
            <div className="flex items-center gap-3">
              <span className="font-serif text-lg font-bold text-ink-faint">{i + 1}.</span>
              <Logo university={r.university} size={40} />
              <div className="min-w-0 flex-1">
                <p className="truncate font-serif text-lg font-semibold">{r.university.name}</p>
                <p className="truncate text-xs text-ink-faint">
                  {r.university.institutionType} · {r.university.city}
                </p>
              </div>
              <FitBlock label={r.fitLabel} />
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <Tag className="tag-blue">{r.fitLabel}</Tag>
              <BudgetTag status={r.budgetStatus} note={r.budgetNote} basis={basis} />
            </div>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <div>
                <p className="text-xs font-bold uppercase tracking-wide text-green">
                  Reasons in UniQ data
                </p>
                <ul className="mt-1.5 space-y-1 text-xs leading-relaxed text-ink-soft">
                  {r.reasons.slice(0, 4).map((x, j) => (
                    <li key={j}>• {x}</li>
                  ))}
                </ul>
              </div>
              <div>
                <p className="text-xs font-bold uppercase tracking-wide text-amber">
                  Points to verify
                </p>
                <ul className="mt-1.5 space-y-1 text-xs leading-relaxed text-ink-soft">
                  {(r.risks.length
                    ? r.risks
                    : ["No concerns flagged in UniQ data. Still check the official course page."]
                  )
                    .slice(0, 4)
                    .map((x, j) => (
                      <li key={j}>• {x}</li>
                    ))}
                </ul>
              </div>
            </div>
            <Link href={`/university/${encodeURIComponent(r.university.key)}`} className={buttonClasses("soft", "mt-4 w-full")} aria-label={`View details for ${r.university.name}`}>
              View details
            </Link>
          </article>
        ))}
      </div>

      <Button
        className="w-full"
        onClick={() =>
          downloadCsv(
            "university_comparison.csv",
            results.map((r) => ({
              University: r.university.name,
              Country: r.university.country,
              City: r.university.city,
              "Data status": r.verified
                ? `Checked on official page ${r.verified.checkedOn ?? ""}`.trim()
                : "Estimate data, not checked on official page",
              "QS rank (approx., unverified)": r.verified
                ? "Not checked"
                : r.university.qsRank
                  ? `~#${r.university.qsRank}`
                  : "Not in UniQ data",
              "Match label": r.fitLabel,
              Eligibility: r.eligibilityStatus,
              "Your budget": budgetFact(profile),
              "Budget basis": basisWords,
              "Budget status": r.budgetNote || r.budgetStatus,
              "Tuition (basis in cost note)": r.tuitionDisplay,
              "Living (basis in cost note)": r.livingDisplay,
              "Total (basis in cost note)": r.totalDisplay,
              "Cost note": r.costEstimateNote,
              "Co-op / internship": r.verified
                ? "Not checked"
                : r.university.internshipSupport
                  ? "Mentioned in UniQ data (unverified)"
                  : "Not mentioned in UniQ data",
            }))
          )
        }
      >
        <Download className="h-4 w-4" /> Download comparison (CSV)
      </Button>
    </div>
  );
}
