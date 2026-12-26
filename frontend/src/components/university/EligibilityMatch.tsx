"use client";

import { Check, CircleHelp, Scale, X } from "lucide-react";
import { normaliseMatch } from "@/lib/phase3";
import { cn } from "@/lib/utils";
import type { EligibilityMatch as EligibilityMatchData } from "@/types/api";

/**
 * Eligibility Match: a checklist score from published requirements.
 *
 * The percent is shown only when the backend sends one. When it is
 * null the score is suppressed on purpose: too much is unpublished or
 * unchecked, and a number would claim precision UniQ does not have.
 * Either way the met / missing / unknown lists are shown, and the
 * "not an admission chance" line is always visible, never a tooltip.
 */

const NOT_A_CHANCE =
  "This is a checklist score from published requirements. It is not your admission chance, and meeting every listed requirement does not guarantee an offer.";

function MatchList({
  title,
  items,
  tone,
}: {
  title: string;
  items: string[];
  tone: "met" | "missing" | "unknown";
}) {
  if (items.length === 0) return null;
  const Icon = tone === "met" ? Check : tone === "missing" ? X : CircleHelp;
  const iconClass =
    tone === "met" ? "text-green" : tone === "missing" ? "text-red" : "text-blue-deep";
  return (
    <div className="min-w-0">
      <p className="text-xs font-bold uppercase tracking-wide text-ink-faint">
        {title} · {items.length}
      </p>
      <ul className="mt-1.5 space-y-1.5">
        {items.map((item) => (
          <li key={item} className="flex gap-2 text-sm leading-relaxed text-ink-soft">
            <Icon className={cn("mt-0.5 h-4 w-4 flex-none", iconClass)} aria-hidden />
            <span className="min-w-0">{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function EligibilityMatch({
  match,
  compact = false,
  className,
}: {
  match?: EligibilityMatchData | null;
  /** Compact form for result cards: score and counts up front, the
   * full lists behind a tap. The disclaimer stays visible. */
  compact?: boolean;
  className?: string;
}) {
  const data = normaliseMatch(match);
  if (!data) return null;

  const suppressed = data.percent === null;
  const lists = (
    <div className="grid gap-4 sm:grid-cols-3">
      <MatchList title="You meet" items={data.met} tone="met" />
      <MatchList title="Missing or not met" items={data.missing} tone="missing" />
      <MatchList title="Not published or not checked" items={data.unknown} tone="unknown" />
    </div>
  );
  const hasLists = data.met.length + data.missing.length + data.unknown.length > 0;

  return (
    <section
      aria-label="Eligibility match"
      className={cn("well p-4", className)}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-[0.14em] text-blue-deep">
            <Scale className="h-3.5 w-3.5" aria-hidden /> Eligibility match
          </p>
          {data.label && (
            <p className="mt-1 font-serif text-base font-semibold leading-snug">{data.label}</p>
          )}
        </div>
        {suppressed ? (
          <p className="max-w-[220px] text-right text-sm font-semibold leading-snug text-blue-deep">
            Not enough checked detail for a score yet
          </p>
        ) : (
          <p className="text-right">
            <span className="font-serif text-3xl font-semibold leading-none">{data.percent}%</span>
            <span className="mt-1 block text-[11px] font-semibold uppercase tracking-wide text-ink-faint">
              of checked requirements met
            </span>
          </p>
        )}
      </div>

      {!suppressed && (
        <div
          className="mt-3 h-2 overflow-hidden rounded-full bg-line"
          role="progressbar"
          aria-valuenow={data.percent ?? 0}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={`Eligibility match ${data.percent} percent of checked requirements met. Not an admission chance.`}
        >
          <div
            className={cn(
              "h-full rounded-full",
              (data.percent ?? 0) >= 80 ? "bg-green" : "bg-[#B9975B]"
            )}
            style={{ width: `${data.percent}%` }}
          />
        </div>
      )}

      {suppressed && (
        <p className="mt-2 text-sm leading-relaxed text-ink-soft">
          One or more requirements are not published or not checked yet, so UniQ leaves the score
          blank instead of guessing. This programme is not confirmed eligible. Check the official
          programme page for the open items below.
        </p>
      )}

      <p className="mt-2.5 text-xs font-medium leading-relaxed text-ink-faint">{NOT_A_CHANCE}</p>

      {hasLists &&
        (compact ? (
          <details className="mt-3 border-t border-line pt-3">
            <summary className="flex min-h-[44px] cursor-pointer items-center text-sm font-semibold text-blue-deep">
              See the checklist
              <span className="ml-2 font-normal text-ink-faint">
                {data.met.length} met · {data.missing.length} missing · {data.unknown.length}{" "}
                unknown
              </span>
            </summary>
            <div className="pt-2">{lists}</div>
          </details>
        ) : (
          <div className="mt-4 border-t border-line pt-4">{lists}</div>
        ))}
    </section>
  );
}
