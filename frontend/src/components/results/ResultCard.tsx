"use client";

import { useState } from "react";
import Link from "next/link";
import { Plus, Check, Sparkles, FileCheck, Send, BadgeCheck, ExternalLink } from "lucide-react";
import dynamic from "next/dynamic";
import { useProfile } from "@/hooks/useProfile";
import { Button, buttonClasses } from "@/components/ui/Button";
import { CorrectionReport } from "@/components/results/CorrectionReport";
// Heavy overlays load only when opened: SopFlow + VerifyFlow were
// statically imported by every result card, inflating the results
// bundle for students who never open them.
const SopFlow = dynamic(
  () => import("@/components/sop/SopFlow").then((m) => m.SopFlow),
  { ssr: false }
);
const DocumentReadinessChecklist = dynamic(
  () =>
    import("@/components/verify/DocumentReadinessChecklist").then(
      (m) => m.DocumentReadinessChecklist
    ),
  { ssr: false }
);
const ApplyDemoDialog = dynamic(
  () => import("@/components/results/DemoDialogs").then((m) => m.ApplyDemoDialog),
  { ssr: false }
);
import { BudgetTag, EnglishTag, FitBlock, Logo, Tag, UndeterminedTag, flagOf } from "@/components/university/Bits";
import { CostBreakup } from "@/components/university/CostBreakup";
import { EligibilityMatch } from "@/components/university/EligibilityMatch";
import type { RankedResult, VerifiedInfo } from "@/types/api";

const NOT_PUBLISHED = "Not published";

function orNotPublished(value: string | null | undefined): string {
  return value && value.trim() ? value : NOT_PUBLISHED;
}

function joinOrNotPublished(values: string[] | undefined): string {
  const clean = (values ?? []).map((v) => v.trim()).filter(Boolean);
  return clean.length ? clean.join(", ") : NOT_PUBLISHED;
}

function formatInr(amount: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(amount);
}

function apsLabel(apsRequired: VerifiedInfo["apsRequired"]): string {
  if (apsRequired === null || apsRequired === undefined || apsRequired === "") return NOT_PUBLISHED;
  if (typeof apsRequired === "boolean") return apsRequired ? "Yes" : "No";
  return apsRequired;
}

/**
 * Verified-depth panel: everything here comes from the official
 * programme page check. Anything the page does not publish is shown
 * as "Not published" — no synthesized placement/QS/co-op rows and
 * no admission chance percentage.
 */
