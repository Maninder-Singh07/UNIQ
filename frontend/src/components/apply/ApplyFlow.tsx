"use client";

/**
 * ApplyFlow — the Apply-Now / Application Automation (Agent 4) surface.
 *
 * Same overlay pattern as SopFlow and VerifyFlow: a fixed, portal-mounted
 * full-viewport layer rendered on top of the results page, opened from the
 * card's Apply Now action (already verified) or chained from VerifyFlow's
 * report phase once verification passes. No route change, no separate tool.
 *
 * Journey position: University Agent -> SOP Agent -> Document Verification ->
 * Application Automation. The student never re-types anything already known —
 * name, scores, program, and verified documents all come from prior stages.
 *
 * Flow: resolve identity + catalogue id -> readiness gate -> live progress
 * (poll) -> pause/resume prompts (missing info / captcha / payment / submit)
 * -> success. The Apply Now button is always visible; it is *enabled* and
 * smoothly animates in only after readiness is confirmed.
 */

import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  BadgeCheck,
  CreditCard,
  FileUp,
  Globe,
  Loader2,
  PauseCircle,
  Send,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "@/lib/api";
import {
  buildApplyBody,
  buildApplyStudentId,
  checkApplyReadiness,
  createManualReview,
  getApplyApplication,
  resolveApplyUniversityId,
  resumeApply,
  ApplyError,
  startApply,
  verifyDocumentV2,
} from "@/lib/apply";
import { AnalysisCard, Callout, DangerAlert, Hint } from "@/components/ui/Panels";
import { BetaNote } from "@/components/ui/BetaNote";
import { Button } from "@/components/ui/Button";
import { Field, inputClass } from "@/components/ui/Field";
import type { StudentPayload, University } from "@/types/api";
import type {
  ApplyApplication,
  ApplyInboxItem,
  ApplyPendingAction,
  ApplyReadiness,
} from "@/types/apply";

const NAME_KEY = "study-abroad-student-name-v1";
const FRIENDLY_ERROR = "We couldn't process your request right now. Please try again.";

type Phase = "loading" | "gate" | "running" | "success" | "inbox";

const POLL_MS = 1200;

/** Stage timeline rendered on the running screen. */
const STAGES: { status: string; label: string; hint: string }[] = [
  {
    status: "Preparing Application",
    label: "Preparing your packet",
    hint: "Loading details you entered",
  },
  {
    status: "Checking Eligibility",
    label: "Checking listed requirements",
    hint: "Comparing entered scores with UniQ data",
  },
  {
    status: "Checking Documents",
    label: "Checking document list",
    hint: "Planning list only, not proof of genuineness",
  },
  {
    status: "Ready to Apply",
    label: "Packet ready to review",
    hint: "You review and submit on the official portal",
  },
  {
    status: "Application Started",
    label: "Packet started",
    hint: "UniQ does not open a portal session for you",
  },
  {
    status: "Filling Application",
    label: "Preparing packet fields",
    hint: "Nothing is submitted by UniQ",
  },
  {
    status: "Uploading Documents",
    label: "Document step",
    hint: "Upload documents yourself on the official portal",
  },
  {
    status: "Submitted",
    label: "Marked submitted by you",
    hint: "Only after you submit on the official portal",
  },
  {
    status: "Under Review",
    label: "Marked under review",
    hint: "Confirm status with the university directly",
  },
];

