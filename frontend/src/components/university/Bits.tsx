"use client";

import Image from "next/image";
import { useState } from "react";
import { cn } from "@/lib/utils";
import type { University } from "@/types/api";

/** Country flag emoji from country name. Covers the wizard
 * destinations plus every identity-verified search country (28). */
const FLAGS: Record<string, string> = {
  USA: "🇺🇸",
  Canada: "🇨🇦",
  "United Kingdom": "🇬🇧",
  Australia: "🇦🇺",
  Austria: "🇦🇹",
  Belgium: "🇧🇪",
  Czechia: "🇨🇿",
  Denmark: "🇩🇰",
  Finland: "🇫🇮",
  Germany: "🇩🇪",
  Greece: "🇬🇷",
  Hungary: "🇭🇺",
  Ireland: "🇮🇪",
  "New Zealand": "🇳🇿",
  France: "🇫🇷",
  Italy: "🇮🇹",
  Japan: "🇯🇵",
  Malaysia: "🇲🇾",
  Netherlands: "🇳🇱",
  Norway: "🇳🇴",
  Poland: "🇵🇱",
  Portugal: "🇵🇹",
  Singapore: "🇸🇬",
  "South Korea": "🇰🇷",
  Spain: "🇪🇸",
  Sweden: "🇸🇪",
  Switzerland: "🇨🇭",
  "United Arab Emirates": "🇦🇪",
};
export function flagOf(country: string): string {
  return FLAGS[country] ?? "🌍";
}

/** University logo on paper with monogram fallback. */
export function Logo({ university, size = 44 }: { university: University; size?: number }) {
  const [failed, setFailed] = useState(false);
  return (
    <span
      className="inline-flex flex-none items-center justify-center overflow-hidden rounded-md border border-line bg-white"
      style={{ width: size, height: size }}
    >
      {failed ? (
        <span className="flex h-full w-full items-center justify-center bg-blue-wash font-serif text-sm font-bold text-blue-deep">
          {university.monogram}
        </span>
      ) : (
        <Image
          src={university.logoUrl}
          alt=""
          width={Math.round(size * 0.62)}
          height={Math.round(size * 0.62)}
          className="object-contain"
          onError={() => setFailed(true)}
          unoptimized
        />
      )}
    </span>
  );
}

/**
 * Match label block (Phase 0): words, not a score. A percentage or
 * /100 grade claimed precision the data does not have, and a capped
 * result must never read as a strong match.
 */
export function FitBlock({ label }: { label: string }) {
  // Unknown states (a score not added yet) stay calm neutral. Amber
  // is kept for known problems: over budget and borderline.
  const tone =
    label === "Needs English score"
      ? "border-blue/30 bg-blue-wash text-blue-deep"
      : label === "Over budget" || label === "Borderline"
        ? "border-amber/40 bg-amber-wash text-amber"
        : "border-green/30 bg-green-wash text-green";
  return (
    <span
      className={cn(
        "inline-flex max-w-[150px] flex-none items-center rounded-full border px-3 py-1.5 text-right text-xs font-bold leading-tight",
        tone
      )}
    >
      {label}
    </span>
  );
}

/** Honest budget tag. The basis is named so a total budget is never
 * read as a yearly one, or the other way round. */
export function BudgetTag({
  status,
  note,
  basis = "yearly",
}: {
  status: string;
  note: string;
  basis?: "yearly" | "total";
}) {
  const basisWords = basis === "total" ? "total for the whole course" : "per year";
  if (status === "within")
    return (
      <span className="tag tag-green" title={note}>
        Within your budget ({basisWords})
      </span>
    );
  if (status === "unknown")
    return (
      <span className="tag tag-blue" title={note}>
        Cost not published yet, budget not checked
      </span>
    );
  if (status === "stretch")
    return (
      <span className="tag tag-amber" title={note}>
        Slightly over your budget ({basisWords})
      </span>
    );
  return (
    <span className="tag tag-red" title={note}>
      Over your budget ({basisWords})
    </span>
  );
}

/**
 * English requirement tag — the 4-state verdict, always visible:
 * ✅ met · ⚠️ No English score entered (none provided → eligibility cannot
 * be determined) · ❌ below requirement. `detail` carries the exact
 * "IELTS required 6.5 · Your IELTS 6.0 · Short by 0.5" breakdown.
 */
export function EnglishTag({ status, detail }: { status: string; detail: string }) {
  if (status === "met")
    return (
      <span className="tag tag-green" title={detail}>
        ✓ Entered score meets listed English requirement
      </span>
    );
  if (status === "missing")
    return (
      <span className="tag tag-blue" title={detail}>
        English score not added yet
      </span>
    );
  return (
    <span className="tag tag-red" title={detail}>
      ✗ Entered score below listed English requirement
    </span>
  );
}

/**
 * Tag for a programme with one eligibility check still open. Calm
 * neutral styling on purpose: unknown is not an error, and it is not
 * eligibility either. The note names the open check.
 */
export function UndeterminedTag({ note }: { note: string }) {
  return (
    <span className="tag tag-blue" title={note}>
      One check still open
    </span>
  );
}

export function Tag({
  className,
  children,
  title,
}: {
  className?: string;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <span className={cn("tag tag-neutral", className)} title={title}>
      {children}
    </span>
  );
}