function VerifiedPanel({ verified }: { verified: VerifiedInfo }) {
  const v = verified;
  const costRows: [string, string][] = [
    ["Tuition", orNotPublished(v.tuitionDisplay)],
    ["Living", orNotPublished(v.livingDisplay)],
    ["Total programme", orNotPublished(v.totalProgrammeDisplay)],
    ...(v.perYearInr !== null
      ? ([["Per year", formatInr(v.perYearInr)]] as [string, string][])
      : []),
    ...(v.totalProgrammeInr !== null && !v.totalProgrammeDisplay
      ? ([["Total programme (INR)", formatInr(v.totalProgrammeInr)]] as [string, string][])
      : []),
  ];
  const detailRows: [string, string][] = [
    ["Duration", orNotPublished(v.durationLabel)],
    ["Language", orNotPublished(v.language)],
    ["German level", orNotPublished(v.germanLevel)],
    ["Conversion course", v.conversionCourse ? "Yes" : "No"],
    ["Grade rule", orNotPublished(v.gradeRule)],
    ["IELTS", v.ieltsOverall !== null ? `IELTS ${v.ieltsOverall} overall` : NOT_PUBLISHED],
    ["Other tests", joinOrNotPublished(v.otherTests)],
    ["Intakes", joinOrNotPublished(v.intakes)],
    ["Application route", orNotPublished(v.applicationRoute)],
    ["APS required", apsLabel(v.apsRequired)],
    ["Application window", orNotPublished(v.applicationWindow)],
    ["Next recheck", orNotPublished(v.nextRecheckDue)],
  ];
  const conditions = (v.conditions ?? []).map((c) => c.trim()).filter(Boolean);
  const unknowns = (v.unknowns ?? []).map((c) => c.trim()).filter(Boolean);

  return (
    <section
      aria-label="Checked on the official programme page"
      className="well mt-4 p-4"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Tag className="tag-green">
          <BadgeCheck className="h-3.5 w-3.5" aria-hidden />
          Checked on official page, {v.checkedOn}
        </Tag>
        {v.status && v.status.toLowerCase() !== "verified" && (
          <Tag className="tag-amber">{v.status}</Tag>
        )}
        {v.confidence && <Tag className="tag-blue">Confidence: {v.confidence}</Tag>}
        {v.stale && <Tag className="tag-amber">Recheck overdue</Tag>}
      </div>
      {v.stale && v.staleNote && (
        <p className="mt-2 text-xs font-medium leading-relaxed text-amber">{v.staleNote}</p>
      )}
      {v.confidenceReason && (
        <p className="mt-2 text-xs leading-relaxed text-ink-soft">{v.confidenceReason}</p>
      )}
      {v.sourceUrl && (
        <p className="mt-2 text-xs">
          <a
            href={v.sourceUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 font-semibold text-blue-deep underline underline-offset-2 hover:no-underline"
          >
            Official programme page <ExternalLink className="h-3 w-3" aria-hidden />
          </a>
        </p>
      )}

      <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-2 border-t border-line pt-3 text-sm">
        {costRows.map(([k, value]) => (
          <div key={k} className="flex items-baseline gap-2">
            <dt className="text-xs font-semibold uppercase tracking-wide text-ink-faint">{k}</dt>
            <dd className="font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {v.rateNote && (
        <p className="mt-2 text-xs leading-relaxed text-ink-faint">{v.rateNote}</p>
      )}

      <dl className="mt-3 grid gap-x-8 gap-y-2 border-t border-line pt-3 text-sm sm:grid-cols-2">
        {detailRows.map(([k, value]) => (
          <div key={k} className="flex items-baseline gap-2">
            <dt className="w-32 flex-none text-xs font-semibold uppercase tracking-wide text-ink-faint">
              {k}
            </dt>
            <dd className="min-w-0 font-medium">{value}</dd>
          </div>
        ))}
      </dl>

      {conditions.length > 0 && (
        <div className="mt-3 border-t border-line pt-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-ink-faint">Conditions</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm leading-relaxed text-ink-soft">
            {conditions.map((condition) => (
              <li key={condition}>{condition}</li>
            ))}
          </ul>
        </div>
      )}
      {unknowns.length > 0 && (
        <p className="mt-3 text-xs leading-relaxed text-ink-faint">
          Not published: {unknowns.join(", ")}
        </p>
      )}
    </section>
  );
}

/**
 * Result card — glass panel with hover elevation + glow, colored status
 * rail, serif grade block, country flag, pull-quote headline. The rail
 * and tags surface the 4-state eligibility verdict at a glance.
 *
 * Verified programmes (checked on the official page) link straight to
 * that page — there is no UniQ detail page for them — and hide the
 * synthesized QS/co-op/placement rows.
 */
export function ResultCard({ rank, result }: { rank: number; result: RankedResult }) {
  const { compareKeys, toggleCompare, profile } = useProfile();
  const u = result.university;
  const verified = result.verified ?? null;
  const officialUrl = verified?.sourceUrl || u.officialUrl;
  const selected = compareKeys.includes(u.key);
  const [demo, setDemo] = useState<"apply" | null>(null);
  const [sopOpen, setSopOpen] = useState(false);
  const [verifyOpen, setVerifyOpen] = useState(false);
  // Unknown (undetermined) gets the calm accent rail, not amber:
  // a check still open is not a warning. Amber stays for conditional.
  const rail =
    result.eligibilityStatus === "ineligible"
      ? "bg-red"
      : result.eligibilityStatus === "conditional"
        ? "bg-amber"
        : result.eligibilityStatus === "undetermined"
          ? "bg-blue"
          : "bg-green";
  const subtitle = [
    `${u.city}, ${u.country}`,
    u.institutionType,
    u.degreeLevel,
    u.courseName,
  ]
    .map((part) => part?.trim())
    .filter(Boolean)
    .join(" · ");

  return (
    <article className="panel panel-hover relative mb-4 min-w-0 overflow-hidden pl-1.5">
      <span className={`absolute inset-y-0 left-0 w-1.5 ${rail}`} aria-hidden />
      <div className="p-5 sm:p-6">
        <div className="flex min-w-0 flex-wrap items-start gap-3 sm:flex-nowrap sm:gap-4">
          <span className="w-8 flex-none font-serif text-[32px] sm:w-12 sm:text-[44px] font-semibold leading-none text-blue/70">{rank}</span>
          <Logo university={u} />
          <div className="min-w-[220px] flex-1 basis-[220px]">
            <h3 className="font-serif text-xl font-semibold leading-snug">
              {verified ? (
                <a
                  href={officialUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="hover:text-blue-deep hover:underline underline-offset-4"
                >
                  {u.name}
                </a>
              ) : (
                <Link
                  href={`/university/${encodeURIComponent(u.key)}`}
                  className="hover:text-blue-deep hover:underline underline-offset-4"
                >
                  {u.name}
                </Link>
              )}
            </h3>
            <p className="mt-0.5 text-[13px] text-ink-faint">
              <span aria-hidden>{flagOf(u.country)}</span> {subtitle}
            </p>
          </div>
          <FitBlock label={result.fitLabel} />
        </div>

        {result.headline && (
          <blockquote className="mt-4 border-l border-blue/50 pl-4 font-serif text-[15px] italic leading-relaxed text-ink-soft">
            {result.headline}
          </blockquote>
        )}

        <div className="mt-4 flex flex-wrap gap-1.5">
          <EnglishTag status={result.englishStatus} detail={result.englishDetail} />
          {result.eligibilityStatus === "undetermined" && (
            <UndeterminedTag note={result.conditionalNote} />
          )}
          {result.eligibilityStatus === "ineligible" && (
            <Tag className="tag-red" title={result.conditionalNote}>
              Not eligible
            </Tag>
          )}
          {result.eligibilityStatus === "conditional" && (
            <Tag className="tag-amber" title={result.conditionalNote}>
              Conditional / pathway route
            </Tag>
          )}
          {verified?.courseMatch === "adjacent" && (
            <Tag className="tag-amber" title={verified?.courseMatchNote}>
              Adjacent course{verified?.courseMatchNote ? ` — ${verified?.courseMatchNote}` : ""}
            </Tag>
          )}
          {verified?.courseMatch === "exact" && <Tag className="tag-green">Exact course match</Tag>}
          <BudgetTag status={result.budgetStatus} note={result.budgetNote} basis={profile.budgetBasis === "total" ? "total" : "yearly"} />
          {!verified && u.qsRank && <Tag className="tag-blue">QS approx #{u.qsRank} (unverified)</Tag>}
          {!verified && u.internshipSupport && <Tag className="tag-green">Co-op / Internship</Tag>}
        </div>
        {result.englishStatus !== "met" && (
          <p
            className={
              result.englishStatus === "missing"
                ? "mt-2.5 rounded-lg border border-line bg-paper px-3.5 py-2 text-xs leading-relaxed text-ink-soft"
                : "mt-2.5 rounded-lg border border-amber/25 bg-amber-wash px-3.5 py-2 text-xs leading-relaxed text-amber"
            }
          >
            {result.englishDetail}
          </p>
        )}

        {verified ? (
          <><VerifiedPanel verified={verified} /><CorrectionReport programmeId={verified.programmeId} programmeName={u.name} /></>
        ) : (
          <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 border-t border-line pt-4 text-sm">
            {[
              ["Tuition", `${result.tuitionDisplay}/yr`],
              ["Living", `${result.livingDisplay}/yr`],
              ["Duration", `${u.durationYears} yrs`],
              ["Placement", "rough estimate in profile"],
            ].map(([k, v]) => (
              <div key={k} className="flex items-baseline gap-2">
                <dt className="text-xs font-semibold uppercase tracking-wide text-ink-faint">{k}</dt>
                <dd className="font-semibold">{v}</dd>
              </div>
            ))}
          </dl>
        )}

        <EligibilityMatch match={result.match} compact className="mt-4" />
        <CostBreakup
          rows={result.cost_breakup ?? result.costBreakup}
          compact
          className="mt-3"
        />

        <div className="mt-4 flex flex-wrap items-center gap-3">
          {verified ? (
            <>
            <a
              href={officialUrl}
              target="_blank"
              rel="noreferrer"
              className={buttonClasses("soft")}
              aria-label={`Official programme page for ${u.name} (opens in a new tab)`}
            >
              Official programme page <ExternalLink className="h-4 w-4" aria-hidden />
            </a>
            <Button variant={selected ? "primary" : "outline"} disabled={!selected && compareKeys.length >= 4} title={!selected && compareKeys.length >= 4 ? "Comparison is full (4) — remove one first" : undefined} onClick={() => toggleCompare(u.key)} aria-pressed={selected} aria-label={`${selected ? "Remove" : "Add"} ${u.name} ${selected ? "from" : "to"} comparison`}>
              {selected ? <><Check className="h-4 w-4" /> In your comparison</> : compareKeys.length >= 4 ? <>Compare full (4)</> : <><Plus className="h-4 w-4" /> Compare</>}
            </Button>
            </>
          ) : (
            <>
              <Link href={`/university/${encodeURIComponent(u.key)}`} className={buttonClasses("soft")}>
                Read the full profile
              </Link>
              <Button
                variant={selected ? "primary" : "outline"}
                disabled={!selected && compareKeys.length >= 4}
                title={!selected && compareKeys.length >= 4 ? "Comparison is full (4) — remove one first" : undefined}
                onClick={() => toggleCompare(u.key)}
                aria-pressed={selected}
                aria-label={`${selected ? "Remove" : "Add"} ${u.name} ${selected ? "from" : "to"} comparison`}
              >
                {selected ? (
                  <>
                    <Check className="h-4 w-4" /> In your comparison
                  </>
                ) : compareKeys.length >= 4 ? (
                  <>Compare full (4)</>
                ) : (
                  <>
                    <Plus className="h-4 w-4" /> Compare
                  </>
                )}
              </Button>
            </>
          )}
          <Button
            variant="outline"
            onClick={() => setSopOpen(true)}
          >
            <Sparkles className="h-4 w-4" /> Write my SOP
          </Button>
          <Button variant="outline" onClick={() => setVerifyOpen(true)}>
            <FileCheck className="h-4 w-4" /> Document readiness check
          </Button>
          <Button variant="primary" onClick={() => setDemo("apply")}>
            <Send className="h-4 w-4" /> Application demo
          </Button>
        </div>
        {!verified && (
          <p className="mt-3 text-xs leading-relaxed text-ink-faint">
            Costs are {result.costEstimateNote}
          </p>
        )}
        {sopOpen && <SopFlow university={u} profile={profile} onClose={() => setSopOpen(false)} />}
        {demo === "apply" && <ApplyDemoDialog result={result} profile={profile} onClose={() => setDemo(null)} />}
        {verifyOpen && (
          <DocumentReadinessChecklist
            university={u}
            profile={profile}
            onClose={() => setVerifyOpen(false)}
          />
        )}
      </div>
    </article>
  );
}
