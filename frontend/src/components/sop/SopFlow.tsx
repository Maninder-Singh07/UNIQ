"use client";

/**
 * SopFlow — the in-app Statement of Purpose generator.
 *
 * This is NOT a route. It is a fixed full-viewport overlay rendered on top of
 * the results page when a student clicks "Generate SOP" on a university card.
 * It reuses every piece of profile data already collected (academic record,
 * scores, target course, the selected university) and only asks for the
 * narrative fields that are still missing — then drafts the SOP through the
 * embedded backend and shows it inline. Nothing redirects, nothing opens a
 * second app; the SOP module behaves like a native feature of the University
 * Agent.
 *
 * Flow: /interview/start (adaptive plan: what's known vs. what's worth asking)
 * -> one-question-at-a-time stepper with structured inputs (single/multi
 * select + "Other" + optional detail, short/long text), adaptive follow-ups
 * spliced in from /interview/followup when an answer has more to give ->
 * generate (template or AI, with an optional live-research toggle) -> rendered
 * draft with quality report, key points, warnings, disclaimer + a revise loop
 * + copy/download. Question count is emergent, never a fixed list.
 *
 * Answers a student types are persisted to their own localStorage key
 * (study-abroad-sop-answers-v1), separate from the study-abroad profile, so a
 * return visit never re-asks anything already answered.
 */

import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  ArrowRight,
  BadgeCheck,
  Copy,
  Download,
  FileText,
  Globe,
  RefreshCw,
  Mic,
  MicOff,
  Pencil,
  SkipForward,
  Sparkles,
  Wand2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { track } from "@/lib/analytics";
import { createPortal } from "react-dom";
import { api, ApiError, NetworkError } from "@/lib/api";
import { buildSopAnswers, buildSopTarget, sopOptions } from "@/lib/sop";
import { Callout, DangerAlert, Hint, InsightPanel } from "@/components/ui/Panels";
import { Button } from "@/components/ui/Button";
import { Field, inputClass } from "@/components/ui/Field";
import { VerifyFlow } from "@/components/verify/VerifyFlow";
import { useDialogFocus } from "@/hooks/useDialogFocus";
import type { StudentPayload, University } from "@/types/api";
import type {
  SopFollowUp,
  SopGenerateResponse,
  SopInterviewPlan,
  SopQuestion,
  SopEvidenceLedger,
  SopStudentProfile,
  SopUniversityTarget,
} from "@/types/sop";

const ANSWERS_KEY = "study-abroad-sop-answers-v1";

type Phase = "checking" | "interview" | "check" | "outline" | "generating" | "result" | "revising";
type Tone = "Neutral" | "Confident" | "Research-focused";

