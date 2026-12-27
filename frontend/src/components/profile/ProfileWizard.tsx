"use client";

import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Calendar,
  Check,
  GraduationCap,
  Home,
  ChevronDown,
  MapPin,
  RefreshCw,
  Target,
  Wallet,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { track } from "@/lib/analytics";
import { useProfile } from "@/hooks/useProfile";
import { Button } from "@/components/ui/Button";
import { Field, inputClass } from "@/components/ui/Field";
import { Hint } from "@/components/ui/Panels";
import { CourseAutocomplete } from "@/components/profile/CourseAutocomplete";
import { TestListEditor } from "@/components/profile/TestListEditor";
import { SearchSelect } from "@/components/ui/SearchSelect";
import type { StudentPayload } from "@/types/api";
import { budgetBasisOf, formatInr, parseBudgetToInr } from "@/lib/budget";

/**
 * The profile is now a four-step guided wizard — one topic per screen,
 * per-step validation, a visible progress rail, and every answer saved
 * as it's typed. Structurally different from the old single long form.
 */

const STEPS = ["Studies", "Money & grades", "Destination", "Tests & goals"] as const;


function futureIntakes(list: string[]): string[] {
  const month: Record<string, number> = { Spring: 0, Summer: 4, Fall: 8 };
  const now = new Date();
  const earliest = new Date(now.getFullYear(), now.getMonth() + 4, 1);
  const ok = list.filter((v) => {
    const m = v.match(/^(Spring|Summer|Fall) (\d{4})$/);
    return m && new Date(Number(m[2]), month[m[1]], 1) >= earliest;
  });
  if (ok.length) return ok;
  const out: string[] = [];
  for (let y = earliest.getFullYear(); out.length < 6; y++)
    for (const name of ["Spring", "Summer", "Fall"])
      if (new Date(y, month[name], 1) >= earliest && out.length < 6) out.push(`${name} ${y}`);
  return out;
}

