"use client";

import { FlaskConical } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Beta and data notice (Phase 0). UniQ public beta has no consent flow,
 * sign-in or private storage for documents yet, so the honest rule is
 * simple: fictional or anonymised details only, no real documents or
 * personal data, and under-18s use it only with a parent or guardian.
 */
export const BETA_DATA_NOTICE =
  "UniQ beta: test everything with fictional or anonymised details. Only real documents, personal data, and application submission stay locked until consent, sign-in and private storage are live.";
export const UNDER_18_NOTICE =
  "Under 18? Use UniQ only with a parent or guardian, and do not enter personal data.";

export function BetaNote({ variant = "upload" }: { variant?: "upload" | "footer" | "banner" }) {
  if (variant === "banner") {
    return (
      <div className="border-b border-line bg-blue-wash/60">
        <p className="mx-auto flex max-w-shell flex-wrap items-start gap-x-2 gap-y-1 px-4 py-2.5 text-xs leading-relaxed text-blue-deep sm:px-6">
          <FlaskConical className="mt-0.5 h-3.5 w-3.5 flex-none" aria-hidden />
          <span>
            <span className="font-semibold">Beta:</span> {BETA_DATA_NOTICE} {UNDER_18_NOTICE}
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
        <span className="font-semibold">Try demo now:</span> {BETA_DATA_NOTICE} {UNDER_18_NOTICE}
      </p>
    </div>
  );
}
