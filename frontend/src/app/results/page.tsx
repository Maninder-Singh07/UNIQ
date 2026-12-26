"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { Download, ListOrdered, PencilLine, Printer, Scale, Share2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { downloadCsv, movementTone } from "@/lib/utils";
import { isProfileComplete, useProfile } from "@/hooks/useProfile";
import { Button, buttonClasses } from "@/components/ui/Button";
import { AnalysisCard, Callout, DangerAlert, Hint, UnknownCheckNote } from "@/components/ui/Panels";
import { SavedProfiles } from "@/components/results/SavedProfiles";
import { ResultCard } from "@/components/results/ResultCard";
import { SearchSelect } from "@/components/ui/SearchSelect";
import { track } from "@/lib/analytics";
import type { RankedResult, RerankEntry, SearchResponse, StudentPayload } from "@/types/api";
import { budgetBasisLabel, budgetBasisOf, budgetFact } from "@/lib/budget";

const SORTS = ["Budget first (recommended)", "Lowest total cost", "QS rank"];
/**
 * Why eligibility could not be determined, read from the actual
 * undetermined rows. The old banner always blamed a missing English
 * score, even when the real reason was a grade rule, an unpublished
 * German level or an unpublished IELTS floor (audit item 14).
 */
function undeterminedReasons(ranked: RankedResult[]): string[] {
  const rows = ranked.filter((r) => r.eligibilityStatus === "undetermined");
  const count = (test: (r: RankedResult) => boolean) => rows.filter(test).length;
  const note = (r: RankedResult) => `${r.conditionalNote} ${r.englishDetail}`.toLowerCase();
  const parts: string[] = [];
  const add = (n: number, one: string, many: string) => {
    if (n > 0) parts.push(`${n} ${n === 1 ? one : many}`);
  };
  add(
    count((r) => /ielts floor not published|english requirement not published/.test(note(r))),
    "does not publish its exact English requirement on the page UniQ checked",
    "do not publish their exact English requirement on the page UniQ checked"
  );
  add(
    count(
      (r) =>
        r.englishStatus === "missing" &&
        !/ielts floor not published|english requirement not published/.test(note(r))
    ),
    "needs your English score before UniQ can check it",
    "need your English score before UniQ can check them"
  );
  add(
    count((r) => /grade|academic score|cgpa|percentage|class not published/.test(note(r))),
    "grade rule could not be confirmed from your profile",
    "grade rules could not be confirmed from your profile"
  );
  add(
    count((r) => /german/.test(note(r))),
    "does not publish the German level required",
    "do not publish the German level required"
  );
  add(
    count((r) => /background|credit|subject/.test(note(r))),
    "has a background or subject-credit rule to confirm",
    "have a background or subject-credit rule to confirm"
  );
  if (parts.length === 0 && rows.length > 0) {
    parts.push(
      `${rows.length} ${rows.length === 1 ? "programme has" : "programmes have"} one requirement still to confirm`
    );
  }
  return parts;
}

type EmptyCause = {
  title: string;
  body: string;
  showBroader: boolean;
  showExcluded: boolean;
};

/**
 * Empty results have different causes and need different advice
 * (audit item 9). English advice only appears when excluded rows
 * actually failed on English.
 */
