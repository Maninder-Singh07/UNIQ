"use client";

/**
 * Phase 0 read-only document readiness checklist.
 * Country-pattern planning list only: no name, no upload, no claim
 * that any document is genuine. Only real document upload stays locked until consent, sign-in and private storage exist.
 */
import { ShieldCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "@/lib/api";
import { DangerAlert, Hint } from "@/components/ui/Panels";
import { BetaNote } from "@/components/ui/BetaNote";
import { Button } from "@/components/ui/Button";
import { useDialogFocus } from "@/hooks/useDialogFocus";
import type { StudentPayload, University } from "@/types/api";
import type { VerifyRequirements } from "@/types/verify";

export function DocumentReadinessChecklist({
  university,
  profile,
  onClose,
}: {
  university: University;
  profile: StudentPayload;
  onClose: () => void;
}) {
  const [req, setReq] = useState<VerifyRequirements | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    api
      .verifyRequirements({
        key: university.key,
        country: university.country,
        degree_level: university.degreeLevel || profile.degreeLevel,
        course_category: university.courseCategory,
        course_name: university.courseName,
        home_country: profile.homeCountry,
      })
      .then((r) => {
        if (!cancelled) setReq(r);
      })
      .catch(() => {
        if (!cancelled) setError("The planning checklist could not load. Try again in a moment.");
      });
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      cancelled = true;
      window.removeEventListener("keydown", onKey);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const dialogRef = useDialogFocus<HTMLDivElement>();
  if (typeof document === "undefined") return null;
  return createPortal(
    <div
      ref={dialogRef}
      tabIndex={-1}
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 px-4 outline-none"
      role="dialog"
      aria-modal="true"
      aria-label="Document planning checklist"
      onClick={onClose}
    >
      <div
        className="panel relative my-8 w-full max-w-2xl overflow-hidden rounded-3xl p-6 sm:p-8"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          onClick={onClose}
          aria-label="Close"
          className="absolute right-4 top-4 flex min-h-[44px] min-w-[44px] items-center justify-center rounded-full p-2 text-ink-faint transition-colors hover:bg-paper hover:text-ink"
        >
          <X className="h-5 w-5" />
        </button>
        <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-blue-deep">
          <ShieldCheck className="h-4 w-4" aria-hidden /> Document planning checklist
        </p>
        <h2 className="mt-2 pr-8 font-serif text-2xl font-semibold">{university.name}</h2>
        <p className="mt-1 text-sm text-ink-faint">
          {university.city}, {university.country} · {university.degreeLevel} ·{" "}
          {university.courseName}
        </p>
        <div className="mt-5">
          <BetaNote />
        </div>
        <p className="mt-5 text-sm leading-relaxed text-ink-soft">
          This is a <b>country-pattern planning checklist</b>, not an exact list for this university
          and not a check that any document is genuine. Use it to prepare. The official course page
          is the final authority.
        </p>
        {error && (
          <div className="mt-4">
            <DangerAlert title="Checklist could not load">{error}</DangerAlert>
          </div>
        )}
        {!req && !error && (
          <p className="mt-6 text-sm text-ink-faint">Loading planning checklist…</p>
        )}
        {req && (
          <>
            <Hint>
              Pattern: {req.application_system} · {req.degree_level}. {req.system_note}
            </Hint>
            {req.documents.length === 0 && (
              <p className="mt-4 text-sm text-ink-soft">
                No checklist items were returned for this pattern. Use the official course page
                document list instead.
              </p>
            )}
            <ul className="mt-4 space-y-2.5">
              {req.documents.map((d) => (
                <li key={d.doc_type} className="well flex items-start gap-3 p-3.5">
                  <span
                    className={`tag flex-none ${d.required === false ? "tag-neutral" : "tag-blue"}`}
                  >
                    {d.required === false ? "Prepare" : "Usually required"}
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold">
                      {d.label}
                      {d.count && d.count > 1 ? ` × ${d.count}` : ""}
                    </span>
                    {(d.spec || d.why) && (
                      <span className="mt-0.5 block text-xs leading-relaxed text-ink-soft">
                        {[d.spec, d.why].filter(Boolean).join(" · ")}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            <p className="mt-4 text-xs leading-relaxed text-ink-faint">{req.disclaimer}</p>
          </>
        )}
        <Button variant="primary" className="mt-6 w-full" onClick={onClose}>
          Back to my shortlist
        </Button>
      </div>
    </div>,
    document.body
  );
}