export function ApplyFlow({
  university,
  profile,
  fullName,
  verified,
  onClose,
}: {
  university: University | null;
  profile: StudentPayload;
  /** Carried from VerifyFlow when opened directly; falls back to storage. */
  fullName?: string;
  /** True when VerifyFlow passed verification and is handing off to Apply. */
  verified?: boolean;
  onClose: () => void;
}) {
  const [phase, setPhase] = useState<Phase>("gate");
  const [catalogue, setCatalogue] = useState<{ id: string; name: string }[]>([]);
  const [name, setName] = useState(fullName ?? "");
  const [nameTouched, setNameTouched] = useState(false);
  const [nameConfirmed, setNameConfirmed] = useState(!!fullName);
  const [readiness, setReadiness] = useState<ApplyReadiness | null>(null);
  const [error, setError] = useState("");
  const [needsVerify, setNeedsVerify] = useState(false);

  const [application, setApplication] = useState<ApplyApplication | null>(null);
  const [applicationId, setApplicationId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const pollRef = useRef<number | null>(null);

  // ── resolve identity + catalogue id once ──────────────────────────────────
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        let n = fullName ?? "";
        if (!n) {
          try {
            n = localStorage.getItem(NAME_KEY) ?? "";
          } catch {
            /* storage unavailable */
          }
        }
        if (!cancelled) {
          setName(n);
          if (n.trim()) setNameConfirmed(true);
        }
        const unis = await api.verifyUniversities();
        if (!cancelled) setCatalogue(unis);
        if (!cancelled) setPhase("gate");
      } catch {
        // Catalogue failed (slow tunnel): generic-<key> id still resolves
        // server-side, so continue without an error banner.
        if (!cancelled) setPhase("gate");
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── body scroll lock + escape ─────────────────────────────────────────────
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose, phase]);

  const universityId = useMemo(
    () => resolveApplyUniversityId(university, catalogue),
    [university, catalogue]
  );
  const program = (university?.courseName || profile.targetCourse || "").trim() || undefined;
  const nameReady = name.trim().length > 0;

  // ── readiness gate ────────────────────────────────────────────────────────
  async function loadReadiness() {
    if (!universityId) return;
    setBusy(true);
    setError("");
    try {
      const r = await checkApplyReadiness(buildApplyStudentId(name), universityId, program);
      setReadiness(r);
      setNeedsVerify(!(r.can_start ?? r.eligible));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  // Start readiness check as soon as we have id + (pre-verified or stored) name.
  useEffect(() => {
    if (phase !== "gate" || !universityId || !nameConfirmed || !nameReady) return;
    void loadReadiness();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, universityId, nameConfirmed]);

  // ── polling ────────────────────────────────────────────────────────────────
  function stopPoll() {
    if (pollRef.current != null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  function startPoll(id: string) {
    stopPoll();
    pollRef.current = window.setInterval(async () => {
      try {
        const app = await getApplyApplication(id);
        setApplication(app);
        if (isTerminal(app.status)) stopPoll();
      } catch {
        /* transient poll failures are tolerated; next tick retries */
      }
    }, POLL_MS);
  }

  useEffect(() => () => stopPoll(), []);

  // Terminal success -> success phase; failure stays visible with close allowed.
  useEffect(() => {
    if (!application) return;
    if (
      [
        "Submitted",
        "Under Review",
        "Conditional Offer",
        "Offer Letter",
        "Accepted",
        "Completed",
      ].includes(application.status)
    ) {
      stopPoll();
      setPhase("success");
    } else if (["Failed", "Rejected"].includes(application.status)) {
      stopPoll();
      setError(
        application.last_error ||
          `Application ${application.status.toLowerCase()}. You can close and try again.`
      );
    }
  }, [application]);

  // ── actions ────────────────────────────────────────────────────────────────
  async function begin() {
    if (!universityId) return;
    setBusy(true);
    setError("");
    try {
      const body = buildApplyBody(name, universityId, program);
      const started = await startApply(body);
      setApplicationId(started.application_id);
      setPhase("running");
      startPoll(started.application_id);
      try {
        setApplication(await getApplyApplication(started.application_id));
      } catch {
        /* poll fills */
      }
    } catch (e) {
      const msg = messageOf(e);
      const existing = e instanceof ApplyError ? e.existingApplicationId : null;
      if (existing) {
        // Duplicate guard: an active application already exists — resume it.
        setApplicationId(existing);
        setPhase("running");
        try {
          setApplication(await getApplyApplication(existing));
        } catch {
          /* poll will fill */
        }
        startPoll(existing);
      } else {
        setError(msg);
      }
    } finally {
      setBusy(false);
    }
  }

  async function submitAction(action: ApplyPendingAction, payload?: Record<string, unknown>) {
    if (!applicationId) return;
    setBusy(true);
    setError("");
    try {
      await resumeApply(applicationId, { action, payload });
      startPoll(applicationId);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  const pending = application?.pending_student_action ?? null;
  const paused = !!pending;
  const stageIndex = application
    ? STAGES.reduce(
        (acc, s, i) => (indexOfStatus(application.status) >= indexOfStatus(s.status) ? i : acc),
        0
      )
    : 0;

  // ── render ─────────────────────────────────────────────────────────────────
  if (typeof document === "undefined") return null;
  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70"
      role="dialog"
      aria-modal="true"
      aria-label="Application packet (beta gated)"
    >
      <motion.div
        initial={{ opacity: 0, y: 16, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.26, ease: "easeOut" }}
        className="panel relative my-8 w-full max-w-shell overflow-hidden rounded-3xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* header */}
        <header className="flex items-start justify-between gap-4 border-b border-line px-6 py-5 sm:px-8">
          <div className="min-w-0">
            <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-blue-deep">
              <Send className="h-4 w-4" aria-hidden /> Application packet (beta gated)
            </p>
            <h2 className="mt-1 truncate font-serif text-xl font-semibold sm:text-2xl">
              {university?.name ?? "Apply to your university"}
            </h2>
            <p className="mt-0.5 truncate text-[13px] text-ink-faint">
              {university
                ? `${university.city}, ${university.country} · ${program ?? university.courseName}`
                : "Prepare an application packet to review yourself"}
            </p>
          </div>
          <button
            onClick={onClose}
            disabled={phase === "loading"}
            aria-label="Close"
            className="rounded-full p-2 text-ink-faint transition-colors hover:bg-paper hover:text-ink disabled:opacity-40"
          >
            <X className="h-5 w-5" />
          </button>
        </header>

        <div className="px-6 py-6 sm:px-8 sm:py-7">
          <AnimatePresence mode="wait">
            {phase === "loading" && (
              <motion.div
                key="loading"
                {...fade}
                className="flex flex-col items-center gap-3 py-16 text-center"
              >
                <Spinner label="Preparing your application…" />
              </motion.div>
            )}

            {phase === "gate" && (
              <motion.div key="gate" {...fade} className="space-y-6">
                <p className="text-[15px] leading-relaxed text-ink-soft">
                  UniQ can prepare a packet from scores and programme details you entered. It does
                  not fill, submit, or pay on the official portal for you, and it cannot prove
                  documents are genuine. You review everything and submit yourself on the official
                  portal.
                </p>

                {(readiness?.next_action || application?.next_action) && (
                  <AnalysisCard
                    title="Your next step"
                    foot={
                      [
                        readiness?.deadline || application?.deadline
                          ? `Deadline: ${readiness?.deadline || application?.deadline}`
                          : null,
                        typeof (readiness?.readiness_percent ?? application?.readiness_percent) ===
                        "number"
                          ? `Internal packet checklist ${readiness?.readiness_percent ?? application?.readiness_percent}% complete`
                          : null,
                      ]
                        .filter(Boolean)
                        .join(" · ") || undefined
                    }
                  >
                    <p className="text-sm font-semibold text-ink">
                      {(readiness?.next_action || application?.next_action)?.label}
                    </p>
                    {(readiness?.next_action || application?.next_action)?.detail && (
                      <p className="mt-1 text-sm text-ink-soft">
                        {(readiness?.next_action || application?.next_action)?.detail}
                      </p>
                    )}
                    {(readiness?.next_action || application?.next_action)?.url && (
                      <a
                        className="mt-2 inline-block text-sm font-semibold underline"
                        href={
                          (readiness?.next_action || application?.next_action)?.url ?? undefined
                        }
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open official university portal
                      </a>
                    )}
                    {!!(readiness?.checklist || application?.checklist)?.length && (
                      <ol className="mt-4 space-y-2">
                        {(readiness?.checklist || application?.checklist)?.map((c) => (
                          <li key={c.key} className="flex items-start gap-2 text-sm">
                            <span aria-hidden>
                              {c.state === "done"
                                ? "✓"
                                : c.state === "waiting"
                                  ? "…"
                                  : c.state === "blocked"
                                    ? "🔒"
                                    : "○"}
                            </span>
                            <span
                              className={
                                c.state === "done" ? "text-ink-faint line-through" : "text-ink"
                              }
                            >
                              {c.label}
                              {c.detail && (
                                <span className="block text-xs text-ink-faint">{c.detail}</span>
                              )}
                            </span>
                          </li>
                        ))}
                      </ol>
                    )}
                  </AnalysisCard>
                )}

                {error && <DangerAlert title="Something went wrong">{error}</DangerAlert>}

                {/* one-time name confirm — only if VerifyFlow didn't already supply it */}
                {!nameConfirmed && (
                  <Field
                    label="Your full name (as it appears on your documents)"
                    hint="Used to label this packet. It does not prove identity or document genuineness."
                    error={nameTouched ? "Please add a name to label this packet." : undefined}
                    icon={<FileUp className="h-4 w-4" />}
                  >
                    <input
                      className={inputClass}
                      placeholder="e.g. Ananya Sharma"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && name.trim()) {
                          try {
                            localStorage.setItem(NAME_KEY, name.trim());
                          } catch {}
                          setNameConfirmed(true);
                        }
                      }}
                    />
                    <Button
                      variant="primary"
                      disabled={!name.trim()}
                      onClick={() => {
                        try {
                          localStorage.setItem(NAME_KEY, name.trim());
                        } catch {}
                        setNameConfirmed(true);
                      }}
                    >
                      Continue
                    </Button>
                  </Field>
                )}

                {/* readiness result */}
                {readiness && (
                  <AnalysisCard
                    title={
                      readiness.eligible
                        ? "Packet checks look complete"
                        : "A few things need attention first"
                    }
                    foot={`Readiness checked for ${readiness.university_name}`}
                  >
                    {readiness.eligible ? (
                      <p className="text-[15px] leading-relaxed text-ink-soft">
                        Listed checks look complete against details you entered. This does not prove
                        documents are genuine or that the university will accept the application.
                        Review and submit yourself on the official portal.
                      </p>
                    ) : (
                      <div className="space-y-3">
                        {readiness.eligibility_notes.length > 0 && (
                          <ul className="space-y-1.5 text-[15px] leading-relaxed text-ink-soft">
                            {readiness.eligibility_notes.map((n, i) => (
                              <li key={i} className="flex gap-2.5">
                                <span
                                  className="mt-[9px] h-1.5 w-1.5 flex-none rounded-full bg-amber"
                                  aria-hidden
                                />
                                {n}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </AnalysisCard>
                )}

                {readiness && needsVerify && (
                  <Callout>
                    <span className="font-semibold">Before you can apply: </span>
                    resolve the eligibility items listed above for {readiness.university_name}.
                    Documents are collected just-in-time during the application — you don&apos;t
                    need them yet.
                  </Callout>
                )}

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  {/* Apply Now is always visible; enabled with a smooth animation when ready. */}
                  <motion.span
                    animate={
                      readiness?.eligible
                        ? {
                            scale: [1, 1.04, 1],
                            boxShadow: [
                              "0 0 0px rgba(99,102,241,0)",
                              "0 0 24px rgba(99,102,241,0.35)",
                              "0 0 0px rgba(99,102,241,0)",
                            ],
                          }
                        : { scale: 1 }
                    }
                    transition={{ duration: 0.6, ease: "easeOut" }}
                    className="rounded-full inline-flex"
                  >
                    <Button
                      variant="primary"
                      onClick={() => {
                        if (!nameReady) {
                          setNameTouched(true);
                          return;
                        }
                        if (needsVerify) return;
                        void begin();
                      }}
                      disabled={
                        !(readiness?.can_start ?? readiness?.eligible) || busy || !universityId
                      }
                      loading={busy && phase === "gate"}
                    >
                      <Send className="h-4 w-4" />
                      {busy && !application
                        ? "Checking…"
                        : needsVerify
                          ? "Resolve issues to apply"
                          : "Apply now"}
                    </Button>
                  </motion.span>
                  {!readiness?.eligible && readiness && (
                    <span className="text-xs text-ink-faint">
                      Resolve the items above to enable Apply Now.
                    </span>
                  )}
                </div>

                {!readiness && (
                  <Hint>
                    <ShieldCheck className="h-4 w-4" aria-hidden />
                    This prepares a packet only. UniQ does not submit or pay for you.
                  </Hint>
                )}
              </motion.div>
            )}

            {phase === "running" && (
              <motion.div key="running" {...fade} className="space-y-5">
                {/* premium progress */}
                <AnalysisCard
                  title={application?.status ?? "Working on your application"}
                  foot={
                    application
                      ? `${application.university_name} · internal packet progress ${Math.round(application.progress ?? 0)}%`
                      : "Preparing your packet…"
                  }
                >
                  {/* progress bar */}
                  <div className="mt-1 h-2 overflow-hidden rounded-full bg-line">
                    <motion.div
                      className="h-full rounded-full"
                      style={{ background: "#B9975B" }}
                      initial={{ width: "0%" }}
                      animate={{ width: `${Math.round(application?.progress ?? 0)}%` }}
                      transition={{ duration: 0.6, ease: "easeOut" }}
                    />
                  </div>

                  {/* step rail */}
                  <ol className="mt-5 space-y-3">
                    {STAGES.map((s, i) => {
                      const done = stageIndex > i;
                      const active = stageIndex === i;
                      return (
                        <li key={s.status} className="flex items-start gap-3">
                          <span
                            className={`mt-0.5 flex h-6 w-6 flex-none items-center justify-center rounded-full border text-[11px] font-semibold ${
                              done
                                ? "border-green/40 bg-green-wash text-green"
                                : active
                                  ? "border-blue/50 bg-blue-wash text-blue-deep"
                                  : "border-line-strong text-ink-faint"
                            }`}
                          >
                            {done ? (
                              <BadgeCheck className="h-4 w-4" aria-hidden />
                            ) : active ? (
                              <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                            ) : (
                              i + 1
                            )}
                          </span>
                          <div className="min-w-0">
                            <p
                              className={`text-sm font-semibold ${active ? "text-ink" : done ? "text-ink-soft" : "text-ink-faint"}`}
                            >
                              {s.label}
                            </p>
                            {active && (
                              <motion.p {...fade} className="text-xs text-ink-faint">
                                {s.hint}
                              </motion.p>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                </AnalysisCard>

                {error && <DangerAlert title="Something went wrong">{error}</DangerAlert>}

                {/* paused — prompt the student for exactly what's missing */}
                {paused && (
                  <PausePanel
                    key={`${pending}:${application?.pending_document ?? ""}:${(application?.missing_fields ?? []).join(",")}`}
                    portalUrl={
                      application?.next_action?.url ?? application?.application_url ?? null
                    }
                    action={pending}
                    missingFields={application?.missing_fields ?? []}
                    pendingDocument={application?.pending_document ?? null}
                    studentId={application?.student_id ?? ""}
                    universityId={application?.university_id ?? ""}
                    applicationId={application?.application_id ?? null}
                    answers={answers}
                    setAnswers={setAnswers}
                    busy={busy}
                    onSubmit={submitAction}
                  />
                )}

                {/* terminal success drives the success phase via effect below */}
              </motion.div>
            )}

            {phase === "success" && application && (
              <motion.div key="success" {...fade} className="space-y-5">
                <AnalysisCard
                  title={
                    application.simulated
                      ? "Preview only — nothing was submitted"
                      : "Marked as submitted"
                  }
                  foot={`${application.university_name} · ${program ?? ""}`}
                >
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="tag tag-green">
                      <BadgeCheck className="h-3.5 w-3.5" aria-hidden /> Submitted
                    </span>
                    {application.confirmation_id && (
                      <span className="tag tag-neutral">Ref {application.confirmation_id}</span>
                    )}
                    {application.simulated && (
                      <span className="tag tag-amber">Preview — nothing sent</span>
                    )}
                  </div>
                  <p className="mt-3 text-[15px] leading-relaxed text-ink-soft">
                    {application.simulated
                      ? `This was a preview run for ${application.university_name}. Nothing was sent to the university.`
                      : `This record is marked submitted for ${application.university_name} based on your confirmation. UniQ did not submit it and cannot confirm the university received it. Keep the university's own confirmation email or reference.`}
                  </p>
                </AnalysisCard>

                <div className="flex flex-wrap gap-3">
                  <Button variant="primary" onClick={() => setPhase("inbox")}>
                    <Globe className="h-4 w-4" /> View inbox
                  </Button>
                  <Button variant="outline" onClick={onClose}>
                    Done
                  </Button>
                </div>
              </motion.div>
            )}

            {phase === "inbox" && application && (
              <motion.div key="inbox" {...fade} className="space-y-5">
                <AnalysisCard
                  title="UniQ record notes"
                  foot="Notes stored in UniQ only. Universities do not message you through UniQ."
                >
                  <InboxList applicationId={application.application_id} />
                </AnalysisCard>
                <div className="flex gap-3">
                  <Button variant="outline" onClick={onClose}>
                    Done
                  </Button>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </motion.div>
    </div>,
    document.body
  );
}

// ── pause panel ───────────────────────────────────────────────────────────────

function PausePanel({
  portalUrl,
  action,
  missingFields,
  pendingDocument,
  studentId,
  universityId,
  applicationId,
  answers,
  setAnswers,
  busy,
  onSubmit,
}: {
  portalUrl?: string | null;
  action: ApplyPendingAction;
  missingFields: string[];
  pendingDocument: string | null;
  studentId: string;
  universityId: string;
  applicationId: string | null;
  answers: Record<string, string>;
  setAnswers: (fn: (p: Record<string, string>) => Record<string, string>) => void;
  busy: boolean;
  onSubmit: (action: ApplyPendingAction, payload?: Record<string, unknown>) => void;
}) {
  const isMissing =
    action === "missing_information" ||
    action === "provide_missing_information" ||
    action === "upload_failed";
  const isDocument = action === "document_required";
  // Just-in-time: ONE simple question at a time, never a wall of fields.
  // The agent fills everything it already knows from the profile; only the
  // missing piece is asked, answered in seconds, then applying continues.
  const [questionIndex, setQuestionIndex] = useState(0);
  const currentField =
    missingFields[Math.min(questionIndex, Math.max(missingFields.length - 1, 0))];
  const isLastQuestion = questionIndex >= missingFields.length - 1;

  // Document upload + verification state
  const [file, setFile] = useState<File | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [verifyState, setVerifyState] = useState<string | null>(null);
  const [verifyReasons, setVerifyReasons] = useState<string[]>([]);
  const [verifyError, setVerifyError] = useState("");
  const [manualReviewSent, setManualReviewSent] = useState(false);
  const [manualReviewMsg, setManualReviewMsg] = useState("");
  const fileRef = useRef<HTMLInputElement | null>(null);
  const docLabel = pendingDocument ? docLabelFor(pendingDocument) : "your document";

  async function handleUploadAndVerify() {
    if (!file || !pendingDocument) return;
    setVerifying(true);
    setVerifyError("");
    setVerifyState(null);
    setVerifyReasons([]);
    try {
      const result = await verifyDocumentV2(studentId, universityId, pendingDocument, file);
      const docs =
        (result.documents as Array<{
          doc_type: string;
          state?: string;
          decision?: { state?: string; reasons?: string[] };
          reasons?: string[];
        }>) ?? [];
      const doc = docs.find((d) => d.doc_type === pendingDocument) ?? docs[0];
      const state = doc?.state ?? doc?.decision?.state ?? result.application_state ?? "UNKNOWN";
      const reasons = doc?.reasons ?? doc?.decision?.reasons ?? [];
      setVerifyState(state);
      setVerifyReasons(reasons);
      if (state === "VERIFIED" || state === "ACCEPTABLE") {
        onSubmit("document_provided", { doc_type: pendingDocument, status: state });
      }
    } catch (e) {
      setVerifyError(messageOf(e));
    } finally {
      setVerifying(false);
    }
  }

  async function handleManualReview() {
    setManualReviewMsg("");
    try {
      const res = await createManualReview({
        student_id: studentId,
        university_id: universityId,
        application_id: applicationId ?? undefined,
        document_type: pendingDocument ?? undefined,
        filename: file?.name ?? undefined,
        ai_verification_result: verifyState ?? undefined,
        detected_issues: verifyReasons.length > 0 ? verifyReasons : undefined,
      });
      setManualReviewSent(true);
      setManualReviewMsg(res.message || "Manual review request created. Status: pending.");
    } catch {
      setManualReviewMsg("Could not create the manual review request. Please try again.");
    }
  }

  return (
    <motion.div {...fade} className="well border border-amber/25 p-5">
      <p className="flex items-center gap-2 font-serif text-base font-semibold text-amber">
        <PauseCircle className="h-5 w-5" aria-hidden />
        {action === "captcha_required" && "Complete the verification shown above"}
        {action === "payment_required" && "Payment is required to continue"}
        {(action === "submit_confirmation" || action === "review_and_submit") &&
          "Review and submit on the official portal"}
        {action === "otp_required" && "One-time code needed on the official portal"}
        {isMissing && "One quick question"}
        {isDocument && `Document required: ${docLabel}`}
      </p>

      {isDocument && (
        <div className="mt-3 space-y-3">
          <p className="text-sm leading-relaxed text-ink-soft">
            The university requires your <span className="font-semibold">{docLabel}</span> at this
            stage in this packet flow. A file check here cannot prove the document is genuine.
            Upload the real document yourself on the official portal.
          </p>
          <BetaNote />
          <div
            className="flex cursor-pointer items-center gap-3 rounded-md border border-dashed border-line-strong px-4 py-3 transition-colors hover:border-blue/50"
            onClick={() => fileRef.current?.click()}
          >
            <Upload className="h-5 w-5 flex-none text-ink-faint" />
            <span className="min-w-0 flex-1 truncate text-sm text-ink-soft">
              {file ? file.name : `Upload ${docLabel} (PDF, JPG, PNG…)`}
            </span>
            <input
              ref={fileRef}
              type="file"
              accept=".png,.jpg,.jpeg,.pdf,.webp,.bmp,.tiff"
              className="hidden"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setVerifyState(null);
                setVerifyReasons([]);
                setVerifyError("");
              }}
            />
          </div>
          {verifyError && <DangerAlert title="Verification error">{verifyError}</DangerAlert>}
          {verifyState && verifyState !== "VERIFIED" && verifyState !== "ACCEPTABLE" && (
            <div className="rounded-md border border-red/25 bg-red-wash px-4 py-3">
              <p className="text-sm font-semibold text-red">
                {verifyState === "SUSPICIOUS"
                  ? "Document could not be verified — potential issues detected"
                  : verifyState === "REVIEW_REQUIRED"
                    ? "Verification inconclusive — manual review recommended"
                    : verifyState === "UNSUPPORTED"
                      ? "This document format could not be fully processed"
                      : `Verification result: ${verifyState}`}
              </p>
              {verifyReasons.length > 0 && (
                <ul className="mt-2 space-y-1 text-xs text-ink-soft">
                  {verifyReasons.map((r, i) => (
                    <li key={i}>• {r}</li>
                  ))}
                </ul>
              )}
              <p className="mt-2 text-xs text-ink-faint">
                You can upload a different file or send this document for manual review.
              </p>
            </div>
          )}
          {verifying && (
            <p className="flex items-center gap-2 text-sm text-ink-soft">
              <Loader2 className="h-4 w-4 animate-spin" /> Verifying document…
            </p>
          )}
          {manualReviewSent && manualReviewMsg && (
            <Callout>
              <ShieldCheck className="h-4 w-4" />
              {manualReviewMsg}
            </Callout>
          )}
        </div>
      )}

      {action === "captcha_required" && (
        <p className="mt-2 text-sm leading-relaxed text-ink-soft">
          A verification challenge was reported. Complete it only on the official university portal.
          UniQ cannot solve it or continue a portal session for you.
        </p>
      )}
      {action === "payment_required" && (
        <p className="mt-2 flex items-start gap-2 text-sm leading-relaxed text-ink-soft">
          <CreditCard className="mt-0.5 h-4 w-4 flex-none" aria-hidden />
          An application fee may be due on the official portal. UniQ never takes or processes
          payment. Pay only on the official portal if you choose to apply.
        </p>
      )}
      {(action === "submit_confirmation" || action === "review_and_submit") && (
        <div className="mt-2 space-y-3">
          <p className="text-sm leading-relaxed text-ink-soft">
            Your packet is prepared. Open the official portal, review everything, submit yourself,
            then paste the confirmation/reference id here. UniQ never submits or pays for you.
          </p>
          {portalUrl && (
            <a
              className="inline-block text-sm font-semibold underline"
              href={portalUrl}
              target="_blank"
              rel="noreferrer"
            >
              Open official university portal
            </a>
          )}
          <Field label="Confirmation / reference id (optional)">
            <input
              className={inputClass}
              placeholder="e.g. APP-2027-12345"
              value={answers.confirmation_id ?? ""}
              onChange={(e) => setAnswers((p) => ({ ...p, confirmation_id: e.target.value }))}
            />
          </Field>
        </div>
      )}
      {isMissing && !currentField && (
        <div className="mt-3 space-y-3">
          <p className="text-sm leading-relaxed text-ink-soft">
            One eligibility item needs attention before this can continue. Check the readiness
            notes, then retry — or close and update your profile first.
          </p>
          <Button
            variant="primary"
            disabled={busy}
            loading={busy}
            onClick={() => onSubmit("retry")}
          >
            Retry check
          </Button>
        </div>
      )}
      {isMissing && currentField && (
        <div className="mt-3 space-y-3">
          <p className="text-sm leading-relaxed text-ink-soft">
            Other packet fields came from your entered profile. Just this one
            {missingFields.length > 1
              ? ` (question ${questionIndex + 1} of ${missingFields.length})`
              : ""}
            :
          </p>
          <Field
            key={currentField}
            label={simpleQuestionFor(currentField)}
            icon={<FileUp className="h-4 w-4" />}
          >
            <input
              className={inputClass}
              autoFocus
              placeholder={placeholderForField(currentField)}
              value={answers[currentField] ?? ""}
              onChange={(e) => setAnswers((p) => ({ ...p, [currentField]: e.target.value }))}
              onKeyDown={(e) => {
                if (e.key !== "Enter" || !(answers[currentField] ?? "").trim()) return;
                if (isLastQuestion) onSubmit("provide_missing_information", answers);
                else setQuestionIndex((i) => i + 1);
              }}
            />
          </Field>
        </div>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-3">
        {isDocument && (
          <Button
            variant="primary"
            disabled={!file || verifying}
            loading={verifying}
            onClick={() => void handleUploadAndVerify()}
          >
            <FileUp className="h-4 w-4" /> Verify &amp; continue
          </Button>
        )}
        {isDocument &&
          verifyState &&
          verifyState !== "VERIFIED" &&
          verifyState !== "ACCEPTABLE" &&
          !manualReviewSent && (
            <Button variant="outline" onClick={() => void handleManualReview()}>
              <ShieldCheck className="h-4 w-4" /> Send request to manual check
            </Button>
          )}
        {isMissing && currentField && (
          <Button
            variant="primary"
            disabled={!(answers[currentField] ?? "").trim() || busy}
            loading={busy}
            onClick={() =>
              isLastQuestion
                ? onSubmit("provide_missing_information", answers)
                : setQuestionIndex((i) => i + 1)
            }
          >
            <Send className="h-4 w-4" /> {isLastQuestion ? "Continue applying" : "Next"}
          </Button>
        )}
        {action === "captcha_required" && (
          <Button
            variant="primary"
            disabled={busy}
            loading={busy}
            onClick={() => onSubmit("captcha_solved")}
          >
            <BadgeCheck className="h-4 w-4" /> I&apos;ve completed it
          </Button>
        )}
        {action === "payment_required" && (
          <Button
            variant="primary"
            disabled={busy}
            loading={busy}
            onClick={() => onSubmit("human_gate_resolved")}
          >
            <CreditCard className="h-4 w-4" /> Payment completed
          </Button>
        )}
        {(action === "submit_confirmation" || action === "review_and_submit") && (
          <Button
            variant="primary"
            disabled={busy}
            loading={busy}
            onClick={() =>
              onSubmit("mark_submitted", { confirmation_id: answers.confirmation_id || undefined })
            }
          >
            <Send className="h-4 w-4" /> I submitted it
          </Button>
        )}
        {action === "otp_required" && (
          <Callout>
            Do not enter a one-time code, password, or payment detail in UniQ. Enter codes only on
            the official university portal that sent them.
          </Callout>
        )}
      </div>

      <p className="mt-3 flex items-center gap-2 text-xs text-ink-faint">
        <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
        Answers on this screen are kept only while this flow stays open. Do not enter portal
        passwords or one-time codes in UniQ.
      </p>
    </motion.div>
  );
}

// ── inbox list ────────────────────────────────────────────────────────────────

function InboxList({ applicationId }: { applicationId: string }) {
  const [items, setItems] = useState<ApplyInboxItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const app = await getApplyApplication(applicationId);
        if (cancelled) return;
        const inbox = await import("@/lib/apply").then((m) => m.listApplyInbox(app.student_id));
        if (!cancelled) setItems(inbox);
      } catch (e) {
        if (!cancelled) setErr(messageOf(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [applicationId]);

  if (loading) {
    return (
      <p className="flex items-center gap-2 text-sm text-ink-soft">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Loading your messages…
      </p>
    );
  }
  if (err) return <Callout>{err}</Callout>;
  if (!items.length) {
    return (
      <p className="text-sm leading-relaxed text-ink-soft">
        No UniQ record notes yet. Universities contact you directly, usually by email or their own
        portal. They do not send decisions through UniQ.
      </p>
    );
  }
  return (
    <ul className="space-y-2.5">
      {items.map((m) => (
        <li
          key={m.id}
          className={`well flex items-start gap-3 rounded-lg border p-4 ${
            m.category === "offer"
              ? "border-green/25"
              : m.category === "action_required"
                ? "border-amber/25"
                : "border-line"
          }`}
        >
          <span className="mt-0.5 flex h-9 w-9 flex-none items-center justify-center rounded-md bg-blue-wash text-blue-deep">
            {m.category === "offer" ? (
              <Sparkles className="h-5 w-5" aria-hidden />
            ) : (
              <Globe className="h-5 w-5" aria-hidden />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-ink">{m.title}</p>
            <p className="mt-0.5 text-xs text-ink-faint">
              {m.university_name} · {new Date(m.updated_at).toLocaleString()}
              {m.read ? "" : " · Unread"}
            </p>
            {m.detail && <p className="mt-1 text-sm leading-relaxed text-ink-soft">{m.detail}</p>}
          </div>
        </li>
      ))}
    </ul>
  );
}

// ── helpers ───────────────────────────────────────────────────────────────────

function Spinner({ label }: { label: string }) {
  return (
    <div className="flex flex-col items-center gap-3">
      <div className="h-10 w-10 animate-spin rounded-full border-2 border-blue/30 border-t-blue-deep" />
      <p className="text-sm font-medium text-ink-soft">{label}</p>
    </div>
  );
}

function isTerminal(status: string) {
  return (
    status === "Completed" ||
    status === "Failed" ||
    status === "Rejected" ||
    status === "Accepted" ||
    status === "Offer Letter" ||
    status === "Submitted" ||
    status === "Under Review" ||
    status === "Conditional Offer"
  );
}

/** Order index for the STAGES rail — Submitted/Under Review collapse into one rail position. */
function indexOfStatus(status: string): number {
  const direct = STAGES.findIndex((s) => s.status === status);
  if (direct >= 0) return direct;
  if (status === "Waiting for Student Action") return indexOfStatus("Filling Application");
  if (status === "Waiting for Document") return indexOfStatus("Filling Application");
  if (status === "Failed") return STAGES.length - 1;
  if (status === "Completed") return STAGES.length - 1;
  return 0;
}

function labelForField(field: string): string {
  return field
    .replace(/_+/g, " ")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/^\w|\s\w/g, (c) => c.toUpperCase());
}

/** One very simple summarized question per missing field. */
function simpleQuestionFor(field: string): string {
  const questions: Record<string, string> = {
    full_name: "What is your full name, exactly as on your passport?",
    email: "What email should the university write to?",
    phone: "What is your phone number, with country code?",
    date_of_birth: "What is your date of birth?",
    nationality: "What is your nationality?",
    address: "What is your home address, with PIN code?",
    highest_qualification: "What is your highest qualification?",
    gpa: "What is your overall GPA or percentage?",
    aps_certificate: "What is your APS certificate number?",
  };
  return questions[field] ?? `What is your ${labelForField(field).toLowerCase()}?`;
}

function placeholderForField(field: string): string {
  const lower = field.toLowerCase();
  if (lower.includes("phone") || lower.includes("mobile")) return "e.g. +91 98765 43210";
  if (lower.includes("email")) return "you@example.com";
  if (lower.includes("date")) return "YYYY-MM-DD";
  if (lower.includes("country") || lower.includes("nationality")) return "Country";
  return `Enter ${labelForField(field).toLowerCase()}`;
}

/** Human-readable label for a document type used in the just-in-time prompt. */
function docLabelFor(docType: string): string {
  const map: Record<string, string> = {
    tenth_marksheet: "Class 10 Marksheet",
    twelfth_marksheet: "Class 12 Marksheet",
    high_school_transcript: "High School Transcript",
    bachelor_transcript: "Bachelor's Transcript",
    passport: "Passport",
    english_proficiency: "English Proficiency Score (IELTS/TOEFL)",
    sop: "Statement of Purpose",
    recommendation_letter: "Recommendation Letter",
    transfer_certificate: "Transfer Certificate",
    id_proof: "ID Proof",
    test_ielts: "IELTS Score Report",
    test_toefl: "TOEFL Score Report",
  };
  return map[docType] ?? docType.replace(/_/g, " ");
}

function messageOf(_e: unknown): string {
  return FRIENDLY_ERROR;
}

const fade = {
  initial: { opacity: 0 },
  animate: { opacity: 1 },
  exit: { opacity: 0 },
  transition: { duration: 0.2, ease: "easeOut" as const },
};