function emptyCause(data: SearchResponse, profile: StudentPayload): EmptyCause {
  const note = `${data.courseNote ?? ""} ${data.searchNote ?? ""}`.trim();
  const lower = note.toLowerCase();
  if (data.courseSupported === false) {
    return {
      title: "This course is not covered yet",
      body:
        data.courseNote ||
        "UniQ does not have checked data for this course yet, so no shortlist was made. Try a related course name, or check the sample report to see what UniQ covers.",
      showBroader: false,
      showExcluded: false,
    };
  }
  if (/budget/.test(lower)) {
    return {
      title: "Check your budget figure",
      body: `${note} Your budget is currently stated as ${budgetFact(profile)}. If that figure is a total for the whole course, set the budget basis to Total for whole course in your profile.`,
      showBroader: false,
      showExcluded: false,
    };
  }
  if (/intake|academic|grade|score|backlog|english score must/.test(lower)) {
    return {
      title: "One detail needs fixing",
      body: note || "Check the details in your profile, then run the search again.",
      showBroader: false,
      showExcluded: false,
    };
  }
  const excluded = data.excluded;
  if (excluded.length > 0) {
    const failures = excluded.flatMap((e) => e.failures);
    const englishFailures = failures.filter((f) =>
      /english|ielts|toefl|pte|duolingo/i.test(f)
    ).length;
    const otherFailures = failures.length - englishFailures;
    if (englishFailures > 0 && otherFailures === 0) {
      return {
        title: "No universities currently eligible",
        body: `Every university matching your filters was blocked on English. Adding or improving your English score is the step that changes this list. Each gap is named below.`,
        showBroader: true,
        showExcluded: true,
      };
    }
    return {
      title: "No universities currently eligible",
      body:
        englishFailures > 0
          ? `Your profile does not meet the mandatory requirements at the ${excluded.length} universities matching your filters. Some gaps are about English and some are not. Each one is named below, so fix the blocker that applies to the universities you want.`
          : `Your profile does not meet the mandatory requirements at the ${excluded.length} universities matching your filters. The blockers are named below.`,
      showBroader: true,
      showExcluded: true,
    };
  }
  if (/no universities|degree|country|programs|programmes/.test(lower)) {
    return {
      title: "Nothing matches this combination yet",
      body:
        note ||
        "No programmes in UniQ data match this course, level and destination together. Widening the destination or level is the step that changes this.",
      showBroader: true,
      showExcluded: false,
    };
  }
  return {
    title: "No matches to show",
    body:
      note ||
      "UniQ found nothing to rank for this profile. Check the course, destination and level in your profile, then try again.",
    showBroader: true,
    showExcluded: false,
  };
}


/**
 * Results — restructured: a sticky profile-summary sidebar on the left
 * (see & edit what drives the ranking), the ranked list on the right,
 * and a floating compare tray that slides up as universities are picked.
 */
