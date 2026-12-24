"use client";

import { FlaskConical, Lock, X } from "lucide-react";
import { useEffect } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/Button";

/**
 * Beta and data notice (Phase 0). UniQ public beta has no consent flow,
 * sign-in or private storage for documents yet, so the honest rule is
 * simple: fictional or anonymised details only, no real documents or
 * personal data, and under-18s use it only with a parent or guardian.
 */
export const BETA_DATA_NOTICE =
  "UniQ is in beta. Use fictional or anonymised details only. Do not enter real documents or personal data until consent, sign-in and private storage are live.";
export const UNDER_18_NOTICE =
  "Under 18? Use UniQ only with a parent or guardian, and do not enter personal data.";

export function BetaNote({
  variant = "upload",
}: {
  variant?: "upload" | "footer" | "banner";
}) {
  if (variant === "banner") {
    return (
      <div className="border-b border-line bg-blue-wash/60">
        <p className="mx-auto flex max-w-shell flex-wrap items-start gap-x-2 gap-y-1 px-4 py-2.5 text-xs leading-relaxed text-blue-deep sm:px-6">
          <FlaskConical className="mt-0.5 h-3.5 w-3.5 flex-none" aria-hidden />
          <span>
            <span className="font-semibold">Beta:</span> {BETA_DATA_NOTICE}{" "}
            {UNDER_18_NOTICE}
          </span>
        </p>
      </div>
    );
  }
  if (variant === "footer") {
    return (
      <p className="flex max-w-xl items-start gap-2 leading-relaxed">
        <FlaskConical className="mt-0.5 h-3.5 w-3.5 flex-none text-blue" aria-hidden />
        <span>
          <span className="font-semibold text-ink-soft">UniQ is in beta.</span>{" "}
          {BETA_DATA_NOTICE} {UNDER_18_NOTICE}
        </span>
      </p>
    );
  }
  return (
    <div
      role="note"
      className={cn(
        "flex items-start gap-2.5 rounded-md border border-blue/25 bg-blue-wash px-4 py-3",
        "text-sm leading-relaxed text-blue-deep"
      )}
    >
      <FlaskConical className="mt-0.5 h-4 w-4 flex-none" aria-hidden />
      <p>
        <span className="font-semibold">Beta gate:</span> {BETA_DATA_NOTICE}{" "}
        {UNDER_18_NOTICE}
      </p>
    </div>
  );
}

/** Clear beta-gate dialog for SOP generation / apply automation. */
export function BetaGateDialog({
  title,
  onClose,
}: {
  title: string;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  if (typeof document === "undefined") return null;
  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 px-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className="panel relative my-16 w-full max-w-lg overflow-hidden rounded-3xl p-6 sm:p-8"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          onClick={onClose}
          aria-label="Close"
          className="absolute right-4 top-4 rounded-full p-2 text-ink-faint transition-colors hover:bg-paper hover:text-ink"
        >
          <X className="h-5 w-5" />
        </button>
        <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-blue-deep">
          <Lock className="h-4 w-4" aria-hidden /> Beta gate
        </p>
        <h2 className="mt-2 pr-8 font-serif text-2xl font-semibold">{title}</h2>
        <p className="mt-3 text-sm leading-relaxed text-ink-soft">
          This stays closed in the public beta. It needs real documents or
          personal details, and UniQ does not yet have the consent flow,
          sign-in and private storage to hold them safely.
        </p>
        <p className="mt-3 text-sm leading-relaxed text-ink-soft">
          Eligibility search, budget checks and the country-pattern planning
          checklist still work with fictional or anonymised details.{" "}
          {UNDER_18_NOTICE}
        </p>
        <Button variant="primary" className="mt-6 w-full" onClick={onClose}>
          Back to my shortlist
        </Button>
      </div>
    </div>,
    document.body
  );
}