export function ProfileWizard() {
  const router = useRouter();
  const { profile, update, hydrated } = useProfile();
  const [step, setStep] = useState(0);
  // Aggregate funnel start, once per browser session. No profile
  // data, no id: sessionStorage holds only a yes/no flag.
  useEffect(() => {
    try {
      if (!sessionStorage.getItem("uniq_shortlist_started")) {
        sessionStorage.setItem("uniq_shortlist_started", "1");
        track("shortlist_started", { surface: "wizard" });
      }
    } catch {
      track("shortlist_started", { surface: "wizard" });
    }
  }, []);
  const [touched, setTouched] = useState(false);
  const {
    data: meta,
    isLoading: metaLoading,
    isError: metaError,
    error: metaErrorData,
    refetch: refetchMeta,
  } = useQuery({
    queryKey: ["meta"],
    queryFn: api.meta,
    retry: 2,
    retryDelay: 1000,
  });

  // Live domain validation for the fields on screen.
  const {
    data: live,
    isFetching: liveFetching,
    isError: liveError,
    refetch: refetchLive,
  } = useQuery({
    // dependency keys for the validate query
    // eslint-disable-next-line react-hooks/exhaustive-deps
    queryKey: [
      "validate",
      profile.budgetText,
      profile.budgetBasis,
      profile.homeCountry,
      profile.gradingSystem,
      profile.gradingValue,
      profile.preferredCity,
      profile.targetCourse,
    ],
    queryFn: ({ signal }) =>
      api.validate({
        budgetText: profile.budgetText,
        budgetBasis: budgetBasisOf(profile),
        homeCountry: profile.homeCountry,
        gradingSystem: profile.gradingSystem,
        gradingValue: profile.gradingValue,
        preferredCity: profile.preferredCity,
        targetCourse: profile.targetCourse,
      }, signal),
    enabled:
      Boolean(meta) &&
      Boolean(
        profile.budgetText || profile.gradingValue || profile.preferredCity || profile.targetCourse
      ),
    staleTime: 800,
  });

  useEffect(() => setTouched(false), [step]);
  const stepHeadingRef = useRef<HTMLHeadingElement>(null);
  const firstStepRender = useRef(true);
  useEffect(() => {
    if (firstStepRender.current) {
      firstStepRender.current = false;
      return;
    }
    stepHeadingRef.current?.focus();
  }, [step]);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("focus") === "backlogs") {
      setStep(1); setTouched(true);
      setTimeout(() => document.getElementById("backlogs")?.focus(), 350);
    }
  }, []);
  const intakes = futureIntakes(meta?.intakes ?? []);
  const [intakeNotice, setIntakeNotice] = useState<string | null>(null);
  useEffect(() => {
    // A fresh profile is not pre-filled with an intake: the student
    // picks it. Only a saved intake that is no longer offered gets
    // replaced, and the student is told (audit item 26).
    if (
      intakes.length &&
      profile.intakeSession &&
      !intakes.includes(profile.intakeSession)
    ) {
      setIntakeNotice(
        `Your saved intake (${profile.intakeSession}) is no longer offered, so it was changed to ${intakes[0]}. Pick a different one below if that is wrong.`
      );
      update({ intakeSession: intakes[0] });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [meta?.intakes.join("|")]);

  const [showSlowMessage, setShowSlowMessage] = useState(false);
  useEffect(() => {
    if (!metaLoading) {
      setShowSlowMessage(false);
      return;
    }
    const id = setTimeout(() => setShowSlowMessage(true), 3000);
    return () => clearTimeout(id);
  }, [metaLoading]);

  const cityOptions = useMemo(() => {
    if (!meta) return [];
    const selected = profile.preferredCountries.length
      ? profile.preferredCountries
      : meta.countries;
    return Array.from(new Set(selected.flatMap((c) => meta.citiesByCountry[c] ?? []))).sort();
  }, [meta, profile.preferredCountries]);

  if (metaError) {
    const message =
      metaErrorData instanceof Error
        ? metaErrorData.message
        : "Could not connect to the backend API.";
    return (
      <div className="panel p-6 sm:p-8">
        <h2 className="font-serif text-2xl font-semibold">Connection problem</h2>
        <p className="mt-2 text-sm text-ink-soft">
          We could not load course and country options. Check your connection and try again. Answers
          you typed are kept in this browser only.
        </p>
        <p className="mt-3 rounded-md bg-amber-wash px-4 py-3 text-sm font-medium text-amber">
          {message}
        </p>
        <div className="mt-5 flex gap-3">
          <Button variant="primary" onClick={() => refetchMeta()}>
            <RefreshCw className="h-4 w-4" /> Retry
          </Button>
        </div>
      </div>
    );
  }

  if (!meta || !hydrated) {
    return (
      <div className="panel p-6 sm:p-8">
        <div className="skeleton flex h-[560px] items-start p-6" aria-label="Loading your options"><p className="text-sm font-semibold text-ink-soft">Loading the shortlist wizard…</p></div>
        {showSlowMessage && (
          <p className="mt-4 text-sm text-ink-soft">
            Still loading — this can take a few seconds on a slow connection.
          </p>
        )}
      </div>
    );
  }

  const aptitude = meta.aptitudeByDegree[profile.degreeLevel] ?? [];

  // ---- per-step validation (all steps checked again before results) ----
  const errorsFor = (s: number): string[] => {
    const errs: string[] = [];
    if (s === 0) {
      if (!profile.targetCourse.trim()) errs.push("Choose your course");
      if (!profile.degreeLevel) errs.push("Choose a degree level");
      if (!profile.intakeSession || !intakes.includes(profile.intakeSession)) errs.push("Pick a future target intake");
    }
    if (s === 1) {
      const basisWords =
        budgetBasisOf(profile) === "total" ? "total budget for the whole course" : "yearly budget";
      if (!profile.homeCountry) errs.push("Pick your home country");
      if (!profile.budgetText.trim()) errs.push(`Enter a valid ${basisWords}`);
      else if (liveError && !liveFetching)
        errs.push("Couldn't check your budget and score — use Retry check below");
      else if (liveFetching || !live) errs.push("Checking your budget and score…");
      else if (!live.budget.ok) errs.push(`Enter a valid ${basisWords}`);
      if (!profile.gradingSystem || !profile.gradingValue.trim())
        errs.push("Enter a valid academic score");
      else if (live && !liveFetching && !live.academic.ok)
        errs.push("Enter a valid academic score");
      const work = profile.workExperienceYears.trim();
      if (work && (!/^\d+(\.\d+)?$/.test(work) || Number(work) > 50))
        errs.push("Work experience must be 0–50 years");
      const backlogs = profile.backlogs.trim();
      if (backlogs && (!/^\d+$/.test(backlogs) || Number(backlogs) > 50))
        errs.push("Backlogs must be a whole number, 0–50");
    }
    return errs;
  };
  const stepErrors = errorsFor(step);
  const budgetBasis = budgetBasisOf(profile);
  const totalBudgetInr =
    budgetBasis === "total"
      ? parseBudgetToInr(profile.budgetText, profile.homeCountry)
      : null;
  const budgetHint = !profile.homeCountry && profile.budgetText.trim()
    ? "Pick your home country above to confirm the currency. This amount is not read yet."
    : live?.budget.ok
    ? budgetBasis === "total"
      ? totalBudgetInr
        ? `Understood as ${formatInr(totalBudgetInr)} total for the whole course. Budget checks will use the full course cost.`
        : `Understood as ${profile.budgetText.trim()} total for the whole course.`
      : `Understood as ${live.budget.note}`
    : undefined;
  const budgetError =
    profile.budgetText && live && !live.budget.ok
      ? budgetBasis === "total"
        ? live.budget.error
            .replace(/yearly budget/gi, "total budget for the whole course")
            .replace(/\/year/g, " in total")
            .replace(/per year/g, "in total")
        : live.budget.error
      : undefined;

  const next = () => {
    if (stepErrors.length) {
      setTouched(true);
      return;
    }
    if (step < STEPS.length - 1) {
      setStep(step + 1);
      return;
    }
    // Final gate: never reach results with an earlier step invalid.
    for (let s = 0; s < STEPS.length; s++) {
      if (errorsFor(s).length) {
        setStep(s);
        setTouched(true);
        return;
      }
    }
    // Empty backlogs = 0: persist the default so results/search never
    // see a blank that reads as an incomplete profile.
    if (!profile.backlogs.trim()) update({ backlogs: "0" });
    // shortlist_completed is counted server-side on /api/search.
    router.push("/results");
  };

  return (
    <section className="panel scroll-mt-28" id="profile-wizard" aria-label="Your profile">
      {/* progress rail — clips its own corners; the panel must NOT use
          overflow-hidden or open dropdowns get cut off at the card edge */}
      <div className="border-b border-line px-6 pt-5 sm:px-8">
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-ink-faint">
          Step {step + 1} of {STEPS.length} — {STEPS[step]}
        </p>
        <div
          className="mt-3 h-1 rounded bg-line"
          role="progressbar"
          aria-valuenow={step + 1}
          aria-valuemin={1}
          aria-valuemax={STEPS.length}
        >
          <div
            className="h-1 rounded bg-blue transition-all duration-300"
            style={{ width: `${((step + 1) / STEPS.length) * 100}%` }}
          />
        </div>
      </div>
      <ol className="flex overflow-hidden border-b border-line bg-card" aria-label="Progress">
        {STEPS.map((s, i) => (
          <li key={s} className="flex-1">
            <button
              type="button"
              onClick={() => i < step && setStep(i)}
              disabled={i > step}
              className={`flex min-h-[44px] w-full items-center justify-center gap-1 px-1 py-2 text-center text-[11px] font-bold leading-tight transition-colors sm:px-2 sm:text-[13px] ${
                i === step
                  ? "border-b-2 border-blue text-blue-deep"
                  : i < step
                    ? "text-green"
                    : "text-ink-faint"
              }`}
              aria-current={i === step ? "step" : undefined}
            >
              {i < step && <Check className="h-4 w-4 flex-none" aria-hidden />}
              <span>
                {i + 1}. {s}
                {i < step ? <span className="sr-only"> (done)</span> : null}
              </span>
            </button>
          </li>
        ))}
      </ol>

      <AnimatePresence mode="wait">
        <motion.div
          key={step}
          initial={{ opacity: 0, x: 14 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: -14 }}
          transition={{ duration: 0.22, ease: "easeOut" }}
          className="space-y-5 p-6 sm:p-8"
        >
          {step === 0 && (
            <>
              <WizardHeading
                headingRef={stepHeadingRef}
                title="What do you want to study?"
                sub="Course, level and when you'd like to begin."
              />
              <Field label="Target course" htmlFor="target-course" icon={<BookOpen className="h-3.5 w-3.5" />}>
                <CourseAutocomplete
                  id="target-course"
                  meta={meta}
                  value={profile.targetCourse}
                  onChange={(c) => update({ targetCourse: c })}
                />
              </Field>
              {live?.course?.note && <Hint>{live.course.note}</Hint>}
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Degree level" htmlFor="degree-level" icon={<GraduationCap className="h-3.5 w-3.5" />}>
                  <SearchSelect
                    id="degree-level"
                    value={profile.degreeLevel}
                    onChange={(v) => update({ degreeLevel: v })}
                    options={meta.degreeLevels}
                    placeholder="Bachelor's, Master's or PhD"
                    ariaLabel="Degree level"
                  />
                </Field>
                <Field
                  label="Target intake"
                  htmlFor="target-intake"
                  icon={<Calendar className="h-3.5 w-3.5" />}
                  hint={
                    intakeNotice ??
                    (!profile.intakeSession
                      ? "Pick when you want to start. UniQ does not choose this for you."
                      : undefined)
                  }
                >
                  <SearchSelect
                    id="target-intake"
                    value={profile.intakeSession}
                    onChange={(v) => {
                      setIntakeNotice(null);
                      update({ intakeSession: v });
                    }}
                    options={intakes}
                    placeholder="When do you want to start?"
                    ariaLabel="Target intake"
                  />
                </Field>
              </div>
            </>
          )}

          {step === 1 && (
            <>
              <WizardHeading
                headingRef={stepHeadingRef}
                title="Money and grades"
                sub="State your budget per year or as a total for the whole course. Pick the one that matches your figure. Conversions are approximate."
              />
              <Field
                label="Home country (for budget conversion)"
                htmlFor="home-country"
                icon={<Home className="h-3.5 w-3.5" />}
              >
                <SearchSelect
                  id="home-country"
                  value={profile.homeCountry}
                  onChange={(v) => update({ homeCountry: v })}
                  options={meta.homeCountries}
                  placeholder="Where are you applying from?"
                  ariaLabel="Home country"
                />
              </Field>
              <div>
                <p id="budget-basis-label" className="mb-1.5 text-[13px] font-semibold text-ink-soft">
                  How is your budget stated?
                </p>
                <div
                  role="group"
                  aria-labelledby="budget-basis-label"
                  className="grid grid-cols-2 gap-1 rounded-md border border-line-strong bg-paper p-1"
                >
                  {(
                    [
                      ["yearly", "Per year"],
                      ["total", "Total for whole course"],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={budgetBasis === value}
                      onClick={() => update({ budgetBasis: value })}
                      className={`min-h-[44px] rounded px-3 py-2 text-sm font-semibold transition-colors ${
                        budgetBasis === value
                          ? "bg-blue text-white"
                          : "text-ink-soft hover:text-blue-deep"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-ink-faint">
                  {budgetBasis === "total"
                    ? "Enter the full amount for the whole course, tuition and living together. Example: 25 lakh total, not 25 lakh every year."
                    : "Enter the amount for one year, tuition and living together. If your family has set one total amount, choose Total for whole course instead."}
                </p>
              </div>
              <Field
                label={
                  budgetBasis === "total"
                    ? "Budget, total for the whole course"
                    : "Budget per year"
                }
                htmlFor="budget"
                icon={<Wallet className="h-3.5 w-3.5" />}
                hint={budgetHint}
                error={budgetError}
              >
                <input
                  id="budget"
                  className={inputClass}
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder={
                    budgetBasis === "total"
                      ? "e.g. 2500000 or 25 lakh"
                      : "e.g. 1250000 or 12.5 lakh"
                  }
                  value={profile.budgetText}
                  onChange={(e) => update({ budgetText: e.target.value })}
                />
              </Field>
              {budgetBasis === "yearly" && (parseBudgetToInr(profile.budgetText, profile.homeCountry) ?? 0) >= 3500000 && (
                <p className="rounded-lg border border-amber/30 bg-amber-wash px-3 py-2 text-sm text-amber">
                  That is a very high yearly budget. If this is the total for the whole course, tap Total for whole course above.
                </p>
              )}
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Grading system" htmlFor="grading-system">
                  <SearchSelect
                    id="grading-system"
                    value={profile.gradingSystem}
                    onChange={(v) => update({ gradingSystem: v })}
                    options={meta.gradingSystems}
                    placeholder="Percentage, CGPA or GPA?"
                    ariaLabel="Grading system"
                  />
                </Field>
                <Field
                  label="Your score"
                  htmlFor="grading-value"
                  hint={!profile.gradingSystem && profile.gradingValue.trim() ? "Pick your grading system first, then this score can be read." : live?.academic.ok ? `Understood as ${live.academic.display}` : undefined}
                  error={
                    profile.gradingSystem && profile.gradingValue && live && !live.academic.ok
                      ? live.academic.error
                      : undefined
                  }
                >
                  <input
                    id="grading-value"
                    className={inputClass}
                    inputMode="decimal"
                    autoComplete="off"
                    placeholder="e.g. 78 / 8.5 / 3.4"
                    value={profile.gradingValue}
                    onChange={(e) => update({ gradingValue: e.target.value })}
                  />
                </Field>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field
                  label="Work experience (years)"
                  htmlFor="work-years"
                  error={
                    profile.workExperienceYears.trim() &&
                    (!/^\d+(\.\d+)?$/.test(profile.workExperienceYears.trim()) ||
                      Number(profile.workExperienceYears) > 50)
                      ? "Enter 0–50 years"
                      : undefined
                  }
                >
                  <input
                    id="work-years"
                    className={inputClass}
                    inputMode="decimal"
                    placeholder="0 if none"
                    value={profile.workExperienceYears}
                    onChange={(e) => update({ workExperienceYears: e.target.value })}
                  />
                </Field>
                <Field
                  label="Backlogs (if any)"
                  htmlFor="backlogs"
                  error={
                    profile.backlogs.trim() &&
                    (!/^\d+$/.test(profile.backlogs.trim()) || Number(profile.backlogs) > 50)
                      ? "Whole number, 0–50"
                      : undefined
                  }
                >
                  <input
                    id="backlogs"
                    className={inputClass}
                    inputMode="numeric"
                    placeholder="0 if none"
                    value={profile.backlogs}
                    onChange={(e) => update({ backlogs: e.target.value })}
                  />
                </Field>
              </div>
            </>
          )}

          {step === 2 && (
            <>
              <WizardHeading
                headingRef={stepHeadingRef}
                title="Where would you like to go?"
                sub="Leave countries empty to search every destination currently in UniQ data."
              />
              <Field label="Preferred destinations" icon={<MapPin className="h-3.5 w-3.5" />}>
                <div className="flex flex-wrap gap-2" role="group" aria-label="Preferred destinations">
                  {meta.countries.map((c) => {
                    const active = profile.preferredCountries.includes(c);
                    return (
                      <button
                        key={c}
                        type="button"
                        aria-pressed={active}
                        onClick={() =>
                          update({
                            preferredCountries: active
                              ? profile.preferredCountries.filter((x) => x !== c)
                              : [...profile.preferredCountries, c],
                          })
                        }
                        className={`min-h-[44px] rounded-full border px-4 py-2 text-sm font-semibold transition-colors ${
                          active
                            ? "border-blue bg-blue text-white"
                            : "border-line-strong bg-card text-ink-soft hover:border-blue hover:text-blue-deep"
                        }`}
                      >
                        {c}
                      </button>
                    );
                  })}
                </div>
              </Field>
              <Field label="Preferred city (optional)" htmlFor="preferred-city">
                <CityAutocomplete
                  id="preferred-city"
                  options={cityOptions}
                  value={profile.preferredCity}
                  onChange={(c) => update({ preferredCity: c })}
                />
              </Field>
              {live?.city.note && <Hint>{live.city.note}</Hint>}
              {live?.city.resolvedCity && !live.city.note && !live.city.hasUniversities && (
                <Hint>
                  No universities are currently listed in {live.city.resolvedCity}. Try a nearby
                  city or continue without a city preference.
                </Hint>
              )}
              <label className="flex min-h-[44px] items-center gap-2.5 text-sm font-medium">
                <input
                  type="checkbox"
                  className="h-5 w-5 flex-none accent-[#1d4ed8]"
                  checked={profile.wantsScholarship}
                  onChange={(e) => update({ wantsScholarship: e.target.checked })}
                />
                Scholarships are a priority for me
              </label>
              <p className="-mt-2 text-xs leading-relaxed text-ink-faint">
                This only changes ordering where UniQ data mentions scholarships. It does not check
                whether you qualify or how much you would get.
              </p>
            </>
          )}

          {step === 3 && (
            <>
              <WizardHeading
                headingRef={stepHeadingRef}
                title="Tests and goals"
                sub="Add tests you have taken. UniQ uses the strongest score you enter; it does not check score expiry. Band scores below are optional."
              />
              <TestListEditor
                label="English language tests"
                addLabel="Add an English test"
                specs={Object.fromEntries(
                  Object.entries(meta.englishTestRanges).map(([k, v]) => [k, { ...v }])
                )}
                value={profile.englishTests}
                onChange={(next) => update({ englishTests: next })}
              />
              <details className="rounded-md border border-line bg-card px-4 py-3">
                <summary className="min-h-[44px] cursor-pointer text-sm font-semibold">
                  Optional: IELTS band scores and transcript credits
                </summary>
                <p className="mt-1 text-xs leading-relaxed text-ink-faint">
                  Some verified programmes publish a minimum in each IELTS
                  band or subject-credit rules. Add these only if you know
                  them; UniQ then clears exactly those named conditions.
                  The university still checks your score report and transcript.
                </p>
                <div className="mt-3 grid grid-cols-2 gap-3">
                  {(["listening", "reading", "writing", "speaking"] as const).map((band) => (
                    <Field key={band} label={`IELTS ${band}`} htmlFor={`band-${band}`}
                      hint="0.5 steps, e.g. 6.5">
                      <NumberTextInput
                        id={`band-${band}`}
                        placeholder="e.g. 6.5"
                        value={profile.ieltsBandScores?.[band]}
                        isValid={(v) => v > 0 && v <= 9 && Number.isInteger(v * 2)}
                        onValid={(v) => {
                          const next = { ...(profile.ieltsBandScores ?? {}) };
                          if (v === undefined) delete next[band];
                          else next[band] = v;
                          update({ ieltsBandScores: next });
                        }}
                      />
                    </Field>
                  ))}
                </div>
                <div className="mt-3 grid grid-cols-2 gap-3">
                  {([
                    ["computer_science", "Computer science credits"],
                    ["mathematics", "Mathematics credits"],
                    ["programming", "Programming credits"],
                    ["thesis_project", "Thesis / project credits"],
                  ] as const).map(([key, label]) => (
                    <Field key={key} label={label} htmlFor={`credits-${key}`}>
                      <NumberTextInput
                        id={`credits-${key}`}
                        placeholder="ECTS / credits"
                        value={profile.subjectCredits?.[key]}
                        isValid={(v) => v > 0 && v <= 400}
                        onValid={(v) => {
                          const next = { ...(profile.subjectCredits ?? {}) };
                          if (v === undefined) delete next[key];
                          else next[key] = v;
                          update({ subjectCredits: next });
                        }}
                      />
                    </Field>
                  ))}
                </div>
              </details>
              <TestListEditor
                label={`Aptitude & admission tests (optional${
                  profile.degreeLevel && aptitude.length
                    ? ` — typically ${aptitude.join("/")} for ${profile.degreeLevel}`
                    : ""
                })`}
                addLabel="Add an aptitude test"
                specs={Object.fromEntries(
                  Object.entries(meta.aptitudeTests).map(([k, v]) => [
                    k,
                    {
                      min: v.min,
                      max: v.max,
                      step: v.step,
                      hint: v.hint,
                      extra: `Typically for: ${v.for}`,
                    },
                  ])
                )}
                value={profile.aptitudeTests ?? {}}
                onChange={(next) => update({ aptitudeTests: next })}
              />
              <Field label="What matters most to you?" htmlFor="priority-focus" icon={<Target className="h-3.5 w-3.5" />}>
                <SearchSelect
                  id="priority-focus"
                  value={profile.priorityFocus}
                  onChange={(v) => update({ priorityFocus: v })}
                  options={meta.priorities}
                  placeholder="Pick a priority"
                  ariaLabel="What matters most to you"
                />
              </Field>
              <Field label="Anything else? (optional)" htmlFor="priority-note">
                <textarea
                  id="priority-note"
                  className={`${inputClass} min-h-[84px]`}
                  placeholder="e.g. strong co-op culture, a large Indian student community…"
                  value={profile.priorityNote}
                  maxLength={500}
                  onChange={(e) => update({ priorityNote: e.target.value })}
                />
                <span className="mt-1 block text-xs leading-relaxed text-ink-faint">
                  Used only as ordering keywords, not read by a counsellor.
                </span>
                <span className="mt-1 block text-right text-[11px] text-ink-faint">
                  {profile.priorityNote.length}/500
                </span>
              </Field>
              {Object.keys(profile.englishTests).length > 0 ? (
                <p className="rounded-md border border-green/25 bg-green-wash px-4 py-3 text-sm text-green">
                  ✓ English score entered (not verified):{" "}
                  {Object.entries(profile.englishTests)
                    .map(([t, s]) => `${t} ${s}`)
                    .join(" · ")}{" "}
                  — your strongest entered score is used.
                </p>
              ) : (
                <p className="rounded-md border border-line bg-paper px-4 py-3 text-sm leading-relaxed text-ink-soft">
                  No English score added yet. You can continue. Programmes that need English proof
                  will show as one check still open until you add a score, not as eligible.
                </p>
              )}
            </>
          )}

          {touched && stepErrors.length > 0 && (
            <div className="rounded-md bg-amber-wash px-4 py-3 text-sm font-medium text-amber" role="alert">
              Before continuing: {stepErrors.join(" · ")}
              {liveError && step === 1 && (
                <button
                  type="button"
                  onClick={() => refetchLive()}
                  className="ml-3 inline-flex min-h-[44px] items-center gap-1 font-bold underline underline-offset-2"
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden /> Retry check
                </button>
              )}
            </div>
          )}

          <div className="sticky bottom-0 z-20 -mx-6 flex items-center justify-between gap-3 border-t border-line bg-card/95 px-6 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 backdrop-blur sm:static sm:mx-0 sm:bg-transparent sm:px-0 sm:pb-0 sm:pt-5 sm:backdrop-blur-none">
            <Button variant="link" disabled={step === 0} onClick={() => setStep(step - 1)}>
              <ArrowLeft className="h-4 w-4" /> Back
            </Button>
            <Button variant="primary" onClick={next}>
              {step === STEPS.length - 1 ? "Show my shortlist" : "Continue"}
              <ArrowRight className="h-4 w-4" />
            </Button>
          </div>
        </motion.div>
      </AnimatePresence>
    </section>
  );
}

/**
 * CityAutocomplete — visible custom dropdown replacing the native
 * <datalist>, whose popup often never renders (embedded browsers,
 * exact-match values like "Toronto"), leaving users with no visible
 * suggestions. Filtered as you type, opens on focus, keyboard
 * (↑/↓/Enter/Esc) + click, free text still allowed.
 */
function CityAutocomplete({
  options,
  value,
  onChange,
  id,
}: {
  options: string[];
  value: string;
  onChange: (city: string) => void;
  id?: string;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);

  const matches = useMemo(() => {
    const q = value.trim().toLowerCase();
    if (!q) return options.slice(0, 8);
    const starts = options.filter((c) => c.toLowerCase().startsWith(q));
    const contains = options.filter(
      (c) => !c.toLowerCase().startsWith(q) && c.toLowerCase().includes(q)
    );
    return [...starts, ...contains].slice(0, 8);
  }, [options, value]);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  useEffect(() => {
    if (open) {
      listRef.current
        ?.querySelector(`[data-idx="${active}"]`)
        ?.scrollIntoView({ block: "nearest" });
    }
  }, [active, open]);

  const select = (city: string) => {
    onChange(city);
    setOpen(false);
    inputRef.current?.focus();
  };

  return (
    <div ref={rootRef} className={`relative ${open ? "z-50" : ""}`}>
      <div className="relative">
        <input
          id={id}
          ref={inputRef}
          className={`${inputClass} pr-12`}
          role="combobox"
          aria-expanded={open}
          aria-controls="city-listbox"
          aria-autocomplete="list"
          aria-activedescendant={open && matches[active] ? `city-option-${active}` : undefined}
          autoComplete="off"
          placeholder="Any city — type to search, e.g. Toronto"
          value={value}
          onChange={(e) => {
            onChange(e.target.value); // free text always allowed
            setOpen(true);
            setActive(0);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              if (!open) setOpen(true);
              else setActive((a) => Math.min(a + 1, matches.length - 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              if (!open) setOpen(true);
              else setActive((a) => Math.max(a - 1, 0));
            } else if (e.key === "Enter" && open && matches[active]) {
              e.preventDefault();
              select(matches[active]);
            } else if (e.key === "Escape" || e.key === "Tab") {
              setOpen(false);
            }
          }}
        />
        <button
          type="button"
          aria-label={open ? "Hide city suggestions" : "Show city suggestions"}
          className="absolute right-1 top-1/2 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded text-ink-faint transition-colors hover:text-blue-deep"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            setOpen((o) => !o);
            inputRef.current?.focus();
          }}
        >
          <ChevronDown
            className={`h-4 w-4 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
            aria-hidden
          />
        </button>
      </div>

      {open && matches.length === 0 && (
        <div className="animate-rise absolute z-50 mt-2 w-full rounded-md border border-line-strong bg-card px-4 py-3 text-sm text-ink-soft shadow-raised">
          No city matches “{value.trim()}” in your selected destinations — you can still continue
          with your own wording.
        </div>
      )}
      {open && matches.length > 0 && (
        <ul
          id="city-listbox"
          role="listbox"
          ref={listRef}
          className="animate-rise absolute z-50 mt-2 max-h-72 w-full overflow-auto rounded-md border border-line-strong bg-card p-1.5 shadow-raised"
        >
          {matches.map((c, i) => (
            <li
              key={c}
              id={`city-option-${i}`}
              data-idx={i}
              role="option"
              aria-selected={c === value}
              className={`flex min-h-[44px] w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2.5 text-left text-sm transition-colors ${
                i === active ? "bg-blue-wash text-blue-deep" : "hover:bg-paper"
              }`}
              onMouseEnter={() => setActive(i)}
              onClick={() => select(c)}
            >
                {c === value ? (
                  <Check className="h-4 w-4 flex-none text-green" aria-hidden />
                ) : (
                  <MapPin className="h-4 w-4 flex-none text-ink-faint" aria-hidden />
                )}
                <span className="min-w-0 flex-1 truncate font-medium text-ink">{c}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * Number field that keeps the raw typed text locally. Binding the input
 * directly to the parsed profile number made decimals untypeable:
 * "6" -> "." was normalised back to 6, then "5" became 65 and the field
 * cleared itself, so an IELTS band of 6.5 could never be entered.
 * Only valid values (or empty) are written to the profile; invalid
 * in-progress text stays visible instead of vanishing.
 */
function NumberTextInput({
  id,
  placeholder,
  value,
  isValid,
  onValid,
}: {
  id: string;
  placeholder: string;
  value: number | undefined;
  isValid: (v: number) => boolean;
  onValid: (v: number | undefined) => void;
}) {
  const [text, setText] = useState(value === undefined ? "" : String(value));
  const ref = useRef<HTMLInputElement>(null);
  // Sync from outside (saved-profile load, reset) only while not typing.
  useEffect(() => {
    if (document.activeElement === ref.current) return;
    setText(value === undefined ? "" : String(value));
  }, [value]);
  const invalid = text.trim() !== "" && !(Number.isFinite(Number(text)) && isValid(Number(text)));
  return (
    <>
      <input
        id={id}
        ref={ref}
        className={inputClass}
        inputMode="decimal"
        autoComplete="off"
        placeholder={placeholder}
        value={text}
        aria-invalid={invalid || undefined}
        onChange={(e) => {
          const raw = e.target.value;
          setText(raw);
          if (!raw.trim()) onValid(undefined);
          else if (Number.isFinite(Number(raw)) && isValid(Number(raw))) onValid(Number(raw));
          else onValid(undefined);
        }}
        onBlur={() => {
          // Drop unusable text on the way out so the field never shows
          // a value the profile does not hold.
          if (invalid) setText("");
        }}
      />
      {invalid && (
        <span className="mt-1 block text-xs font-medium text-red" role="alert">
          Check this number — it is not being used yet.
        </span>
      )}
    </>
  );
}

function WizardHeading({
  title,
  sub,
  headingRef,
}: {
  title: string;
  sub: string;
  headingRef?: React.RefObject<HTMLHeadingElement>;
}) {
  return (
    <header>
      <h2 ref={headingRef} tabIndex={-1} className="font-serif text-2xl font-semibold outline-none">{title}</h2>
      <p className="mt-1 text-sm text-ink-soft">{sub}</p>
    </header>
  );
}