export default function ResultsPage() {
  const router = useRouter();
  const { profile, update, compareKeys, toggleCompare, clearCompare, hydrated } = useProfile();
  const [sort, setSort] = useState(SORTS[0]);
  const [rerankEntries, setRerankEntries] = useState<RerankEntry[] | null>(null);
  const [rerankError, setRerankError] = useState<string | null>(null);
  const [shareNote, setShareNote] = useState("");

  // Fix: always open this page from the very top (browser scroll
  // restoration otherwise lands mid-page after navigation).
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  const ready = hydrated && isProfileComplete(profile);
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["search", profile],
    queryFn: () => api.search(profile),
    enabled: ready,
  });

  const rerank = useMutation({
    mutationFn: () =>
      api.rerank({
        ...profile,
        rankedKeys: (data?.ranked ?? []).slice(0, 10).map((r) => r.university.key),
      }),
    onSuccess: (res) => {
      setRerankError(null);
      setRerankEntries(res.entries);
      // The results render in the main column — take the student there.
      setTimeout(() => {
        document.getElementById("rerank-results")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    },
    onError: () => {
      setRerankEntries(null);
      setRerankError(
        "Re-ordering did not respond. Your shortlist is unchanged. Try again in a minute."
      );
    },
  });

  useEffect(() => { if (data) track("search_completed", { verified: data.verifiedCount ?? 0, within: data.nWithinBudget }); }, [data]);
  const ordered = useMemo(() => {
    const ranked = data?.ranked ?? [];
    if (sort === "Lowest total cost")
      return [...ranked].sort((a, b) => {
        const av = a.verified?.totalProgrammeInr ?? null;
        const bv = b.verified?.totalProgrammeInr ?? null;
        if (av !== null && bv !== null) return av - bv;
        if (av !== null) return -1;
        if (bv !== null) return 1;
        return a.university.totalCostUsdPerYear - b.university.totalCostUsdPerYear;
      });
    if (sort === "QS rank")
      return [...ranked].sort((a, b) => (a.university.qsRank ?? 9999) - (b.university.qsRank ?? 9999));
    return ranked;
  }, [data, sort]);

  const rankByKey = useMemo(
    () => new Map(ordered.map((r, i) => [r.university.key, i + 1])),
    [ordered]
  );
  const selectedResults = useMemo(
    () => (data?.ranked ?? []).filter((r) => compareKeys.includes(r.university.key)),
    [data, compareKeys]
  );
  // Tray chips for every selected key, even ones absent from current results.
  const trayItems = compareKeys.map((key) => ({
    key,
    name:
      selectedResults.find((r) => r.university.key === key)?.university.name ?? key,
  }));

  // Re-rank output is only valid for the profile it was computed from.
  useEffect(() => {
    setRerankEntries(null);
    setRerankError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(profile)]);

  if (hydrated && !ready) {
    return (
      <div className="panel mx-auto max-w-md p-10 text-center">
        <p className="font-serif text-2xl font-semibold">Let&apos;s start with your details</p>
        <p className="mt-2 text-sm leading-relaxed text-ink-soft">
          We need your course, budget and scores before we can match universities.
        </p>
        <Link href="/" className={buttonClasses("primary", "mt-6")}>
          Tell us about yourself
        </Link>
      </div>
    );
  }

  if (isLoading || !hydrated) {
    return (
      <div className="grid gap-8 lg:grid-cols-[4fr,8fr]">
        <div className="skeleton h-72" />
        <div className="space-y-4">
          {[...Array(3)].map((_, i) => (
            <div key={i} className="skeleton h-48" />
          ))}
          <p className="text-center text-sm text-ink-faint" role="status" aria-live="polite">
            Checking requirements and ranking your matches…
          </p>
        </div>
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="panel mx-auto max-w-md p-10 text-center">
        <p className="font-serif text-2xl font-semibold">That didn&apos;t work — but nothing was lost</p>
        <p className="mt-2 text-sm text-ink-soft">
          The recommendation service did not respond. It may be waking up. Wait a few seconds, then try again.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <Button variant="primary" onClick={() => refetch()}>
            Try again
          </Button>
          <Link href="/" className={buttonClasses("outline")}>
            Edit your profile
          </Link>
        </div>
      </div>
    );
  }

  const { ranked, excluded, budgetCheck } = data;
  const top = ranked[0];
  const basis = budgetBasisOf(profile);
  const basisWords = budgetBasisLabel(basis);
  const undeterminedParts = undeterminedReasons(ranked);
  const undeterminedRows = ranked.filter((r) => r.eligibilityStatus === "undetermined");
  const firstOpen = undeterminedRows[0];
  const needsEnglishFromUser = ranked.some(
    (r) =>
      r.eligibilityStatus === "undetermined" &&
      r.englishStatus === "missing" &&
      !/not published/i.test(`${r.conditionalNote} ${r.englishDetail}`)
  );
  const empty = ranked.length === 0 ? emptyCause(data, profile) : null;

  const profileFacts: [string, string][] = [
    ["Course", `${profile.targetCourse} · ${profile.degreeLevel}`],
    ["Intake", profile.intakeSession],
    ["Budget", budgetFact(profile)],
    ["Score", `${profile.gradingValue} (${profile.gradingSystem})`],
    ["Destinations", profile.preferredCountries.join(", ") || "All countries"],
    ...(profile.preferredCity ? ([["City", profile.preferredCity]] as [string, string][]) : []),
  ];

  return (
    <div className="grid min-w-0 items-start gap-8 lg:grid-cols-[4fr,8fr]">
      {/* ---------- sticky profile sidebar ---------- */}
      <aside className="min-w-0 space-y-4 lg:sticky lg:top-24">
        <section className="panel p-5">
          <div className="flex items-center justify-between">
            <h2 className="font-serif text-lg font-semibold">Your profile</h2>
            <Link href="/" className={buttonClasses("link", "min-h-[44px] px-2 py-0 text-xs")} aria-label="Edit your profile">
              <PencilLine className="h-3.5 w-3.5" aria-hidden /> Edit
            </Link>
          </div>
          <dl className="mt-3 space-y-2.5">
            {profileFacts.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 border-b border-line pb-2 text-sm last:border-0">
                <dt className="flex-none font-semibold text-ink-faint">{k}</dt>
                <dd className="min-w-0 break-words text-right text-ink">{v}</dd>
              </div>
            ))}
          </dl>
        </section>

        <SavedProfiles />
        <section className="panel p-5">
          <h3 className="font-serif text-lg font-semibold">Have one university in mind?</h3>
          <p className="mt-1.5 text-xs leading-relaxed text-ink-soft">
            Search it by name for checked programmes, eligibility match and the full cost
            breakup, or ask the UniQ pilot a question with sources shown.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Link href="/universities" className={buttonClasses("soft", "flex-1")}>
              Search a university
            </Link>
            <Link href="/ask" className={buttonClasses("outline", "flex-1")}>
              Ask UniQ
            </Link>
          </div>
        </section>
        <section className="panel p-5">
          <h3 className="font-serif text-lg font-semibold">Reading your list</h3>
          <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
            {[
              [String(data.nEligible), "eligible"],
              [String(data.nConditional + data.nUndetermined), "to verify"],
              [String(data.nExcluded ?? excluded.length), "excluded"],
            ].map(([n, label]) => (
              <div key={label} className="well p-3">
                <dt className="sr-only">{label}</dt>
                <dd className="font-serif text-2xl font-bold">{n}</dd>
                <dd className="text-[11px] font-semibold uppercase tracking-wide text-ink-faint">{label}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-xs leading-relaxed text-ink-faint">
            Requirements are checked before anything is ranked — excluded universities receive no score.
          </p>
        </section>

        <section className="panel p-5">
          <h3 className="flex items-center gap-2 font-serif text-lg font-semibold">
            <ListOrdered className="h-4 w-4 text-blue" aria-hidden /> Re-order shortlist
            (rules-based)
          </h3>
          <p className="mt-1.5 text-xs leading-relaxed text-ink-soft">
            Fixed rules reorder your top ten using your notes, unmet requirements and shortlist
            balance. No AI model and no counsellor reads your profile. The reason for every move
            is shown.
          </p>
          <Button
            variant="primary"
            className="mt-3 w-full"
            loading={rerank.isPending}
            disabled={!(data?.ranked.length)}
            onClick={() => rerank.mutate()}
          >
            Re-order my top ten
          </Button>
          {rerankError && (
            <p className="mt-2 rounded-lg bg-red-wash px-3 py-2 text-xs font-medium text-red">
              {rerankError}
            </p>
          )}
        </section>
      </aside>

      {/* ---------- main column ---------- */}
      <div className="min-w-0 space-y-5 pb-24">
        {data.nUndetermined > 0 && undeterminedParts.length > 0 && firstOpen && (
          <UnknownCheckNote
            title={
              undeterminedRows.length === 1
                ? `One check is still open for ${firstOpen.university.name}`
                : `${undeterminedRows.length} programmes have one check still open`
            }
            actionLabel={
              needsEnglishFromUser
                ? "Add your English score"
                : "Check the official programme page"
            }
            actionHref={
              needsEnglishFromUser
                ? "/"
                : firstOpen.verified?.sourceUrl || firstOpen.university.officialUrl
            }
            actionExternal={!needsEnglishFromUser}
            detail={
              <>
                <p>
                  {undeterminedParts.join("; ")}.{" "}
                  {undeterminedRows.length === 1
                    ? "It stays in your list as not confirmed yet, not as eligible, and is ranked cautiously."
                    : "They stay in your list as not confirmed yet, not as eligible, and are ranked cautiously."}
                </p>
                <ul className="mt-2 space-y-1.5">
                  {undeterminedRows.map((r) => (
                    <li key={r.university.key} className="break-words">
                      <span className="font-semibold text-ink">{r.university.name}</span>
                      {r.conditionalNote ? `: ${r.conditionalNote}` : ""}
                    </li>
                  ))}
                </ul>
              </>
            }
          >
            {needsEnglishFromUser
              ? "UniQ needs your English score to finish this check. Until then it is not confirmed eligible."
              : "UniQ could not confirm one requirement from the details available. Until it is confirmed, this is not shown as eligible."}
          </UnknownCheckNote>
        )}
      {budgetCheck.level === "unrealistic" && (
          <DangerAlert title="Your budget looks too low for this selection">
            {budgetCheck.message}
          </DangerAlert>
        )}
        {budgetCheck.level === "tight" && <Callout>{budgetCheck.message}</Callout>}
        {ranked.length > 0 && data.nWithinBudget === 0 && (
          <section className="panel p-4" aria-label="Budget options">
            <h2 className="font-serif text-lg font-semibold">No budget match in this selection</h2>
            <p className="mt-1 text-sm leading-relaxed text-ink-soft">
              Your budget is <b>{budgetFact(profile)}</b>. Modelled costs are tuition plus living estimates, not official fees. If this amount is for the whole course, switch the basis. Germany, UK, Canada, Australia, Ireland, Netherlands, France and Italy include UniQ checked programmes and are often cheaper than the USA.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button variant="primary" onClick={() => update({ preferredCountries: Array.from(new Set([...profile.preferredCountries, "Germany", "United Kingdom", "Canada"])) })}>Add Germany + UK + Canada</Button>
              {basis === "yearly" && <Button variant="outline" onClick={() => update({ budgetBasis: "total" })}>This budget is total, not yearly</Button>}
              <Link href="/" className={buttonClasses("outline")}>Edit budget</Link>
            </div>
          </section>
        )}
        {ranked.length > 0 && data.courseSupported === false && data.courseNote && (
          <Callout>{data.courseNote}</Callout>
        )}
        {data.fallbackAll && (
          <Callout>
            Nothing matched your course name specifically — showing the full database instead.
          </Callout>
        )}
        {data.allowBroader && <Hint>Broader search active — country, city and degree filters are relaxed.</Hint>}
        {ranked.length > 0 && data.searchNote && <Hint>{data.searchNote}</Hint>}

        {ranked.length === 0 && empty ? (
          <>
            <DangerAlert title={empty.title}>{empty.body}</DangerAlert>
            <div className="flex flex-wrap gap-3">
              <Link href={/backlog/i.test(empty.body) ? "/?focus=backlogs#profile-wizard" : "/"} className={buttonClasses("primary")}>
                {/backlog/i.test(empty.body) ? "Fix backlogs" : "Edit your profile"}
              </Link>
              <Link href="/sample" className={buttonClasses("outline")}>
                See the sample report
              </Link>
            </div>
            {empty.showExcluded && (
            <ul className="space-y-2">
              {excluded.slice(0, 15).map((e) => (
                <li key={e.university.key} className="panel flex items-start gap-3 p-4">
                  <span className="tag tag-red flex-none">Not eligible</span>
                  <div>
                    <p className="text-sm font-semibold">
                      {e.university.name}{" "}
                      <span className="font-normal text-ink-faint">
                        ({e.university.city}, {e.university.country})
                      </span>
                    </p>
                    <p className="mt-1 text-xs text-ink-soft">{e.failures.join(" · ")}</p>
                  </div>
                </li>
              ))}
            </ul>
            )}
            {empty.showBroader && !data.allowBroader && (
              <Button variant="primary" className="w-full" onClick={() => update({ allowBroader: true })}>
                Search more broadly (relax country, city and degree filters)
              </Button>
            )}
          </>
        ) : (
          <>
            <AnalysisCard
              title="Your review, in brief"
              foot={`Requirements were checked before ranking. Costs are ${data.costEstimateNote ?? "rough estimates; confirm on the official course page."}`}
            >
              After the mandatory eligibility check,{" "}
              <b>{data.nRanked ?? ranked.length}</b> of{" "}
              <b>{(data.nRanked ?? ranked.length) + (data.nExcluded ?? excluded.length)}</b>{" "}
              matching programs remain
              {data.truncated && (data.nRanked ?? 0) > ranked.length
                ? ` — showing the top ${ranked.length} below`
                : ""}
              .{" "}
              {data.nWithinBudget > 0 ? (
                <>
                  <b>{top.university.name}</b> leads the budget-first list
                  ({top.fitLabel.toLowerCase()}).
                </>
              ) : (
                <>The over-budget options below are for planning only.</>
              )}{" "}
              No admission percentage is shown:
              it would be a guess dressed as a number.
              {data.nWithinBudget === 0 && (
                <>
                  {" "}
                  <b>None of these fit your budget ({basisWords})</b>. The cheapest (
                  {data.cheapestName}) costs about <b>{data.budgetFloorDisplay} per year</b>{" "}
                  all-in
                  {basis === "total"
                    ? ", and your budget was stated as a total for the whole course"
                    : ""}
                  . The cards below are labelled plainly, not presented as budget matches.
                </>
              )}
            </AnalysisCard>

            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h1 className="font-serif text-3xl font-semibold tracking-tight" aria-live="polite">
                  {data.nRanked ?? ranked.length} universities worth your attention
                </h1>
                <p className="mt-1 text-sm text-ink-soft">
                  Matched to your course, destination and level. Your budget is{" "}
                  <b>{budgetFact(profile)}</b>, and budget status below uses that basis. Within
                  budget first, over budget separated and labelled.
                  {data.truncated && (data.nRanked ?? 0) > ranked.length
                    ? ` Showing the top ${ranked.length}.`
                    : ""}
                </p>
              </div>
              <SearchSelect
                value={sort}
                onChange={setSort}
                options={SORTS}
                placeholder="Sort by"
                ariaLabel="Sort results"
                searchable={false}
                compact
                className="w-full sm:w-64"
              />
            </div>

            {(data.verifiedNote || data.verifiedCount !== undefined) && (
              <div className="flex items-center gap-3" role="separator" aria-label="Verified programmes">
                <span className="h-px flex-1 bg-line" aria-hidden />
                <p className="max-w-xl text-center text-xs font-semibold leading-relaxed text-ink-soft">
                  {data.verifiedNote ??
                    `${data.verifiedCount} programme${data.verifiedCount === 1 ? "" : "s"} checked on official programme pages`}
                  {data.verifiedNote &&
                  data.verifiedCount !== undefined &&
                  !data.verifiedNote.includes(String(data.verifiedCount))
                    ? ` · ${data.verifiedCount} checked`
                    : ""}
                </p>
                <span className="h-px flex-1 bg-line" aria-hidden />
              </div>
            )}

            {sort === SORTS[0] ? (
              <>
                {(
                  [
                    [
                      `Within your budget (${basisWords})`,
                      ordered.filter((r) => r.budgetStatus === "within"),
                    ],
                    [
                      `Over your budget (${basisWords}), shown separately, not as matches`,
                      ordered.filter((r) => r.budgetStatus !== "within"),
                    ],
                  ] as const
                )
                  .filter(([, group]) => group.length > 0)
                  .map(([heading, group]) => (
                    <section key={heading} aria-label={heading}>
                      <h2 className="mb-3 font-serif text-xl font-semibold">{heading}</h2>
                      {group.map((r) => (
                        <ResultCard
                          key={r.university.key}
                          rank={rankByKey.get(r.university.key) ?? 0}
                          result={r}
                        />
                      ))}
                    </section>
                  ))}
              </>
            ) : (
              <AnimatePresence>
                {ordered.map((r, i) => (
                  <motion.div
                    key={r.university.key}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.25, delay: Math.min(i * 0.03, 0.24) }}
                  >
                    <ResultCard rank={i + 1} result={r} />
                  </motion.div>
                ))}
              </AnimatePresence>
            )}

            {rerankEntries && (
              <section className="panel p-6">
                <h3 id="rerank-results" className="scroll-mt-28 font-serif text-xl font-semibold">
                  Re-ordered shortlist (rules-based)
                </h3>
                <ol className="mt-3 space-y-2">
                  {rerankEntries.map((e) => (
                    <li key={`${e.newRank}-${e.name}`} className="flex items-start gap-3 well p-3.5">
                      <span className={`w-10 flex-none font-serif text-sm font-bold ${movementTone(e.movement)}`}>
                        {e.movement}
                      </span>
                      <div>
                        <p className="text-sm font-semibold">
                          #{e.newRank} · {e.name}{" "}
                          <span className="font-normal text-ink-faint">(was #{e.oldRank})</span>
                        </p>
                        <p className="mt-0.5 text-xs leading-relaxed text-ink-soft">{e.reason}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            )}

            {excluded.length > 0 && (
              <details className="panel p-5">
                <summary className="cursor-pointer font-serif text-lg font-semibold">
                  Not currently eligible ({excluded.length}) — see what&apos;s blocking each
                </summary>
                <ul className="mt-4 space-y-2.5">
                  {excluded.map((e) => (
                    <li key={e.university.key} className="flex items-start gap-3 border-b border-line pb-2.5 last:border-0">
                      <span className="tag tag-red flex-none">Not eligible</span>
                      <div>
                        <p className="text-sm font-semibold">{e.university.name}</p>
                        <p className="mt-0.5 text-xs text-ink-soft">{e.failures.join(" · ")}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </details>
            )}

            <section className="panel p-5" aria-label="Deadline and intake tracker">
              <h2 className="font-serif text-lg font-semibold">Deadline and intake tracker</h2>
              <p className="mt-1 text-xs text-ink-soft">Verified programmes only. Window text is from the official page check; confirm before applying.</p>
              {ordered.some((r) => r.verified) ? (
              <ul className="mt-3 space-y-2 text-sm">
                {ordered.filter((r) => r.verified).slice(0, 8).map((r) => (
                  <li key={r.university.key} className="flex flex-wrap justify-between gap-2 border-b border-line pb-2 last:border-0">
                    <span className="font-semibold">{r.university.name}</span>
                    <span className="text-ink-soft">{r.verified?.intakes.join(", ") || "Intake not published"} · {r.verified?.applicationWindow || "Window not published"}</span>
                  </li>))}
              </ul>
              ) : (
                <p className="mt-3 text-sm text-ink-soft">
                  No verified programmes in this list yet, so there are no checked intake windows to show. Confirm deadlines on each official course page.
                </p>
              )}
            </section>
            <div className="flex flex-wrap gap-3">
              <Button className="flex-1" onClick={() => { track("report_print"); window.print(); }}><Printer className="h-4 w-4" /> Print / save report (PDF)</Button>
              <Button className="flex-1" onClick={async () => {
                track("report_share");
                const text = ordered.slice(0, 5).map((r, i) => `${i + 1}. ${r.university.name}: ${r.verified?.totalProgrammeDisplay ?? r.totalDisplay}, ${r.eligibilityStatus}, budget ${r.budgetStatus} (${basisWords})`).join("\n");
                const payload = { title: "UniQ shortlist", text: `My UniQ shortlist (eligibility and budget checked first). Budget: ${budgetFact(profile)}.\n${text}`, url: "https://uniq-blush.vercel.app" };
                try {
                  if (navigator.share) { await navigator.share(payload); setShareNote(""); }
                  else { await navigator.clipboard.writeText(`${payload.text}\n${payload.url}`); setShareNote("Shortlist copied — paste it anywhere to share."); }
                } catch (e) {
                  // User cancelling the share sheet is not an error.
                  if (e instanceof Error && e.name === "AbortError") return;
                  setShareNote("Sharing was blocked by this browser. Use Print / save report or Download shortlist instead.");
                }
              }}><Share2 className="h-4 w-4" aria-hidden /> Share top 5</Button>
              <Button className="flex-1" onClick={() => {
                track("report_share_whatsapp");
                const text = ordered.slice(0, 5).map((r, i) => `${i + 1}. ${r.university.name}: ${r.verified?.totalProgrammeDisplay ?? r.totalDisplay}, ${r.eligibilityStatus}, budget ${r.budgetStatus} (${basisWords})`).join("\n");
                const message = `My UniQ shortlist (eligibility and budget checked first, no admission promise). Budget: ${budgetFact(profile)}.\n${text}\nTry it: https://uniq-blush.vercel.app/sample`;
                window.open(`https://wa.me/?text=${encodeURIComponent(message)}`, "_blank", "noreferrer");
              }}><Share2 className="h-4 w-4" aria-hidden /> WhatsApp top 5</Button>
            </div>
            {shareNote && <p className="text-sm font-medium text-ink-soft" role="status">{shareNote}</p>}
            <Button
              className="w-full"
              onClick={() => { track("report_csv");
                downloadCsv(
                  "university_shortlist.csv",
                  ordered.map((r, i) => ({
                    Rank: i + 1,
                    University: r.university.name,
                    Country: r.university.country,
                    City: r.university.city,
                    "QS Rank (approx, unverified)": r.university.qsRank ?? "Not Available",
                    "Match label": r.fitLabel,
                    Eligibility: r.eligibilityStatus,
                    "Your budget": budgetFact(profile),
                    "Budget basis": basisWords,
                    "Budget status": r.budgetNote || r.budgetStatus,
                    "Tuition/yr (rough estimate)": r.tuitionDisplay,
                    "Living/yr (rough estimate)": r.livingDisplay,
                    "Cost note": r.costEstimateNote,
                    Verified: r.verified ? `Checked ${r.verified.checkedOn}` : "Estimate, not verified",
                    "Total programme": r.verified?.totalProgrammeDisplay ?? r.totalDisplay,
                    "Application window": r.verified?.applicationWindow ?? "Not published",
                    "Official page": r.verified?.sourceUrl ?? r.university.officialUrl,
                  }))); }}
            >
              <Download className="h-4 w-4" /> Download shortlist (CSV)
            </Button>
          </>
        )}
      </div>

      {/* ---------- floating compare tray ---------- */}
      <AnimatePresence>
        {compareKeys.length > 0 && (
          <motion.div
            initial={{ y: 90, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 90, opacity: 0 }}
            transition={{ duration: 0.25, ease: "easeOut" }}
            className="fixed inset-x-0 bottom-0 z-30"
          >
            <div className="mx-3 mb-[max(1rem,env(safe-area-inset-bottom))] flex max-w-shell flex-wrap items-center gap-3 rounded-lg border border-line bg-card/95 px-4 py-3.5 shadow-tray sm:mx-auto sm:w-fit sm:px-5">
              <Scale className="h-5 w-5 flex-none text-blue" aria-hidden />
              <div className="flex flex-wrap items-center gap-1.5">
                {trayItems.map((r) => (
                  <button
                    key={r.key}
                    onClick={() => toggleCompare(r.key)}
                    className="tag tag-blue group min-h-[44px] px-3"
                    title="Remove from comparison"
                    aria-label={`Remove ${r.name} from comparison`}
                  >
                    {r.name.length > 26 ? r.name.slice(0, 24) + "…" : r.name}
                    <X className="h-3 w-3 opacity-60 group-hover:opacity-100" aria-hidden />
                  </button>
                ))}
              </div>
              <Button variant="link" className="min-h-[44px] flex-none px-2 py-0 text-xs" onClick={clearCompare}>
                Clear
              </Button>
              <Button
                variant="primary"
                className="min-h-[44px] flex-none px-4 py-2"
                disabled={compareKeys.length < 2}
                onClick={() => router.push("/compare")}
              >
                Compare {compareKeys.length >= 2 ? `(${compareKeys.length})` : ": pick 2+"}
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
