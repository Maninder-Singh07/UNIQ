"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { ArrowLeft, ExternalLink, Plus, Check, Rocket } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useProfile } from "@/hooks/useProfile";
import { budgetBasisOf, budgetFact } from "@/lib/budget";
import { Button } from "@/components/ui/Button";
import { AnalysisCard, Callout, DangerAlert, InsightPanel, UnknownCheckNote } from "@/components/ui/Panels";
import { BudgetTag, EnglishTag, FitBlock, Logo, Tag } from "@/components/university/Bits";
import { RoadmapPanel } from "@/components/university/RoadmapPanel";
import { CostBreakup } from "@/components/university/CostBreakup";
import { EligibilityMatch } from "@/components/university/EligibilityMatch";
import { MediaHub } from "@/components/university/MediaHub";
import type { Roadmap } from "@/types/api";

/**
 * University profile — tabs are gone. One scrollable dossier with a
 * sticky side table-of-contents (anchor navigation), reading like a
 * counselor's report rather than an app with hidden panels.
 */

const SECTIONS = [
  ["match", "Your match"],
  ["admissions", "Admissions"],
  ["costs", "Costs & funding"],
  ["careers", "Careers"],
  ["campus", "Campus & life"],
  ["voices", "Media links"],
] as const;

export default function UniversityPage() {
  const params = useParams<{ key: string }>();
  // useParams returns the segment still percent-encoded in this Next
  // version (verified live: "University%20of%20Waterloo%7C%7C%7C..."),
  // and api.university() encodeURIComponent()s it again — double-encoding
  // every real key into a 404. Decode exactly once (the inverse of the
  // encodeURIComponent in the Link hrefs); a literal % in a key arrives
  // as %25 and survives this correctly.
  const key = (() => {
    try {
      return decodeURIComponent(params.key);
    } catch {
      return params.key;
    }
  })();
  const router = useRouter();
  const { profile, compareKeys, toggleCompare, hydrated } = useProfile();
  const [roadmap, setRoadmap] = useState<Roadmap | null>(null);

  useEffect(() => {
    window.scrollTo(0, 0);
    setRoadmap(null); // never show another university's roadmap
  }, [key]);

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["university", key, profile],
    queryFn: () => api.university(key, profile),
    enabled: hydrated,
    // A 404 (unknown key) will never succeed on retry — fail fast to the
    // error panel instead of spinning through the default retry backoff.
    retry: (count, err) => !(err instanceof ApiError && err.status === 404) && count < 2,
  });
  const roadmapMutation = useMutation({
    mutationFn: () => api.roadmap(key, profile),
    onSuccess: setRoadmap,
  });

  if (isLoading || !hydrated) return <div className="skeleton h-[80vh]" />;
  if (isError || !data)
    return (
      <div className="panel mx-auto max-w-md p-10 text-center">
        <p className="font-serif text-2xl font-semibold">We couldn&apos;t load this university</p>
        <p className="mt-2 text-sm text-ink-soft">
          It may have been removed, or the service didn&apos;t respond. Your profile is kept in this
          browser.
        </p>
        <div className="mt-5 flex flex-wrap justify-center gap-3">
          <Button variant="primary" onClick={() => refetch()}>
            Try again
          </Button>
          <Link href="/results">
            <Button variant="outline">Back to your matches</Button>
          </Link>
        </div>
      </div>
    );

  const { result, verdict } = data;
  const u = result.university;
  const verified = result.verified ?? null;
  const selected = compareKeys.includes(u.key);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      <Button variant="link" onClick={() => router.back()} className="mb-4 min-h-0 px-0">
        <ArrowLeft className="h-4 w-4" /> Back
      </Button>

      {/* ---------- masthead ---------- */}
      <header className="panel p-6 sm:p-8">
        <div className="flex flex-wrap items-start gap-5">
          <Logo university={u} size={64} />
          <div className="min-w-0 flex-1">
            <p className="text-xs font-bold uppercase tracking-[0.16em] text-blue-deep">
              {u.institutionType}
            </p>
            <h1 className="mt-1 font-serif text-[34px] font-semibold leading-tight tracking-tight">
              {u.name}
            </h1>
            <p className="mt-1 text-sm text-ink-soft">
              {u.city}, {u.country} ·{" "}
              {verified
                ? `Checked on official programme page${verified.checkedOn ? `, ${verified.checkedOn}` : ""}`
                : u.qsRank
                  ? `Approx. QS rank in UniQ data: ~#${u.qsRank} (unverified, year not shown)`
                  : "No QS rank in UniQ data"}{" "}
              · {u.courseName} ({u.degreeLevel})
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <Tag className="tag-blue">{result.fitLabel}</Tag>
              <EnglishTag status={result.englishStatus} detail={result.englishDetail} />
              <BudgetTag status={result.budgetStatus} note={result.budgetNote} basis={budgetBasisOf(profile)} />
              {!verified && u.internshipSupport && (
                <Tag className="tag-green">Co-op / internship mentioned (unverified)</Tag>
              )}
            </div>
          </div>
          <FitBlock label={result.fitLabel} />
        </div>
        <div className="mt-5 flex flex-wrap gap-3 border-t border-line pt-5">
          <a href={u.officialUrl} target="_blank" rel="noopener noreferrer">
            <Button variant="outline">
              <ExternalLink className="h-4 w-4" />{" "}
              {verified ? "Official programme page" : "University website (from UniQ data)"}
            </Button>
          </a>
          <Button
            variant={selected ? "primary" : "outline"}
            disabled={!selected && compareKeys.length >= 4}
            title={
              !selected && compareKeys.length >= 4
                ? "Comparison is full (4) — remove one first"
                : undefined
            }
            onClick={() => toggleCompare(u.key)}
          >
            {selected ? (
              <>
                <Check className="h-4 w-4" /> In your comparison
              </>
            ) : compareKeys.length >= 4 ? (
              <>Comparison full (4)</>
            ) : (
              <>
                <Plus className="h-4 w-4" /> Add to comparison
              </>
            )}
          </Button>
        </div>
      </header>

      <div className="mt-4">
        <Callout>
          {verified ? (
            <>
              <b>Checked record.</b> Programme facts below come from the official page checked
              {verified.checkedOn ? ` on ${verified.checkedOn}` : ""}. Anything the page did not
              publish is shown as not published or not checked, not filled with an estimate. Fees
              and deadlines can change, so recheck before applying.
            </>
          ) : (
            <>
              <b>Estimate record, not checked on the official page.</b> Requirements, costs, dates
              and other details below are modelled estimates in UniQ data. They can be wrong for
              this programme. Confirm every requirement, fee and deadline on the official course
              page before you rely on it.
            </>
          )}
        </Callout>
      </div>

      {verdict.status === "ineligible" && (
        <div className="mt-4">
          <DangerAlert title="You do not meet the mandatory requirements listed in UniQ data">
            {verdict.failures.join(" · ")} — the action roadmap below lists suggested steps. Confirm
            the real requirements on the official course page.
          </DangerAlert>
        </div>
      )}
      {verdict.status === "undetermined" && (
        <div className="mt-4">
          <UnknownCheckNote
            title={`One check is still open for ${u.name}`}
            actionLabel={
              verdict.englishStatus === "missing"
                ? "Add your English score"
                : "Check the official programme page"
            }
            actionHref={
              verdict.englishStatus === "missing"
                ? "/"
                : verified?.sourceUrl || u.officialUrl
            }
            actionExternal={verdict.englishStatus !== "missing"}
            detail={
              verdict.missing.length ? (
                <p>
                  Still to confirm: {verdict.missing.join(" · ")}. Until this is confirmed, UniQ
                  does not show this programme as eligible for you.
                </p>
              ) : undefined
            }
          >
            UniQ could not confirm one requirement from the details available. This programme is
            not confirmed eligible yet.
          </UnknownCheckNote>
        </div>
      )}
      {verdict.status === "conditional" && <Callout>{verdict.conditions.join(" · ")}</Callout>}
      {verdict.englishStatus === "below" && verdict.status !== "ineligible" && (
        <Callout>
          <b>English check:</b> {verdict.englishDetail}
        </Callout>
      )}
      {verdict.budgetStatus === "over" && <Callout>{verdict.budgetNote}</Callout>}

      {/* ---------- body: side TOC + dossier ---------- */}
      <div className="mt-6 grid items-start gap-8 lg:grid-cols-[3fr,9fr]">
        <nav className="top-24 hidden lg:sticky lg:block" aria-label="Sections">
          <ol className="panel space-y-0.5 p-2.5">
            {SECTIONS.map(([id, label]) => (
              <li key={id}>
                <a
                  href={`#${id}`}
                  className="block rounded-lg px-3.5 py-2 text-sm font-semibold text-ink-soft transition-colors hover:bg-blue-wash hover:text-blue-deep"
                >
                  {label}
                </a>
              </li>
            ))}
          </ol>
        </nav>

        <div className="space-y-10">
          {/* ----- your match ----- */}
          <section id="match" className="scroll-mt-28 space-y-5">
            <AnalysisCard
              title="Summary for your profile"
              foot="Generated by UniQ from the data above. It is not a statement from the university and not an admission prediction."
            >
              {data.whyChoose}
            </AnalysisCard>
            <div className="panel p-6">
              <h2 className="mb-4 font-serif text-xl font-semibold">Why it sits here</h2>
              <p className="text-sm leading-relaxed text-ink-soft">
                No admission percentage is shown. Where an eligibility match appears below, it is
                a checklist score from published requirements, not a chance of an offer. The label
                above names the real blocker, if there is one. These are the reasons behind the
                order:
              </p>
              <ul className="mt-3 space-y-1.5 text-sm leading-relaxed text-ink-soft">
                {(result.reasons.length ? result.reasons : result.strengths)
                  .slice(0, 6)
                  .map((x) => (
                    <li key={x}>• {x}</li>
                  ))}
              </ul>
              {result.risks.length > 0 && (
                <>
                  <p className="mt-4 text-xs font-bold uppercase tracking-wide text-amber">
                    Points to verify
                  </p>
                  <ul className="mt-1.5 space-y-1.5 text-sm leading-relaxed text-ink-soft">
                    {result.risks.slice(0, 5).map((x) => (
                      <li key={x}>• {x}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
            <EligibilityMatch match={data.match ?? result.match} />
            <div className="grid gap-4 md:grid-cols-2">
              <InsightPanel
                tone="green"
                title="Working in its favour"
                points={data.pros}
                empty="No points returned in UniQ data."
              />
              <InsightPanel
                tone="amber"
                title="Trade-offs to weigh"
                points={data.cons}
                empty="No trade-offs returned in UniQ data. Still check the official course page."
              />
            </div>
            <div className="panel p-6">
              <Button
                variant="primary"
                className="w-full"
                loading={roadmapMutation.isPending}
                onClick={() => (roadmap ? setRoadmap(null) : roadmapMutation.mutate())}
              >
                <Rocket className="h-4 w-4" />
                {roadmap ? "Close analysis" : "Show my action roadmap"}
              </Button>
              {roadmapMutation.isError && (
                <p className="mt-3 text-sm font-medium text-red" role="alert">
                  The roadmap could not load. Try again in a moment.
                </p>
              )}
              {roadmap && <RoadmapPanel roadmap={roadmap} />}
            </div>
          </section>

          {/* ----- admissions ----- */}
          <Section id="admissions" title="Admissions">
            <FactRow label={verified ? "Grade rule (checked)" : "Eligibility (estimate data)"}>
              {u.eligibilityCriteria || "Not published in the data checked."}
            </FactRow>
            {!verified && (
              <FactRow label="Academic cutoff (est.)">
                {u.gpaRequiredPercent
                  ? `~${Math.round(u.gpaRequiredPercent)}% or equivalent in UniQ estimate data. Confirm the real cutoff and accepted qualifications on the official course page.`
                  : "Not in UniQ data."}
              </FactRow>
            )}
            <FactRow label={verified ? "English (checked)" : "English listed (est.)"}>
              {verified
                ? verified.ieltsOverall != null
                  ? `IELTS ${verified.ieltsOverall} overall on the official page checked. Component scores and other accepted tests: confirm on that page.`
                  : "No IELTS overall floor was published on the official page checked. Confirm accepted tests and component scores there."
                : [
                    u.ieltsRequired ? `IELTS ${u.ieltsRequired}` : null,
                    u.toeflRequired ? `TOEFL ${u.toeflRequired}` : null,
                    u.pteRequired ? `PTE ${u.pteRequired}` : null,
                    u.duolingoRequired ? `Duolingo ${u.duolingoRequired}` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ") +
                  ". These are modelled estimates, not checked requirements. The programme may accept different tests, require component scores, or allow a waiver."}
            </FactRow>
            {data.ieltsEquivalent != null && u.ieltsRequired > 0 && (
              <p
                className={
                  data.ieltsEquivalent >= u.ieltsRequired
                    ? "text-sm font-semibold text-green"
                    : "text-sm font-semibold text-red"
                }
              >
                {data.ieltsEquivalent >= u.ieltsRequired
                  ? `Your entered English score converts to about IELTS ${data.ieltsEquivalent}, at or above the listed IELTS ${u.ieltsRequired}. Conversion is approximate and does not check component scores or expiry.`
                  : `Your entered English score converts to about IELTS ${data.ieltsEquivalent}, below the listed IELTS ${u.ieltsRequired}. Conversion is approximate.`}
              </p>
            )}
            <FactRow label={verified ? "Other tests (checked)" : "GRE/GMAT (est.)"}>
              {u.greGmatNote || "Not listed in UniQ data. Confirm on the official course page."}
            </FactRow>
            <FactRow label="Intakes">
              {u.intakes.length
                ? u.intakes.join(", ") +
                  (verified ? "" : " (country-pattern estimate, not checked for this programme)")
                : "Not listed. Confirm on the official course page."}
            </FactRow>
            <FactRow label="Deadlines">
              {u.deadlines
                ? u.deadlines +
                  (verified ? "" : " (country-pattern estimate, not checked for this programme)")
                : "Not listed. Confirm on the official course page."}
            </FactRow>
            <FactRow label="Selectivity">
              UniQ does not publish an acceptance percentage for this programme. Meeting listed
              requirements does not guarantee an offer.
            </FactRow>
            {verified && verified.unknowns.length > 0 && (
              <FactRow label="Not published">
                {verified.unknowns.join(" · ")}. Confirm these on the official programme page.
              </FactRow>
            )}
          </Section>

          {/* ----- costs ----- */}
          <Section id="costs" title="Costs & funding">
            <div className="grid gap-3 sm:grid-cols-3">
              {(verified
                ? [
                    ["Tuition (checked basis)", verified.tuitionDisplay || "Not published"],
                    ["Living (checked basis)", verified.livingDisplay || "Not published"],
                    [
                      "Total programme (checked basis)",
                      verified.totalProgrammeDisplay || "Not published",
                    ],
                  ]
                : [
                    ["Tuition / year (rough est.)", result.tuitionDisplay],
                    ["Living / year (rough est.)", result.livingDisplay],
                    ["All-in / year (rough est.)", result.totalDisplay],
                  ]
              ).map(([l, v]) => (
                <div key={l} className="well p-4">
                  <p className="text-[11px] font-bold uppercase tracking-wide text-ink-faint">
                    {l}
                  </p>
                  <p className="mt-1 font-serif text-xl font-bold">{v}</p>
                </div>
              ))}
            </div>
            <p className="text-xs leading-relaxed text-ink-faint">
              {verified
                ? result.costEstimateNote
                : `Costs are ${result.costEstimateNote} They exclude application fees, visa and travel costs, deposits, and any loan interest. UniQ does not arrange loans.`}
            </p>
            {data.budgetDisplay &&
              (result.budgetStatus === "within" ? (
                <p className="text-sm font-semibold text-green">
                  {budgetBasisOf(profile) === "total"
                    ? `The cost fits your budget of ${budgetFact(profile)}, on the cost basis shown above. Confirm real fees before relying on this.`
                    : verified
                      ? `The checked per-year cost fits your budget per year (${data.budgetDisplay}), on the basis shown above.`
                      : `The estimated yearly cost fits your budget per year (${data.budgetDisplay}). Confirm real fees before relying on this.`}
                </p>
              ) : (
                <Callout>{result.budgetNote}</Callout>
              ))}
            <CostBreakup rows={data.cost_breakup ?? data.costBreakup ?? result.cost_breakup ?? result.costBreakup} />
            <FactRow label="Scholarships">
              {verified
                ? "Not checked for this programme. Check the official programme and funding pages for eligibility, amounts and deadlines."
                : u.scholarships.length
                  ? `Names in UniQ estimate data (unverified): ${u.scholarships.join(" · ")}. UniQ has not checked that these are open to you, their amounts, or their deadlines.`
                  : `None in UniQ data. That does not mean none exist. Check official funding pages for ${u.country}.`}
            </FactRow>
          </Section>

          {/* ----- careers ----- */}
          <Section id="careers" title="Careers">
            <p className="text-sm leading-relaxed text-ink-soft">
              UniQ has no audited placement rate, starting salary, or recruiter list for this
              programme, so none is shown.{" "}
              {verified
                ? "Co-op and internship arrangements were not checked for this record."
                : u.internshipSupport
                  ? "UniQ estimate data mentions co-op or internship support, unverified. Confirm whether it is guaranteed, optional, paid, and open to international students."
                  : "UniQ estimate data does not mention co-op or internship support. That does not prove none exists."}{" "}
              Check the official programme page for curriculum placements and graduate outcomes, and
              check current post-study work rules with the official immigration source. UniQ does
              not arrange visas or jobs.
            </p>
          </Section>

          {/* ----- campus ----- */}
          <Section id="campus" title="Campus & life">
            <p className="text-sm leading-relaxed text-ink-soft">
              UniQ has no checked campus, faculty, facilities, student population, or
              international-student share for this programme, so none is shown. Use the official
              site and the search links below, and treat marketing photos as marketing.
            </p>
            {data.siblingCourses.length > 0 && (
              <FactRow label="Other courses in UniQ data">
                {data.siblingCourses.join(" · ")}. Listing here does not confirm the course is
                currently offered.
              </FactRow>
            )}
            <a
              className="inline-flex items-center gap-1.5 text-sm font-semibold text-blue-deep underline-offset-4 hover:underline"
              href={`https://www.google.com/maps/search/${encodeURIComponent(`${u.name} ${u.city}`)}`}
              target="_blank"
              rel="noopener noreferrer"
            >
              Search this place in Google Maps <ExternalLink className="h-3.5 w-3.5" aria-hidden />
            </a>
          </Section>

          {/* ----- media ----- */}
          <Section id="voices" title="Media links">
            <p className="text-sm leading-relaxed text-ink-soft">
              UniQ does not publish student reviews, ratings, or sentiment for this programme. The
              links below are external searches, not UniQ-verified student voices.
            </p>
            <MediaHub university={u} />
          </Section>
        </div>
      </div>
    </motion.div>
  );
}

function Section({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-28">
      <h2 className="mb-4 border-b border-line pb-2 font-serif text-2xl font-semibold">{title}</h2>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

function FactRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[160px,1fr] sm:gap-4">
      <p className="text-xs font-bold uppercase tracking-wide text-ink-faint sm:pt-0.5">{label}</p>
      <p className="text-sm leading-relaxed text-ink-soft">{children}</p>
    </div>
  );
}
