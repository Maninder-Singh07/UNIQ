"use client";

import { BadgeCheck, CircleHelp, Wallet } from "lucide-react";
import { formatMoney, normaliseCostBreakup } from "@/lib/phase3";
import { cn } from "@/lib/utils";
import type { CostBreakupRow, CostKind } from "@/types/api";

/**
 * Full cost breakup: tuition, living, insurance, visa, flight and
 * deposit, each labelled checked, estimate or not published.
 *
 * Honesty rules built in:
 * - A category the backend did not send is shown as not published,
 *   never filled with a guessed figure.
 * - A total appears only when every row has a figure, all rows share
 *   one currency, and no row is unknown. Mixed bases (per year next
 *   to one-off) also suppress the total.
 * - Amounts keep their own currency. Nothing is converted.
 */

const CANONICAL: { label: string; test: RegExp }[] = [
  { label: "Tuition", test: /tuition|course fee|programme fee|program fee/i },
  { label: "Living costs", test: /living|accommodation|rent|food|expenses/i },
  { label: "Health insurance", test: /insurance|health cover|oshc|ihs/i },
  { label: "Visa and application", test: /visa|application fee|immigration/i },
  { label: "Flight and travel", test: /flight|travel|airfare/i },
  { label: "Deposit", test: /deposit|enrolment fee|enrollment fee/i },
];

const KIND_BADGE: Record<CostKind, { text: string; className: string }> = {
  verified: { text: "Checked", className: "tag-green" },
  estimate: { text: "Estimate", className: "tag-amber" },
  unknown: { text: "Not published", className: "tag-neutral" },
};

function isTotalRow(row: CostBreakupRow): boolean {
  return /^\s*(total|all[- ]in|grand total)\b/i.test(row.label);
}

export function CostBreakup({
  rows,
  compact = false,
  className,
}: {
  rows?: CostBreakupRow[] | null;
  /** Compact form for result cards: rows behind a tap, total and
   * honesty note stay visible. */
  compact?: boolean;
  className?: string;
}) {
  const provided = normaliseCostBreakup(rows);
  if (provided.length === 0) return null;

  const statedTotal = provided.find(isTotalRow) ?? null;
  const lineRows = provided.filter((row) => !isTotalRow(row));

  // Canonical categories first, in a fixed reading order, then any
  // extra rows the backend sent. Missing categories stay visible as
  // not published so the picture is never quietly incomplete.
  const used = new Set<CostBreakupRow>();
  const display: CostBreakupRow[] = [];
  for (const category of CANONICAL) {
    const found = lineRows.find((row) => !used.has(row) && category.test.test(row.label));
    if (found) {
      used.add(found);
      display.push(found);
    } else {
      display.push({ label: category.label, amount: null, currency: null, kind: "unknown" });
    }
  }
  for (const row of lineRows) {
    if (!used.has(row)) display.push(row);
  }

  const currencies = new Set(
    display.filter((r) => r.amount !== null).map((r) => (r.currency ?? "").toUpperCase())
  );
  const periods = new Set(
    display.filter((r) => r.amount !== null && r.period).map((r) => (r.period ?? "").toLowerCase())
  );
  const everyRowKnown = display.every((r) => r.amount !== null && r.kind !== "unknown");
  const singleCurrency = currencies.size === 1 && !currencies.has("");
  const singleBasis = periods.size <= 1;
  const canTotal = everyRowKnown && singleCurrency && singleBasis;
  const total = canTotal
    ? display.reduce((sum, r) => sum + (r.amount ?? 0), 0)
    : null;
  const totalCurrency = canTotal ? [...currencies][0] : null;
  const hasEstimate = display.some((r) => r.kind === "estimate" && r.amount !== null);

  const table = (
    <ul className="divide-y divide-line">
      {display.map((row) => {
        const badge = KIND_BADGE[row.kind];
        return (
          <li
            key={row.label}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2.5"
          >
            <div className="min-w-0">
              <p className="text-sm font-semibold">{row.label}</p>
              {(row.period || row.note) && (
                <p className="text-xs leading-relaxed text-ink-faint">
                  {[row.period, row.note].filter(Boolean).join(" · ")}
                </p>
              )}
            </div>
            <div className="flex items-center gap-2">
              <span className={cn("tag", badge.className)}>
                {row.kind === "verified" ? (
                  <BadgeCheck className="h-3 w-3" aria-hidden />
                ) : row.kind === "unknown" ? (
                  <CircleHelp className="h-3 w-3" aria-hidden />
                ) : null}
                {badge.text}
              </span>
              <span
                className={cn(
                  "min-w-[96px] text-right text-sm font-bold tabular-nums",
                  row.amount === null && "font-medium text-ink-faint"
                )}
              >
                {row.amount === null ? "Not published" : formatMoney(row.amount, row.currency)}
              </span>
            </div>
          </li>
        );
      })}
    </ul>
  );

  const footer = (
    <div className="border-t border-line pt-3">
      {total !== null ? (
        <p className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="text-sm font-bold">
            Total of the rows above{hasEstimate ? " (includes estimates)" : ""}
          </span>
          <span className="font-serif text-xl font-semibold tabular-nums">
            {formatMoney(total, totalCurrency)}
          </span>
        </p>
      ) : statedTotal && statedTotal.amount !== null ? (
        <p className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="text-sm font-bold">{statedTotal.label} (as returned by UniQ)</span>
          <span className="font-serif text-xl font-semibold tabular-nums">
            {formatMoney(statedTotal.amount, statedTotal.currency)}
          </span>
        </p>
      ) : (
        <p className="text-sm font-medium leading-relaxed text-ink-soft">
          No total shown. Some costs above are not published yet
          {currencies.size > 1 ? ", and the rows use more than one currency" : ""}
          {!singleBasis ? ", and yearly and one-off costs sit side by side" : ""}, so a single
          total would look more certain than it is.
        </p>
      )}
      <p className="mt-2 text-xs leading-relaxed text-ink-faint">
        Checked means the figure was read on an official page. Estimate means UniQ modelled it.
        Not published means UniQ does not have the figure yet. Yearly and one-off costs are
        different things, so check the basis of each row on the official programme page before
        you plan around any figure here.
      </p>
    </div>
  );

  return (
    <section aria-label="Full cost breakup" className={cn("well p-4", className)}>
      <p className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-[0.14em] text-blue-deep">
        <Wallet className="h-3.5 w-3.5" aria-hidden /> Full cost breakup
      </p>
      {compact ? (
        <>
          <details className="mt-2">
            <summary className="flex min-h-[44px] cursor-pointer items-center text-sm font-semibold text-blue-deep">
              See every cost row
              <span className="ml-2 font-normal text-ink-faint">
                {display.filter((r) => r.kind === "verified").length} checked ·{" "}
                {display.filter((r) => r.kind === "estimate").length} estimates ·{" "}
                {display.filter((r) => r.kind === "unknown").length} not published
              </span>
            </summary>
            {table}
          </details>
          {footer}
        </>
      ) : (
        <>
          <div className="mt-1">{table}</div>
          {footer}
        </>
      )}
    </section>
  );
}