export function SopFlow({
  university,
  profile,
  onClose,
  onContinueApplication,
}: {
  university: University;
  profile: StudentPayload;
  onClose: () => void;
  /**
   * Advances the student to the next stage of the journey (Document
   * Verification). When provided, a "Continue application" action appears
   * alongside the existing draft actions. The host owns the transition, so the
   * SOP stage stays unaware of what comes next — the same hook works for future
   * stages (LOR, Visa, Scholarship, Interview Prep).
   */
  onContinueApplication?: () => void;
}) {
  const target = useMemo<SopUniversityTarget>(
    () => buildSopTarget(university, profile),
    [university, profile]
  );

  // Answers: merge persisted narrative answers with the freshly-derived
  // academic record (see mergeAnswers for the precedence rule).
  const [answers, setAnswers] = useState<SopStudentProfile>(() =>
    mergeAnswers(buildSopAnswers(profile), university.key)
  );

  const [phase, setPhase] = useState<Phase>("checking");
  const [plan, setPlan] = useState<SopInterviewPlan | null>(null);
  const [questions, setQuestions] = useState<SopQuestion[]>([]);
  const [qIndex, setQIndex] = useState(0);
  const [followupLoading, setFollowupLoading] = useState(false);
  // Structured-input scratch state for select UIs, keyed by question key.
  const [selections, setSelections] = useState<Record<string, string[]>>({});
  const [customs, setCustoms] = useState<Record<string, string>>({});
  const [details, setDetails] = useState<Record<string, string>>({});
  const [fieldError, setFieldError] = useState("");
  const [error, setError] = useState("");
  // True when `error` describes a transient connectivity failure (the request
  // never reached the backend) rather than a business/validation rejection.
  // Network errors are always safe to retry; business errors are not blindly
  // retryable, so the UI presents them differently.
  const [networkError, setNetworkError] = useState(false);
  const [result, setResult] = useState<SopGenerateResponse | null>(null);
  const [draft, setDraft] = useState("");
  const [research, setResearch] = useState(false);
  const [reviseFeedback, setReviseFeedback] = useState("");
  const [showRevise, setShowRevise] = useState(false);
  const [verifyOpen, setVerifyOpenState] = useState(false);
  const [editingFromCheck, setEditingFromCheck] = useState(false);
  const [tone, setTone] = useState<Tone>("Neutral");
  const [includedSections, setIncludedSections] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");
  const setVerifyOpen = (v: boolean) => {
    verifyOpenRef.current = v;
    setVerifyOpenState(v);
  };

  const inputRef = useRef<HTMLTextAreaElement | HTMLInputElement>(null);
  const verifyOpenRef = useRef(false);

  // ── persistence: remember typed answers across visits ────────────────────
  useEffect(() => {
    try {
      // University-specific answers are stored per-university so a
      // "why this university" written for one school never leaks into another.
      const { why_this_university, ...shared } = answers;
      localStorage.setItem(ANSWERS_KEY, JSON.stringify(shared));
      localStorage.setItem(
        `${ANSWERS_KEY}:${university.key}`,
        JSON.stringify({ why_this_university: why_this_university ?? null })
      );
    } catch {
      /* quota / private mode — non-fatal, in-memory state still works */
    }
  }, [answers, university.key]);

  // ── body scroll lock + escape to close ───────────────────────────────────
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      // When the verify overlay is stacked above, Escape belongs to it.
      if (e.key === "Escape" && !verifyOpenRef.current) onCloseRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  // Aggregate funnel start (no answers or profile data sent).
  useEffect(() => {
    track("sop_started", { surface: "sop" });
  }, []);

  // ── initial adaptive-interview plan: known vs. worth asking ───────────────
  useEffect(() => {
    let cancelled = false;
    runInterview();
    async function runInterview() {
      setError("");
      try {
        const p = await api.sopInterviewStart({
          answers,
          target,
          include_optional: true,
        });
        if (cancelled) return;
        setPlan(p);
        setQuestions(p.questions);
        if (p.questions.length === 0) {
          setPhase("check");
        } else {
          setQIndex(0);
          setPhase("interview");
        }
      } catch (e) {
        if (cancelled) return;
        // Don't block the student: let them attempt a direct generate.
        setError(messageOf(e));
        setNetworkError(e instanceof NetworkError);
        setPhase("check");
      }
    }
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Focus the current input whenever the stepper advances. Select
  // questions have no text input, so focus their option group instead
  // of dropping keyboard focus to <body> on every step change.
  useEffect(() => {
    if (phase !== "interview") return;
    if (inputRef.current) inputRef.current.focus();
    else document.getElementById("sop-select-group")?.focus();
  }, [phase, qIndex]);

  const current = questions[qIndex];
  const currentIsSelect = isSelectUI(current?.ui);

  function answerCurrent(value: string) {
    if (!current) return;
    setAnswers((prev) => ({ ...prev, [current.key]: value }));
    if (fieldError) setFieldError("");
  }

  // Hydrate select scratch state from any saved answer when a select
  // question becomes current — otherwise the sync effect below would
  // compose from empty scratch state and wipe the saved answer.
  const hydratedSelectRef = useRef<string | null>(null);
  useEffect(() => {
    if (phase !== "interview" || !current || !isSelectUI(current.ui)) return;
    if (hydratedSelectRef.current === current.key) return;
    hydratedSelectRef.current = current.key;
    const saved = (answers[current.key] ?? "").trim();
    if (!saved) return;
    const [head, ...rest] = saved.split(/\n\n/);
    const parts = head
      .split(";")
      .map((x) => x.trim())
      .filter(Boolean);
    const opts = current.options ?? [];
    setSelections((p) => ({ ...p, [current.key]: parts.filter((x) => opts.includes(x)) }));
    const custom = parts.filter((x) => !opts.includes(x)).join("; ");
    if (custom) setCustoms((p) => ({ ...p, [current.key]: custom }));
    if (rest.length) setDetails((p) => ({ ...p, [current.key]: rest.join("\n\n") }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, qIndex]);

  // Select/multi-select UIs: compose options + custom "Other" + optional
  // detail into one answer string and keep `answers` in sync with them.
  useEffect(() => {
    if (phase !== "interview" || !current || !isSelectUI(current.ui)) return;
    if (hydratedSelectRef.current !== current.key) return;
    const picks = (selections[current.key] ?? []).filter(Boolean);
    const custom = (customs[current.key] ?? "").trim();
    const parts = [...picks];
    if (custom) parts.push(custom);
    let value = parts.join("; ");
    const detail = (details[current.key] ?? "").trim();
    if (detail) value = value ? `${value}\n\n${detail}` : detail;
    setAnswers((prev) => (prev[current.key] === value ? prev : { ...prev, [current.key]: value }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selections, customs, details, qIndex, phase]);

  function toggleOption(opt: string) {
    if (!current) return;
    setSelections((prev) => {
      const cur = prev[current.key] ?? [];
      const next =
        current.ui === "multi_select"
          ? cur.includes(opt)
            ? cur.filter((o) => o !== opt)
            : [...cur, opt]
          : cur.includes(opt)
            ? []
            : [opt];
      return { ...prev, [current.key]: next };
    });
  }

  /**
   * Adaptive follow-up: after a meaningful answer to a probeable field, ask
   * the backend whether this specific answer deserves a targeted follow-up.
   * It decides value ("None" / thin answers -> null); we never chain deeper
   * than one hop per question. The follow-up is spliced into the queue right
   * after its parent; its text is merged into the parent field before
   * generation so nothing the student wrote is dropped by the API schema.
   */
  async function nextQuestion() {
    if (!current || followupLoading) return;
    const value = (answers[current.key] ?? "").trim();
    if (current.importance === "required" && !value) {
      setFieldError("Please add a few words here so your statement is complete.");
      return;
    }
    setFieldError("");
    let insertedFollowUp = false;
    if (!editingFromCheck && FOLLOWUP_KEYS.has(current.key) && value.split(/\s+/).length >= 5) {
      setFollowupLoading(true);
      try {
        const res = await api.sopInterviewFollowup({
          answers,
          key: current.key,
          answer: value,
        });
        const fu: SopFollowUp | null = res.follow_up;
        if (fu && !questions.some((q) => q.key === fu.key)) {
          insertedFollowUp = true;
          setQuestions((prevQs) => {
            const copy = [...prevQs];
            copy.splice(qIndex + 1, 0, {
              key: fu.key,
              label: "",
              question: fu.question,
              importance: "optional",
              category: current.category,
              help_text: fu.why ?? "",
              example: "",
              multiline: true,
              ui: (fu.ui as SopQuestion["ui"]) ?? "long_text",
              skippable: true,
            });
            return copy;
          });
        }
      } catch {
        /* follow-up is advisory — never block the interview on it */
      }
      setFollowupLoading(false);
    }
    // A just-spliced follow-up grows the queue by one; advance against the
    // new length or the follow-up (often last) is skipped into "ready".
    advance(questions.length + (insertedFollowUp ? 1 : 0));
  }

  function advance(total: number = questions.length) {
    if (editingFromCheck) { setEditingFromCheck(false); setPhase("check"); return; }
    if (qIndex + 1 < total) setQIndex(qIndex + 1);
    else setPhase("check");
  }
  function editAnswer(index: number) {
    hydratedSelectRef.current = null;
    setEditingFromCheck(true);
    setQIndex(index);
    setError("");
    setPhase("interview");
  }

  function prevQuestion() {
    setFieldError("");
    if (qIndex > 0) setQIndex(qIndex - 1);
  }

  function skipCurrent() {
    if (!current) return;
    setFieldError("");
    advance();
  }

  async function generate() {
    setPhase("generating");
    setError("");
    setNetworkError(false);
    try {
      const out = await api.sopGenerate({
        target,
        answers: mergeFollowUps(answers),
        options: sopOptions(
          research,
          tone,
          outlineSections(answers, target)
            .filter((sec) => includedSections[sec.id] !== false)
            .map((sec) => sec.id)
        ),
        // No client insights: supplying any insights object makes the
        // backend skip live research, breaking the research toggle.
        insights: null,
      });
      setResult(out);
      track("sop_completed", { surface: "sop" });
      setDraft(out.sop_text);
      setShowRevise(false);
      setReviseFeedback("");
      setPhase("result");
    } catch {
      // Never show an error screen: build a useful starter draft locally
      // from the student's own answers + outline, with plain guidance.
      const secs = outlineSections(answers, target)
        .filter((sec) => includedSections[sec.id] !== false);
      const localText = secs.map((sec) =>
        sec.facts.length
          ? sec.facts.join(" ")
          : `[Add your own detail here: ${sec.purpose}]`
      ).join("\n\n");
      setResult({
        sop_text: localText,
        key_points: secs.map((sec) => sec.title),
        word_count: localText.split(/\s+/).filter(Boolean).length,
        paragraph_count: secs.length,
        generated_with_ai: false,
        provider: "template",
        model: null,
        disclaimer: "Starter draft from your own answers. Check every fact and rewrite in your own voice.",
        quality: { word_count: localText.split(/\s+/).filter(Boolean).length } as never,
        completeness: null,
        word_target: 850,
        warnings: ["We could not reach the writing service just now, so this starter draft is built only from your answers. Add detail to any bracketed part, then tap Regenerate for a full draft."],
        research_status: "not_run",
        change_note: null,
      } as never);
      setDraft(localText);
      setPhase("result");
    }
  }

  async function reviseWith(feedback: string) {
    if (!result || !feedback.trim()) return;
    setPhase("revising");
    setError("");
    setNetworkError(false);
    try {
      const out = await api.sopRevise({
        sop_text: draft,
        key_points: result.key_points,
        feedback: feedback.trim(),
        target,
        options: sopOptions(false),
        answers: mergeFollowUps(answers),
      });
      setResult(out);
      setDraft(out.sop_text);
      setShowRevise(false);
      setReviseFeedback("");
      setPhase("result");
    } catch (e) {
      setError(messageOf(e));
      setNetworkError(e instanceof NetworkError);
      setPhase("result");
    }
  }

  async function revise() {
    if (!result || !reviseFeedback.trim()) return;
    setPhase("revising");
    setError("");
    setNetworkError(false);
    try {
      const out = await api.sopRevise({
        sop_text: draft,
        key_points: result.key_points,
        feedback: reviseFeedback.trim(),
        target,
        options: sopOptions(false),
        // Send the profile so the backend can fact-check the revision against
        // the student's own facts (revision safety pipeline).
        answers: mergeFollowUps(answers),
      });
      setResult(out);
      setDraft(out.sop_text);
      setShowRevise(false);
      setReviseFeedback("");
      setPhase("result");
    } catch (e) {
      setError(messageOf(e));
      setNetworkError(e instanceof NetworkError);
      setPhase("result");
    }
  }

  async function copyDraft() {
    try {
      await navigator.clipboard.writeText(draft);
      setCopyError("");
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
      setCopyError("Copy was blocked by this browser. Use Download below, or select the text and copy it manually.");
    }
  }

  function downloadDraft() {
    const blob = new Blob([draft], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `sop-${slug(university.name)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  // ── render ───────────────────────────────────────────────────────────────
  // Portal to document.body so the fixed overlay escapes any ancestor
  // containing block. The .panel card that hosts the "Generate SOP" button
  // uses backdrop-filter (backdrop-blur), which per the CSS spec establishes a
  // containing block for position:fixed descendants — without the portal the
  // overlay would be clipped to the card's box instead of covering the
  // viewport. SopFlow only ever mounts after a client click, so document is
  // available; the guard is defensive for SSR.
  const dialogRef = useDialogFocus<HTMLDivElement>();
  if (typeof document === "undefined") return null;
  return createPortal(
    <div
      ref={dialogRef}
      tabIndex={-1}
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 outline-none"
      role="dialog"
      aria-modal="true"
      aria-label="Generate Statement of Purpose"
    >
      <motion.div
        initial={{ opacity: 0, y: 16, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.26, ease: "easeOut" }}
        className="panel relative mx-3 my-4 w-full max-w-shell overflow-hidden rounded-3xl sm:mx-0 sm:my-8"
        onClick={(e) => e.stopPropagation()}
      >
        {/* header */}
        <header className="flex items-start justify-between gap-4 border-b border-line px-6 py-5 sm:px-8">
          <div className="min-w-0">
            <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-blue-deep">
              <Sparkles className="h-4 w-4" aria-hidden /> Statement of Purpose
            </p>
            <h2 className="mt-1 truncate font-serif text-xl font-semibold sm:text-2xl">
              {university.name}
            </h2>
            <p className="mt-0.5 truncate text-[13px] text-ink-faint">
              {university.courseName} · {university.country}
            </p>
          </div>
          <button
            onClick={onClose}
            aria-label="Close"
            className="flex min-h-[44px] min-w-[44px] flex-none items-center justify-center rounded-full p-2 text-ink-faint transition-colors hover:bg-paper hover:text-ink"
          >
            <X className="h-5 w-5" />
          </button>
        </header>

        <div className="border-b border-line bg-paper px-6 py-3 sm:px-8">
          <StageProgress phase={phase} />
          <p className="mt-2 text-xs leading-relaxed text-ink-faint">
            Testing with anonymised or fictional details is unlocked. Real documents and final
            submission stay locked. Check your university&apos;s AI policy first: this draft must
            use only your own true facts and voice, and you must review every fact before use.
          </p>
          <p className="mt-1 text-[11px] leading-relaxed text-ink-faint">
            Give your best answer to every question, true to you, with full effort. Your SOP
            can only be as strong as the answers you give here.
          </p>
        </div>
        <div className="px-6 py-6 pb-24 sm:px-8 sm:py-7 sm:pb-7">
          <AnimatePresence mode="wait">
            {phase === "checking" && (
              <motion.div
                key="checking"
                {...fade}
                className="flex flex-col items-center gap-3 py-16 text-center"
              >
                <Spinner label="Reading your profile…" />
              </motion.div>
            )}

            {phase === "interview" && current && (
              <motion.div key={`q-${qIndex}`} {...stepFade} className="space-y-5">
                <InterviewProgress questions={questions} index={qIndex} />
                {qIndex === 0 && plan && <KnownPanel known={plan.known} answers={answers} />}
                {current.why && (
                  <p className="text-xs italic leading-relaxed text-ink-faint">{current.why}</p>
                )}
                {isStoryQuestion(current) && (
                  <p className="rounded-md border border-blue/25 bg-blue-wash px-3.5 py-2 text-xs leading-relaxed text-blue-deep">
                    Hinglish mein sochna theek hai — pehle apni kahani apne shabdon mein likho ya
                    bolo, phir use simple English mein badlo. Perfect grammar zaroori nahi hai;
                    sachchi, specific detail zaroori hai.
                  </p>
                )}
                <Field
                  label={current.label || current.question}
                  htmlFor={currentIsSelect ? undefined : "sop-answer"}
                  hint={current.label ? current.help_text || undefined : undefined}
                  error={fieldError || undefined}
                  icon={<Wand2 className="h-4 w-4" />}
                >
                  {currentIsSelect ? (
                    <div
                      id="sop-select-group"
                      tabIndex={-1}
                      className="space-y-2 outline-none"
                      role={current.ui === "multi_select" ? "group" : "radiogroup"}
                      aria-label={current.label || current.question}
                    >
                      {(current.options ?? []).map((opt) => {
                        const active = (selections[current.key] ?? []).includes(opt);
                        return (
                          <button
                            key={opt}
                            type="button"
                            role={current.ui === "multi_select" ? "checkbox" : "radio"}
                            aria-checked={active}
                            onClick={() => toggleOption(opt)}
                            className={`flex min-h-[44px] w-full items-center gap-2.5 rounded-md border px-3.5 py-2.5 text-left text-sm transition-colors ${
                              active
                                ? "border-blue bg-blue/10 font-medium text-blue-deep"
                                : "border-line text-ink-soft hover:bg-card"
                            }`}
                          >
                            <span
                              aria-hidden
                              className={`flex h-4 w-4 shrink-0 items-center justify-center border text-[10px] leading-none ${
                                current.ui === "multi_select" ? "rounded-[4px]" : "rounded-full"
                              } ${active ? "border-blue-deep bg-blue-deep text-white" : "border-ink-faint/40"}`}
                            >
                              ✓
                            </span>
                            {opt}
                          </button>
                        );
                      })}
                      <input
                        aria-label="Other"
                        maxLength={500}
                        className={inputClass}
                        placeholder="Other — type your own answer…"
                        value={customs[current.key] ?? ""}
                        onChange={(e) =>
                          setCustoms((p) => ({ ...p, [current.key]: e.target.value }))
                        }
                      />
                      <textarea
                        aria-label="Optional detail"
                        maxLength={2000}
                        className={`${inputClass} min-h-[64px] resize-y`}
                        placeholder="Want to tell us more? (optional)"
                        value={details[current.key] ?? ""}
                        onChange={(e) =>
                          setDetails((p) => ({ ...p, [current.key]: e.target.value }))
                        }
                      />
                      <DictateButton
                        onText={(t) =>
                          setDetails((p) => ({
                            ...p,
                            [current.key]: p[current.key] ? `${p[current.key]} ${t}` : t,
                          }))
                        }
                      />
                    </div>
                  ) : current.multiline ? (
                    <>
                      <textarea
                        id="sop-answer"
                        ref={inputRef as RefObject<HTMLTextAreaElement>}
                        className={`${inputClass} min-h-[120px] resize-y leading-relaxed`}
                        placeholder={current.example || "Type your answer…"}
                        value={answers[current.key] ?? ""}
                        maxLength={4000}
                        onChange={(e) => answerCurrent(e.target.value)}
                        rows={5}
                      />
                      <div className="mt-1 flex items-center justify-between gap-3">
                        <DictateButton
                          onText={(t) =>
                            answerCurrent(
                              answers[current.key] ? `${answers[current.key]} ${t}` : t
                            )
                          }
                        />
                        <span className="text-[11px] text-ink-faint">
                          {(answers[current.key] ?? "").length}/4000
                        </span>
                      </div>
                    </>
                  ) : (
                    <input
                      id="sop-answer"
                      ref={inputRef as RefObject<HTMLInputElement>}
                      maxLength={500}
                      className={inputClass}
                      placeholder={current.example || "Type your answer…"}
                      value={answers[current.key] ?? ""}
                      onChange={(e) => answerCurrent(e.target.value)}
                    />
                  )}
                </Field>
                <div className="sticky bottom-0 -mx-6 flex flex-wrap items-center justify-between gap-3 border-t border-line bg-card/95 px-6 py-3 backdrop-blur sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:px-0 sm:py-1 sm:backdrop-blur-none">
                  <button
                    onClick={prevQuestion}
                    disabled={qIndex === 0 || followupLoading}
                    className="inline-flex min-h-[44px] items-center gap-1.5 px-2 text-sm font-medium text-ink-faint transition-colors hover:text-ink disabled:opacity-40"
                  >
                    <ArrowLeft className="h-4 w-4" /> Back
                  </button>
                  <div className="flex items-center gap-3">
                    {(current.skippable ?? current.importance !== "required") && (
                      <button
                        onClick={skipCurrent}
                        disabled={followupLoading}
                        className="inline-flex min-h-[44px] items-center gap-1.5 px-2 text-sm font-medium text-ink-faint transition-colors hover:text-ink disabled:opacity-40"
                      >
                        <SkipForward className="h-4 w-4" /> Skip
                      </button>
                    )}
                    <Button variant="primary" onClick={nextQuestion} loading={followupLoading}>
                      {followupLoading
                        ? "Thinking…"
                        : qIndex + 1 < questions.length
                          ? "Continue"
                          : "Check answers"}{" "}
                      {!followupLoading && <ArrowRight className="h-4 w-4" />}
                    </Button>
                  </div>
                </div>
              </motion.div>
            )}

            {phase === "check" && (
              <motion.div key="check" {...fade} className="space-y-5">
                <div>
                  <h3 className="font-serif text-lg font-semibold">Check your answers</h3>
                  <p className="mt-1 text-sm leading-relaxed text-ink-soft">
                    These are the only facts the draft may use. Fix anything wrong now — a draft
                    built on a wrong fact is worse than no draft.
                  </p>
                </div>
                {error && (
                  <DangerAlert title={networkError ? "Connection problem" : "SOP service note"}>
                    {error} You can still review and edit your answers below.
                  </DangerAlert>
                )}
                {plan && <KnownPanel known={plan.known} answers={answers} />}
                <SpecificityMeter answers={answers} target={target} />
                {questions.length > 0 ? (
                  <ul className="divide-y divide-line rounded-md border border-line">
                    {questions.map((q, i) => {
                      const v = (answers[q.key] ?? "").trim();
                      return (
                        <li key={q.key} className="flex items-start justify-between gap-3 px-4 py-3">
                          <div className="min-w-0">
                            <p className="text-xs font-semibold uppercase tracking-wide text-ink-faint">
                              {q.label || q.question}
                            </p>
                            <p className={`mt-1 whitespace-pre-wrap text-sm leading-relaxed ${v ? "text-ink-soft" : "italic text-amber"}`}>
                              {v || "Not answered yet"}
                            </p>
                          </div>
                          <button
                            onClick={() => editAnswer(i)}
                            className="inline-flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-md border border-line-strong px-3 text-sm font-semibold text-blue-deep hover:border-blue/60"
                          >
                            <Pencil className="h-3.5 w-3.5" /> Edit
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="text-sm leading-relaxed text-ink-soft">
                    {error
                      ? "The question service did not respond, so no questions were loaded. Your saved answers are kept below in the outline — check them carefully, or close and try again in a moment."
                      : "Your profile already holds the facts we need. Nothing else to answer."}
                  </p>
                )}
                {plan && !plan.can_generate && plan.blocking_reasons.length > 0 && (
                  <Callout>
                    The writing service may still ask for: {plan.blocking_reasons.join(" ")} You can
                    continue and try — nothing here is hard-blocked by this screen.
                  </Callout>
                )}
                <div className="sticky bottom-0 -mx-6 flex flex-wrap items-center gap-3 border-t border-line bg-card/95 px-6 py-3 backdrop-blur sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:px-0 sm:backdrop-blur-none">
                  <Button variant="primary" onClick={() => { setError(""); setPhase("outline"); }}>
                    Looks right — see my outline <ArrowRight className="h-4 w-4" />
                  </Button>
                  {questions.length > 0 && (
                    <Button variant="link" onClick={() => editAnswer(0)}>
                      Go through questions again
                    </Button>
                  )}
                </div>
              </motion.div>
            )}

            {phase === "outline" && (
              <motion.div key="outline" {...fade} className="space-y-5">
                <div>
                  <h3 className="font-serif text-lg font-semibold">Approve your outline</h3>
                  <p className="mt-1 text-sm leading-relaxed text-ink-soft">
                    Six sections, built only from facts you gave above. Turn a section off if it
                    does not fit you, pick a tone, then approve. No section invents evidence.
                  </p>
                </div>
                <SpecificityMeter answers={answers} target={target} />
                <ol className="space-y-3">
                  {outlineSections(answers, target).map((sec, i) => {
                    const on = includedSections[sec.id] !== false;
                    return (
                      <li key={sec.id} className={`well p-4 ${on ? "" : "opacity-55"}`}>
                        <label className="flex min-h-[44px] cursor-pointer items-start gap-3">
                          <input
                            type="checkbox"
                            className="mt-1 h-4 w-4 accent-[#7A6234]"
                            checked={on}
                            onChange={(e) =>
                              setIncludedSections((p) => ({ ...p, [sec.id]: e.target.checked }))
                            }
                          />
                          <span className="min-w-0">
                            <span className="font-serif text-base font-semibold">
                              {i + 1}. {sec.title}
                            </span>
                            <span className="mt-0.5 block text-xs leading-relaxed text-ink-faint">
                              {sec.purpose}
                            </span>
                          </span>
                        </label>
                        {sec.facts.length > 0 ? (
                          <ul className="mt-2.5 list-disc space-y-1 pl-10 text-sm leading-relaxed text-ink-soft">
                            {sec.facts.map((f) => (
                              <li key={f}>{f}</li>
                            ))}
                          </ul>
                        ) : (
                          <p className="mt-2.5 pl-10 text-sm italic text-amber">
                            No fact from you yet for this section — go back and add one, or turn
                            the section off.
                          </p>
                        )}
                      </li>
                    );
                  })}
                </ol>
                <fieldset>
                  <legend className="text-sm font-semibold">Tone</legend>
                  <div className="mt-2 flex flex-wrap gap-2" role="radiogroup" aria-label="Tone">
                    {(["Neutral", "Confident", "Research-focused"] as Tone[]).map((t) => (
                      <button
                        key={t}
                        type="button"
                        role="radio"
                        aria-checked={tone === t}
                        onClick={() => setTone(t)}
                        className={`min-h-[44px] rounded-full border px-4 text-sm font-semibold transition-colors ${
                          tone === t
                            ? "border-blue bg-blue/10 text-blue-deep"
                            : "border-line text-ink-soft hover:bg-paper"
                        }`}
                      >
                        {t}
                      </button>
                    ))}
                  </div>
                </fieldset>
                <label className="well flex min-h-[44px] cursor-pointer items-start gap-3 p-4">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-4 w-4 accent-[#7A6234]"
                    checked={research}
                    onChange={(e) => setResearch(e.target.checked)}
                  />
                  <span>
                    <span className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                      <Globe className="h-4 w-4 text-blue-deep" /> Try live web research (beta)
                    </span>
                    <span className="mt-0.5 block text-xs leading-relaxed text-ink-faint">
                      Attempts to fetch public programme details. It can fail or be out of date,
                      and anything it adds still needs checking on the official page. Slower.
                    </span>
                  </span>
                </label>
                {error && (
                  <DangerAlert title="One more step needed">
                    {error}{" "}
                    <button className="font-semibold underline" onClick={generate}>
                      Try again
                    </button>
                  </DangerAlert>
                )}
                <div className="sticky bottom-0 -mx-6 flex flex-wrap items-center gap-3 border-t border-line bg-card/95 px-6 py-3 backdrop-blur sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:px-0 sm:backdrop-blur-none">
                  <Button variant="primary" onClick={generate}>
                    <Sparkles className="h-4 w-4" /> Approve outline — write my draft
                  </Button>
                  <Button variant="link" onClick={() => { setError(""); setPhase("check"); }}>
                    <ArrowLeft className="h-4 w-4" /> Back to answers
                  </Button>
                  <span className="text-xs text-ink-faint">Writing can take 1–2 minutes.</span>
                </div>
              </motion.div>
            )}

            {phase === "generating" && (
              <motion.div
                key="generating"
                {...fade}
                className="flex flex-col items-center gap-4 py-16 text-center"
              >
                <Spinner
                  label={
                    research
                      ? "Researching the program, then drafting…"
                      : "Drafting your statement of purpose…"
                  }
                />
                <p className="max-w-sm text-sm leading-relaxed text-ink-faint">
                  This can take 1–2 minutes — please keep this open. The draft is built only from
                  details you entered. Read every line, remove anything untrue, and rewrite it in
                  your own words before using it. It does not guarantee admission, it is not made
                  to hide AI use, and some universities require work that is entirely your own —
                  check their AI policy.
                </p>
              </motion.div>
            )}

            {phase === "revising" && (
              <motion.div
                key="revising"
                {...fade}
                className="flex flex-col items-center gap-3 py-16 text-center"
              >
                <Spinner label="Revising your statement… this can take 1–2 minutes." />
              </motion.div>
            )}

            {phase === "result" && result && (
              <motion.div key="result" {...fade} className="space-y-5">
                <ResultView
                  result={result}
                  draft={draft}
                  target={target}
                  showRevise={showRevise}
                  reviseFeedback={reviseFeedback}
                  onToggleRevise={() => setShowRevise((v) => !v)}
                  onFeedback={setReviseFeedback}
                  onRevise={revise}
                  copied={copied}
                  copyError={copyError}
                  onChip={(feedback) => reviseWith(feedback)}
                  onCopy={copyDraft}
                  onDownload={downloadDraft}
                  onRegenerate={generate}
                  onContinueApplication={onContinueApplication ?? (() => setVerifyOpen(true))}
                  error={error}
                  networkError={networkError}
                />
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </motion.div>
      {verifyOpen && (
        <VerifyFlow
          university={university}
          profile={profile}
          onClose={() => setVerifyOpen(false)}
        />
      )}
    </div>,
    document.body
  );
}

// ── result view ─────────────────────────────────────────────────────────────

function ResultView({
  result,
  draft,
  target,
  showRevise,
  reviseFeedback,
  onToggleRevise,
  copied,
  copyError,
  onChip,
  onFeedback,
  onRevise,
  onCopy,
  onDownload,
  onRegenerate,
  onContinueApplication,
  error,
  networkError,
}: {
  result: SopGenerateResponse;
  draft: string;
  target: SopUniversityTarget;
  showRevise: boolean;
  reviseFeedback: string;
  onToggleRevise: () => void;
  copied: boolean;
  copyError: string;
  onChip: (feedback: string) => void;
  onFeedback: (v: string) => void;
  onRevise: () => void;
  onCopy: () => void;
  onDownload: () => void;
  onRegenerate: () => void;
  onContinueApplication: () => void;
  error: string;
  networkError: boolean;
}) {
  const q = result.quality;
  const [showChips, setShowChips] = useState(false);
  const paragraphs = draft.split(/\n\s*\n/).map((para) => para.trim()).filter(Boolean);
  const trueWords = draft.split(/\s+/).filter(Boolean).length;
  const wordTarget = q.target_word_count ?? result.word_target;
  return (
    <div className="space-y-5">
      {/* Clean document view: the complete SOP reads like a real SOP first. */}
      <article className="rounded-2xl border border-line bg-card px-5 py-7 shadow-sm sm:px-10 sm:py-10">
        <header className="mb-7 text-center">
          <h2 className="font-serif text-2xl font-semibold text-ink sm:text-3xl">
            Statement of Purpose
          </h2>
          <p className="mt-2 text-sm text-ink-soft">
            {target.course_name} · {target.university_name}
          </p>
          <p className="mt-1 text-xs text-ink-faint">
            {trueWords}{wordTarget ? ` / ${wordTarget}` : ""} words · {paragraphs.length} paragraphs
            {" · "}
            {result.provider === "template" || !result.generated_with_ai
              ? "Written by: UniQ template (no AI)"
              : `Written by: ${result.provider ?? "AI"}${result.model ? ` · ${result.model}` : ""}`}
          </p>
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
            <Button variant="primary" onClick={onCopy}>
              <Copy className="h-4 w-4" /> {copied ? "Copied" : "Copy full SOP"}
            </Button>
            <Button variant="soft" onClick={onDownload}>
              <Download className="h-4 w-4" /> Download
            </Button>
            <Button variant="outline" onClick={() => setShowChips((v) => !v)}>
              <Pencil className="h-4 w-4" /> {showChips ? "Hide paragraph edits" : "Edit a paragraph"}
            </Button>
          </div>
        </header>
        <div className="space-y-5">
          {paragraphs.map((para, i) => (
            <div key={i} className="group">
              <p className="whitespace-pre-wrap font-serif text-base leading-[1.9] text-ink">
                {para}
              </p>
              {showChips && (
                <div className="mt-1.5 flex flex-wrap gap-1.5" aria-label={`Edit paragraph ${i + 1}`}>
                  {PARAGRAPH_CHIPS.map((chip) => (
                    <button
                      key={chip.label}
                      type="button"
                      onClick={() =>
                        onChip(
                          `Paragraph ${i + 1} only — ${chip.instruction} Keep every other paragraph ` +
                            `unchanged, keep all facts exactly as the student gave them, and do not ` +
                            `add new claims. Paragraph ${i + 1} currently reads: "${para}"`
                        )
                      }
                      className="min-h-[44px] rounded-full border border-line px-3 text-xs font-semibold text-ink-soft transition-colors hover:border-blue/60 hover:text-blue-deep"
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
        {copyError && (
          <p className="mt-4 rounded-md bg-amber-wash px-3 py-2 text-center text-xs font-medium text-amber" role="alert">
            {copyError}
          </p>
        )}
        <footer className="mt-8 border-t border-line pt-4 text-center text-xs text-ink-faint">
          Edit before any use. {result.disclaimer}
        </footer>
      </article>

      {/* Warnings stay small, below the document. */}
      <div className="space-y-1.5 text-xs leading-relaxed text-ink-soft">
        {result.warnings.map((w, i) => (
          <p key={i}>{w}</p>
        ))}
        <VerificationNotice status={result.research_status} />
        <p>
          Before any use: check this university&apos;s AI policy, confirm every fact is yours and
          true, and rewrite in your own voice. This draft does not guarantee admission and is not
          made to hide AI use. Real submission stays locked here — submit only on the official
          university portal, yourself.
        </p>
      </div>

      {result.change_note && <Hint>What changed: {result.change_note}</Hint>}

      {result.key_points.length > 0 && (
        <InsightPanel
          tone="green"
          title="Key points covered"
          points={result.key_points}
          empty="—"
        />
      )}

      <div className="well p-4">
        <p className="mb-3 flex items-center gap-2 font-serif text-base font-semibold text-ink-soft">
          <FileText className="h-4 w-4" aria-hidden /> Quality check
        </p>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2.5 text-sm sm:grid-cols-3">
          <Stat k="Length" v={q.length_verdict} />
          <Stat k="Words" v={String(trueWords)} />
          <Stat k="Paragraphs" v={String(paragraphs.length)} />
          <Stat
            k="Target"
            v={
              (q.target_word_count ?? result.word_target)
                ? `${q.target_word_count ?? result.word_target} words${
                    q.delta_words != null && q.delta_words !== 0
                      ? ` (${q.delta_words > 0 ? "+" : ""}${q.delta_words})`
                      : ""
                  }`
                : "default"
            }
          />
          <Stat k="Clichés" v={String(q.cliche_count)} />
          <Stat k="Placeholders" v={String(q.placeholder_count)} />
        </dl>
        {q.placeholder_count > 0 && (
          <Callout>
            Your draft still has {q.placeholder_count} bracketed placeholder
            {q.placeholder_count > 1 ? "s" : ""} — fill in the missing details or answer the related
            question and regenerate for a cleaner statement.
          </Callout>
        )}
      </div>

      {result.evidence_ledger && result.evidence_ledger.total > 0 && (
        <EvidenceLedgerPanel ledger={result.evidence_ledger} />
      )}

      {error && (
        <DangerAlert title={networkError ? "Connection problem" : "Revision failed"}>
          {error}
          {networkError && (
            <>
              {" "}
              <button className="font-semibold underline" onClick={onRevise}>
                Try again
              </button>
            </>
          )}
        </DangerAlert>
      )}

      <div className="sticky bottom-0 -mx-6 flex flex-wrap items-center gap-3 border-t border-line bg-card/95 px-6 py-3 backdrop-blur sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:px-0 sm:backdrop-blur-none">
        <Button variant="primary" onClick={onContinueApplication}>
          <ArrowRight className="h-4 w-4" /> Continue application
        </Button>
        <Button variant="soft" onClick={onCopy}>
          <Copy className="h-4 w-4" /> {copied ? "Copied" : "Copy full SOP"}
        </Button>
        <Button variant="soft" onClick={onDownload}>
          <Download className="h-4 w-4" /> Download
        </Button>
        <Button variant="outline" onClick={onToggleRevise}>
          <RefreshCw className="h-4 w-4" /> {showRevise ? "Cancel" : "Other changes…"}
        </Button>
        <Button variant="link" onClick={onRegenerate}>
          <Sparkles className="h-4 w-4" /> Regenerate
        </Button>
      </div>

      <AnimatePresence initial={false}>
        {showRevise && (
          <motion.div
            key="revise"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.2, ease: "easeOut" }}
            className="overflow-hidden"
          >
            <div className="well space-y-3 p-4">
              <Field
                label="Anything else? Describe the change in your own words"
                htmlFor="sop-revise-feedback"
                hint="e.g. Make the opening more personal, emphasise my data science projects, shorten the conclusion."
              >
                <textarea
                  id="sop-revise-feedback"
                  className={`${inputClass} min-h-[90px] resize-y leading-relaxed`}
                  placeholder="Describe the changes you want…"
                  value={reviseFeedback}
                  maxLength={2000}
                  onChange={(e) => onFeedback(e.target.value)}
                  rows={3}
                />
                <span className="mt-1 block text-right text-[11px] text-ink-faint">
                  {reviseFeedback.length}/2000
                </span>
              </Field>
              <Button variant="primary" onClick={onRevise} disabled={!reviseFeedback.trim()}>
                <RefreshCw className="h-4 w-4" /> Apply revision
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

// ── small presentational helpers ────────────────────────────────────────────

/**
 * Evidence ledger: every draft sentence traced to a source the student can
 * defend (their answer, the chosen target, or a verified programme page).
 * Unsupported material claims are listed first and must be fixed or removed
 * before any use. Tap a traced sentence to see the exact source text.
 */
function EvidenceLedgerPanel({ ledger }: { ledger: SopEvidenceLedger }) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const flagged = ledger.entries.filter((e) => e.status === "unsupported");
  const traced = ledger.entries.filter((e) => e.status === "supported");
  const visibleTraced = showAll ? traced : traced.slice(0, 5);
  return (
    <div className="well p-4">
      <p className="mb-1 flex items-center gap-2 font-serif text-base font-semibold text-ink-soft">
        <BadgeCheck className="h-4 w-4" aria-hidden /> Evidence ledger
      </p>
      <p className="mb-3 text-sm leading-relaxed text-ink-soft">
        {ledger.passed
          ? `No untraced factual claim was detected by UniQ's checker. That is a check, not a guarantee: read every sentence and remove anything you cannot prove. ${ledger.supported} of ${ledger.total} sentences traced to your answers or the programme you chose; the rest are your goals and judgement.`
          : `${ledger.unsupported} sentence${ledger.unsupported > 1 ? "s make" : " makes"} a claim that does not trace to your answers. Fix or remove ${ledger.unsupported > 1 ? "them" : "it"} before using this draft. A claim you cannot defend can hurt your application.`}
      </p>
      {flagged.length > 0 && (
        <ul className="mb-3 space-y-2">
          {flagged.map((e) => (
            <li
              key={e.index}
              className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-900"
            >
              <span className="font-semibold">Not traced: </span>
              {e.sentence}
              {e.flags.map((f, i) => (
                <span key={i} className="block text-xs">{f}</span>
              ))}
            </li>
          ))}
        </ul>
      )}
      {traced.length > 0 && (
        <>
          <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-faint">
            Traced sentences — tap to see the source
          </p>
          <ul className="space-y-1.5">
            {visibleTraced.map((e) => (
              <li key={e.index}>
                <button
                  type="button"
                  onClick={() => setOpenIndex(openIndex === e.index ? null : e.index)}
                  className="min-h-[44px] w-full rounded-lg border border-line px-3 py-2 text-left text-sm text-ink-soft transition-colors hover:border-blue/60"
                  aria-expanded={openIndex === e.index}
                >
                  {e.sentence}
                  <span className="block text-xs font-semibold text-emerald-700">
                    Source: {e.source_label}
                  </span>
                  {openIndex === e.index && e.source_excerpt && (
                    <span className="mt-1 block border-l-2 border-emerald-500 pl-2 text-xs italic">
                      “{e.source_excerpt}”
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
          {traced.length > 5 && (
            <button
              type="button"
              onClick={() => setShowAll((v) => !v)}
              className="mt-2 min-h-[44px] text-sm font-semibold text-blue-deep underline"
            >
              {showAll ? "Show fewer" : `Show all ${traced.length} traced sentences`}
            </button>
          )}
        </>
      )}
    </div>
  );
}

/**
 * Clean verification status derived from the backend's structured
 * `research_status`. Students see a calm one-liner at most — never raw
 * errors, URLs, or internal tool messages. Silent statuses render nothing.
 */
function VerificationNotice({ status }: { status: SopGenerateResponse["research_status"] }) {
  if (status === "verified" || status === "partial") {
    return (
      <Hint>
        <BadgeCheck className="mr-1 inline h-4 w-4 text-emerald-600" aria-hidden />
        Some university details were matched to official public sources during research. That does
        not verify every claim in this draft. Check each fact against the official programme page.
      </Hint>
    );
  }
  if (status === "disabled" || status === "skipped" || status === "not_run") {
    return null;
  }
  // failed | timeout | unavailable | no_results: degrade gracefully and quietly.
  return (
    <Hint>
      Some external university details could not be verified. Do not rely on programme-specific
      claims in this draft until you check them on the official programme page.
    </Hint>
  );
}

// ── adaptive-interview pieces ───────────────────────────────────────────────

/** Fields the backend's follow-up engine can probe (services/interview.py). */
const FOLLOWUP_KEYS = new Set([
  "why_this_field",
  "work_experience",
  "research_or_projects",
  "career_goals_short_term",
]);

function isSelectUI(ui?: string): boolean {
  return ui === "single_select" || ui === "multi_select";
}

/**
 * Fold follow-up answers (stored under synthetic `parent__probe` keys) back
 * into their parent field before generation, so the API schema — which knows
 * only the 13 canonical fields — keeps every word the student wrote.
 */
function mergeFollowUps(a: SopStudentProfile): SopStudentProfile {
  const out: SopStudentProfile = { ...a };
  Object.keys(out).forEach((k) => {
    if (!k.includes("__")) return;
    const parent = k.split("__")[0] as keyof SopStudentProfile;
    const v = out[k];
    if (typeof v === "string" && v.trim()) {
      out[parent] = out[parent] ? `${out[parent]}\n\n${v}` : v;
    }
    delete out[k];
  });
  return out;
}

/**
 * Category progress — deliberately NOT "Question X of Y": the interview has
 * no fixed length. Chips show which areas are covered (✓), active (●) and
 * still open (○).
 */
function InterviewProgress({ questions, index }: { questions: SopQuestion[]; index: number }) {
  const cats: string[] = [];
  questions.forEach((q) => {
    if (!cats.includes(q.category)) cats.push(q.category);
  });
  const activeCat = questions[index]?.category;
  const passed = new Set(questions.slice(0, index).map((q) => q.category));
  return (
    <div>
      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-faint">
        Building your SOP profile
      </p>
      <div className="flex flex-wrap gap-1.5">
        {cats.map((c) => {
          const done = passed.has(c) && c !== activeCat;
          const active = c === activeCat;
          return (
            <span
              key={c}
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
                done
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-600"
                  : active
                    ? "border-blue bg-blue/10 text-blue-deep"
                    : "border-line text-ink-faint"
              }`}
            >
              {done ? "✓ " : active ? "● " : "○ "}
              {c}
            </span>
          );
        })}
      </div>
    </div>
  );
}

/**
 * "UniQ remembers you" panel — everything already known from the profile,
 * shown once and never asked again.
 */
function KnownPanel({
  known,
  answers,
}: {
  known: { key: string; label: string }[];
  answers: SopStudentProfile;
}) {
  if (!known.length) return null;
  return (
    <div className="well rounded-lg p-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-blue-deep">
        Already in your UniQ profile
      </p>
      <ul className="mt-2 space-y-1">
        {known.map((k) => {
          const v = answers[k.key] ?? "";
          return (
            <li key={k.key} className="flex items-baseline justify-between gap-3 text-sm">
              <span className="shrink-0 text-ink-faint">{k.label}</span>
              <span className="truncate text-right font-medium text-ink-soft">
                {v.length > 70 ? `${v.slice(0, 70)}…` : v}{" "}
                <span aria-hidden className="text-emerald-600">
                  ✓
                </span>
              </span>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-xs text-ink-faint">
        We won&apos;t ask for anything you&apos;ve already told us.
      </p>
    </div>
  );
}

function Spinner({ label }: { label: string }) {
  return (
    <div className="flex flex-col items-center gap-3" role="status" aria-live="polite">
      <div className="h-10 w-10 animate-spin rounded-full border-2 border-blue/30 border-t-blue-deep" aria-hidden />
      <p className="text-sm font-medium text-ink-soft">{label}</p>
    </div>
  );
}

function Stat({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-baseline gap-2">
      <dt className="text-xs font-semibold uppercase tracking-wide text-ink-faint">{k}</dt>
      <dd className="font-medium text-ink-soft">{v}</dd>
    </div>
  );
}

// ── motion presets ──────────────────────────────────────────────────────────

const fade = {
  initial: { opacity: 0 },
  animate: { opacity: 1 },
  exit: { opacity: 0 },
  transition: { duration: 0.2, ease: "easeOut" as const },
};

const stepFade = {
  initial: { opacity: 0, x: 14 },
  animate: { opacity: 1, x: 0 },
  exit: { opacity: 0, x: -14 },
  transition: { duration: 0.22, ease: "easeOut" as const },
};

// ── pure helpers ────────────────────────────────────────────────────────────

/**
 * Merge persisted answers with the freshly-derived ones. Narrative fields the
 * student already typed win (so a return visit doesn't re-ask). The
 * academic_achievements field is owned by the profile: keep the fresh
 * auto-derived value when the profile has scores, otherwise fall back to a
 * previously-typed answer so the student isn't re-asked.
 */
function mergeAnswers(fresh: SopStudentProfile, universityKey: string): SopStudentProfile {
  let persisted: Partial<SopStudentProfile> = {};
  try {
    const raw = localStorage.getItem(ANSWERS_KEY);
    if (raw) persisted = JSON.parse(raw) as Partial<SopStudentProfile>;
    // University-specific answer comes only from this university's slot;
    // any legacy global copy is ignored so it cannot leak across schools.
    delete persisted.why_this_university;
    const scoped = localStorage.getItem(`${ANSWERS_KEY}:${universityKey}`);
    if (scoped) {
      const s = JSON.parse(scoped) as Partial<SopStudentProfile>;
      if (typeof s.why_this_university === "string")
        persisted.why_this_university = s.why_this_university;
    }
  } catch {
    /* corrupt storage — start fresh */
  }
  const merged: SopStudentProfile = { ...fresh };
  (Object.keys(merged) as (keyof SopStudentProfile)[]).forEach((key) => {
    const p = persisted[key];
    if (key === "academic_achievements") {
      merged.academic_achievements =
        fresh.academic_achievements ?? (typeof p === "string" ? p : null);
    } else if (typeof p === "string") {
      (merged as Record<string, unknown>)[key] = p;
    }
  });
  return merged;
}

/**
 * The only error text a student ever sees. The real cause (HTTP status, error
 * body, stack) is logged server-side; the UI never surfaces backend messages,
 * diagnostics, env detail, or model internals.
 */
const FRIENDLY_ERROR = "We couldn't process your request right now. Please try again.";

function messageOf(e: unknown): string {
  // Connectivity failures carry their own safe, student-friendly wording.
  if (e instanceof NetworkError) return e.message;
  if (e instanceof ApiError && e.status === 403) {
    return (
      "SOP writing is not open for this session yet, so the service refused the request. " +
      "Anonymised testing is being unlocked in stages — your answers are saved on this device, " +
      "so please try again shortly. Real documents and final submission stay locked either way."
    );
  }
  // Structured HTTP errors already hold a curated, student-safe message
  // (safeErrorMessage on the client strips everything else from the body).
  if (e && typeof e === "object" && "kind" in e) {
    const kind = (e as { kind: unknown }).kind;
    if (kind === "http") {
      const m = (e as { message?: unknown }).message;
      if (typeof m === "string" && m.length > 0) return m;
    }
  }
  return FRIENDLY_ERROR;
}

/** Filesystem-safe slug for the download filename. */
function slug(s: string): string {
  return (
    s
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60) || "statement"
  );
}

// ── hybrid guided-interview pieces ──────────────────────────────────────────

const STAGES = ["Your story", "Check", "Outline", "Draft"] as const;

function StageProgress({ phase }: { phase: Phase }) {
  const active =
    phase === "checking" || phase === "interview" ? 0
    : phase === "check" ? 1
    : phase === "outline" ? 2
    : 3;
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1" aria-label="SOP progress">
      {STAGES.map((label, i) => (
        <li key={label} className="flex items-center gap-2">
          <span
            aria-current={i === active ? "step" : undefined}
            className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
              i < active
                ? "border-green/40 bg-green-wash text-green"
                : i === active
                  ? "border-blue bg-blue/10 text-blue-deep"
                  : "border-line text-ink-faint"
            }`}
          >
            {i < active ? "✓ " : `${i + 1}. `}
            {label}
          </span>
          {i < STAGES.length - 1 && <span aria-hidden className="text-ink-faint">→</span>}
        </li>
      ))}
    </ol>
  );
}

const STORY_KEYS = new Set([
  "why_this_field", "work_experience", "research_or_projects", "extracurriculars",
  "challenges_overcome", "unique_strengths", "knowledge_gap", "contribution",
]);
function isStoryQuestion(q: SopQuestion): boolean {
  return STORY_KEYS.has(q.key.split("__")[0]) || q.ui === "long_text" || q.ui === "optional_long_text";
}

/**
 * Specificity strength: five plain signals counted from the student's own
 * answers. Advisory only — it suggests fixes and never hard-blocks; the
 * backend minimum is the only gate.
 */
function specificity(answers: SopStudentProfile, target: SopUniversityTarget) {
  const merged = mergeFollowUps(answers);
  const all = Object.values(merged).filter(Boolean).join("\n");
  const named = new Set(
    (all.match(/(?<=[a-z,;] )[A-Z][A-Za-z]{2,}/g) ?? []).map((w) => w.trim())
  ).size;
  const numbers = (all.match(/\d+(?:\.\d+)?%?/g) ?? []).length;
  const moment = /\b(when|during|first time|built|led|failed|fixed|project|internship|competition|hackathon)\b/i.test(all);
  const goal = Boolean(
    (merged.career_goals_short_term ?? "").trim() || (merged.career_goals_long_term ?? "").trim()
  );
  const fitText = (merged.why_this_university ?? "").trim();
  const fit = fitText.length >= 20;
  const rows = [
    { label: "Named things", count: named, ok: named >= 2, fix: "Name real subjects, tools, projects or places instead of general words." },
    { label: "Numbers", count: numbers, ok: numbers >= 1, fix: "Add one honest number: marks, users, team size, rank, or time spent." },
    { label: "A real moment", count: moment ? 1 : 0, ok: moment, fix: "Add one specific moment: what happened, what you did, what changed." },
    { label: "Career goal", count: goal ? 1 : 0, ok: goal, fix: "Name the first job or research direction you want after this course." },
    { label: `Fit for ${target.university_name}`, count: fit ? 1 : 0, ok: fit, fix: "Name a module, lab or feature of this programme and the gap it fills for you." },
  ];
  return { rows, score: rows.filter((r) => r.ok).length };
}

function SpecificityMeter({ answers, target }: { answers: SopStudentProfile; target: SopUniversityTarget }) {
  const { rows, score } = specificity(answers, target);
  const missing = rows.filter((r) => !r.ok);
  return (
    <div className="well p-4" aria-label="How specific your answers are">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-serif text-base font-semibold">Specificity strength</p>
        <p className="text-sm font-semibold text-blue-deep">{score} of 5 signals</p>
      </div>
      <div className="mt-2 h-2 overflow-hidden rounded-full bg-line" role="progressbar" aria-valuenow={score} aria-valuemin={0} aria-valuemax={5}>
        <div className="h-full rounded-full bg-blue transition-all" style={{ width: `${(score / 5) * 100}%` }} />
      </div>
      <ul className="mt-3 flex flex-wrap gap-1.5">
        {rows.map((r) => (
          <li key={r.label} className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${r.ok ? "border-green/40 bg-green-wash text-green" : "border-line text-ink-faint"}`}>
            {r.ok ? "✓" : "○"} {r.label}{r.count > 1 ? ` (${r.count})` : ""}
          </li>
        ))}
      </ul>
      {missing.length > 0 ? (
        <ul className="mt-2.5 list-disc space-y-1 pl-5 text-xs leading-relaxed text-ink-soft">
          {missing.map((r) => <li key={r.label}>{r.fix}</li>)}
        </ul>
      ) : (
        <p className="mt-2.5 text-xs leading-relaxed text-ink-soft">
          Strong material. Specific facts are what make a statement sound like you.
        </p>
      )}
      <p className="mt-2 text-xs text-ink-faint">
        This meter only suggests. It never blocks you — the writing service minimum is the only gate.
      </p>
    </div>
  );
}

function factSnippets(values: (string | null | undefined)[]): string[] {
  const out: string[] = [];
  values.forEach((v) => {
    (v ?? "").split(/\n+|;|(?<=[.!?])\s+/).map((x) => x.trim()).filter((x) => x.length >= 8)
      .forEach((x) => { if (out.length < 4 && !out.includes(x)) out.push(x.length > 160 ? `${x.slice(0, 160)}…` : x); });
  });
  return out;
}

function outlineSections(answers: SopStudentProfile, target: SopUniversityTarget) {
  const a = mergeFollowUps(answers);
  return [
    { id: "hook", title: "Hook — your moment", purpose: "One specific moment that led you here. No childhood dream, no famous quote.",
      facts: factSnippets([a.why_this_field, a.challenges_overcome]) },
    { id: "academic", title: "Academic base", purpose: "Your education and record, in plain facts.",
      facts: factSnippets([a.current_education, a.academic_achievements]) },
    { id: "proof", title: "Proof — what you have done", purpose: "Projects, work and strengths with your exact role.",
      facts: factSnippets([a.research_or_projects, a.work_experience, a.extracurriculars, a.unique_strengths]) },
    { id: "bridge", title: "Bridge — the gap this course fills", purpose: "What you cannot yet do, honestly stated. Gaps explained, never hidden.",
      facts: factSnippets([a.knowledge_gap, a.gap_explanation, a.challenges_overcome]) },
    { id: "fit", title: `Fit — why ${target.course_name} at ${target.university_name}`, purpose: "Named modules, labs or features tied to your gap. Check each on the official page.",
      facts: factSnippets([a.why_this_university, a.contribution]) },
    { id: "career", title: "Career — where this leads", purpose: "First role after graduation, then the longer direction.",
      facts: factSnippets([a.career_goals_short_term, a.career_goals_long_term, a.anything_else]) },
  ];
}

const PARAGRAPH_CHIPS = [
  { label: "Shorter", instruction: "make this paragraph shorter without losing any fact." },
  { label: "Simpler", instruction: "rewrite this paragraph in simpler, plainer English." },
  { label: "Add detail", instruction: "add detail to this paragraph using only facts the student already gave; if no such fact exists, leave it unchanged and say so in the change note." },
  { label: "Fix facts", instruction: "check this paragraph against the student's answers and fix any fact that does not match them; remove anything the student never said." },
];

/**
 * Optional dictation via the Web Speech API. Feature-detected, never
 * required, transcript lands in the editable text box, and UniQ stores no
 * audio (recognition itself is run by the browser vendor).
 */
function DictateButton({ onText }: { onText: (text: string) => void }) {
  const [listening, setListening] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const recRef = useRef<{ stop: () => void } | null>(null);
  const mediaRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  // Guards against the old failure modes: onerror + onend both firing
  // started two recordings, and tapping Stop with nothing heard
  // auto-started a recording the student never asked for.
  const modeRef = useRef<"speech" | "record" | null>(null);
  const userStoppedRef = useRef(false);
  const fallbackUsedRef = useRef(false);
  const gotTextRef = useRef(false);
  const interimRef = useRef("");
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mountedRef = useRef(true);

  function clearTimer() {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
  }
  function stopTracks() {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  }
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimer();
      try { recRef.current?.stop(); } catch { /* already stopped */ }
      try {
        if (mediaRef.current && mediaRef.current.state !== "inactive") mediaRef.current.stop();
      } catch { /* already stopped */ }
      stopTracks();
    };
  }, []);

  const hasSpeech = typeof window !== "undefined" &&
    Boolean((window as unknown as Record<string, unknown>).SpeechRecognition ||
            (window as unknown as Record<string, unknown>).webkitSpeechRecognition);
  const hasRecorder = typeof window !== "undefined" &&
    typeof MediaRecorder !== "undefined" &&
    Boolean(navigator.mediaDevices?.getUserMedia);

  function finishSpeech(fallbackNote: string) {
    // Runs at most once per speech attempt, whichever of
    // onerror/onend arrives first.
    if (modeRef.current !== "speech") return;
    modeRef.current = null;
    clearTimer();
    recRef.current = null;
    if (!mountedRef.current) return;
    setListening(false);
    if (gotTextRef.current) {
      setNote("Added below. Please check names and numbers, then edit.");
      return;
    }
    if (interimRef.current.trim()) {
      onText(interimRef.current.trim());
      interimRef.current = "";
      setNote("Added what was heard. Please check it carefully, then edit.");
      return;
    }
    if (userStoppedRef.current) {
      setNote("Stopped. Nothing was added. Type, or tap Speak to try again.");
      return;
    }
    if (hasRecorder && !fallbackUsedRef.current) {
      fallbackUsedRef.current = true;
      setNote(fallbackNote);
      void recordAndTranscribe();
      return;
    }
    setNote("Nothing was heard. Try again in a quieter place, type, or use your keyboard mic key.");
  }

  async function recordAndTranscribe() {
    // iPhone route: record audio, server transcribes (no audio stored).
    if (modeRef.current === "record" || busy) return;
    modeRef.current = "record";
    userStoppedRef.current = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current) { stream.getTracks().forEach((t) => t.stop()); return; }
      streamRef.current = stream;
      const mime = ["audio/mp4", "audio/webm", "audio/ogg"].find(
        (m) => MediaRecorder.isTypeSupported(m)) || "";
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      rec.onerror = () => {
        clearTimer(); stopTracks(); mediaRef.current = null; modeRef.current = null;
        if (mountedRef.current) {
          setListening(false);
          setNote("Recording failed in this browser. Type your answer, or use your keyboard mic key.");
        }
      };
      rec.onstop = async () => {
        clearTimer(); stopTracks(); mediaRef.current = null; modeRef.current = null;
        if (!mountedRef.current) return;
        setListening(false);
        const blob = new Blob(chunks, { type: rec.mimeType || "audio/mp4" });
        if (!blob.size) { setNote("Nothing was recorded. Try again, or type."); return; }
        setBusy(true); setNote("Listening to your recording…");
        try {
          const form = new FormData();
          form.append("file", blob, blob.type.includes("webm") ? "voice.webm" : "voice.m4a");
          const out = await api.sopTranscribe(form);
          if (!mountedRef.current) return;
          if (out.text?.trim()) { onText(out.text.trim()); setNote("Added below. Please check names and numbers, then edit."); }
          else setNote("Nothing was heard. Speak again, or type your answer.");
        } catch (e) {
          if (mountedRef.current) {
            setNote(e instanceof Error ? e.message : "Voice typing failed. Please type your answer.");
          }
        } finally { if (mountedRef.current) setBusy(false); }
      };
      mediaRef.current = rec;
      rec.start();
      setListening(true);
      setNote("Recording… speak now, then tap Stop. Recording stops by itself after 90 seconds.");
      timerRef.current = setTimeout(() => {
        if (mediaRef.current && mediaRef.current.state !== "inactive") mediaRef.current.stop();
      }, 90_000);
    } catch (e) {
      modeRef.current = null;
      stopTracks();
      if (!mountedRef.current) return;
      setListening(false);
      const denied = e instanceof Error && /notallowed|permission|denied/i.test(`${e.name} ${e.message}`);
      setNote(denied
        ? "Microphone permission was blocked. Allow it in your browser settings, or type / use your keyboard mic key."
        : "Microphone could not start here. Type your answer, or use your keyboard mic key.");
    }
  }

  function toggle() {
    if (busy) return;
    if (listening) {
      userStoppedRef.current = true;
      clearTimer();
      if (mediaRef.current && mediaRef.current.state !== "inactive") mediaRef.current.stop();
      try { recRef.current?.stop(); } catch { finishSpeech(""); }
      return;
    }
    setNote("");
    gotTextRef.current = false;
    interimRef.current = "";
    userStoppedRef.current = false;
    fallbackUsedRef.current = false;
    if (!hasSpeech) { void recordAndTranscribe(); return; }
    const Ctor = ((window as unknown as Record<string, unknown>).SpeechRecognition ||
      (window as unknown as Record<string, unknown>).webkitSpeechRecognition) as new () => {
        lang: string; interimResults: boolean; continuous: boolean;
        onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
        onend: (() => void) | null; onerror: ((e: { error?: string }) => void) | null;
        start: () => void; stop: () => void;
      };
    const rec = new Ctor();
    rec.lang = "en-IN";
    rec.interimResults = true;
    rec.continuous = true;
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        const text = r[0]?.transcript?.trim() || "";
        if (!text) continue;
        if (r.isFinal) { gotTextRef.current = true; interimRef.current = ""; onText(text); }
        else interimRef.current = text;
      }
      if (mountedRef.current && interimRef.current) {
        setNote(`Hearing: “${interimRef.current.slice(0, 80)}” Tap Stop when done.`);
      }
    };
    rec.onend = () => finishSpeech("Browser voice heard nothing. Recording instead… speak, then tap Stop.");
    rec.onerror = (e) => {
      const code = e.error || "";
      if (code === "not-allowed" || code === "service-not-allowed" || code === "aborted") {
        // Permission/abort: a second mic prompt would fail the same
        // way. Say so plainly and leave typing as the route.
        userStoppedRef.current = true;
        finishSpeech("");
        if (mountedRef.current) {
          setNote("Microphone permission was blocked. Allow it in your browser settings, or type / use your keyboard mic key.");
        }
        return;
      }
      finishSpeech("Browser voice failed. Recording instead… speak, then tap Stop.");
    };
    recRef.current = rec;
    modeRef.current = "speech";
    setListening(true);
    setNote("Listening… speak now, then tap Stop. Listening stops by itself after 60 seconds.");
    timerRef.current = setTimeout(() => {
      userStoppedRef.current = true;
      try { recRef.current?.stop(); } catch { finishSpeech(""); }
    }, 60_000);
    try { rec.start(); } catch { finishSpeech("Browser voice could not start. Recording instead… speak, then tap Stop."); }
  }

  if (!hasSpeech && !hasRecorder) {
    return (
      <span className="text-[11px] leading-tight text-ink-faint" role="status">
        Voice typing is not supported in this browser. Type your answer, or tap the
        microphone key on your keyboard to dictate.
      </span>
    );
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={toggle}
        disabled={busy}
        aria-pressed={listening}
        aria-label={busy ? "Transcribing your recording" : listening ? "Stop voice typing" : "Speak your answer"}
        className={`inline-flex min-h-[44px] items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors disabled:opacity-50 ${
          listening ? "border-red/50 bg-red-wash text-red" : "border-line text-ink-soft hover:border-blue/60 hover:text-blue-deep"
        }`}
      >
        {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
        {busy ? "Transcribing…" : listening ? "Stop" : "Speak your answer"}
      </button>
      <span className="text-[11px] leading-tight text-ink-faint" role="status" aria-live="polite">
        {note || "English works best; Hinglish may mishear names and numbers, so check the text. Your browser or our server processes the voice to make text; UniQ stores no audio."}
      </span>
    </span>
  );
}
