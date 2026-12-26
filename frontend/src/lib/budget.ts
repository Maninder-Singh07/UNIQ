import type { StudentPayload } from "@/types/api";

/**
 * Budget basis helpers.
 *
 * The wizard lets the student state a budget two ways: per year (the
 * default, and what UniQ always assumed before) or total for the whole
 * course (how families usually state it, and how the sample report is
 * written). The search payload always carries both fields so the
 * backend can compare like with like:
 *
 *   budgetBasis: "yearly" | "total"
 *   totalBudgetInr: number | null   (rupees, only set for "total")
 *
 * budgetText keeps the words the student typed either way. If an older
 * backend ignores the two new fields it still reads budgetText, so
 * nothing breaks, it just falls back to the old yearly reading.
 */

export type BudgetBasis = "yearly" | "total";

export function budgetBasisOf(profile: Partial<StudentPayload>): BudgetBasis {
  return profile.budgetBasis === "total" ? "total" : "yearly";
}

/** Short label for the basis, for use next to any budget figure. */
export function budgetBasisLabel(basis: BudgetBasis): string {
  return basis === "total" ? "total for the whole course" : "per year";
}

/** "25 lakh (total for the whole course)" style fact for headers. */
export function budgetFact(profile: Partial<StudentPayload>): string {
  const text = (profile.budgetText ?? "").trim();
  if (!text) return "Not entered";
  return `${text} (${budgetBasisLabel(budgetBasisOf(profile))})`;
}

// Rough conversion rates, mirroring the backend budget parser so the
// rupee total sent to the API matches what the backend would read
// from the same words. These are planning approximations, not live FX.
const RATES_PER_USD: Record<string, number> = {
  USD: 1.0,
  INR: 86.0,
  GBP: 0.79,
  EUR: 0.92,
  CAD: 1.37,
  AUD: 1.52,
  SGD: 1.34,
  AED: 3.67,
  NPR: 137.0,
  NZD: 1.65,
};

const HOME_CURRENCY: Record<string, string> = {
  India: "INR",
  "United Kingdom": "GBP",
  Germany: "EUR",
  France: "EUR",
  Italy: "EUR",
  Canada: "CAD",
  Australia: "AUD",
  USA: "USD",
  Singapore: "SGD",
  UAE: "AED",
  Nepal: "NPR",
  Netherlands: "EUR",
  Ireland: "EUR",
  "New Zealand": "NZD",
  Other: "USD",
};

// Longer tokens first so "ca$" wins over "$", same order as backend.
const CURRENCY_TOKENS: [string, string][] = [
  ["usd", "USD"],
  ["us$", "USD"],
  ["inr", "INR"],
  ["rs.", "INR"],
  ["rs ", "INR"],
  ["₹", "INR"],
  ["gbp", "GBP"],
  ["£", "GBP"],
  ["eur", "EUR"],
  ["euro", "EUR"],
  ["€", "EUR"],
  ["cad", "CAD"],
  ["ca$", "CAD"],
  ["c$", "CAD"],
  ["aud", "AUD"],
  ["au$", "AUD"],
  ["a$", "AUD"],
  ["sgd", "SGD"],
  ["s$", "SGD"],
  ["nzd", "NZD"],
  ["nz$", "NZD"],
  ["aed", "AED"],
  ["dirham", "AED"],
  ["npr", "NPR"],
  ["dollar", "USD"],
  ["$", "USD"],
];

const MULTIPLIERS: [RegExp, number][] = [
  [/crores?|cr\b/, 1e7],
  [/lakhs?|lacs?/, 1e5],
  [/millions?|mn\b|m\b/, 1e6],
  [/thousands?|k\b/, 1e3],
];

/**
 * Read budget words ("25 lakh", "Rs 25,00,000", "USD 30,000 total")
 * as a rupee amount. Returns null when no positive number is present,
 * so callers can fall back to sending budgetText alone.
 */
export function parseBudgetToInr(text: string, homeCountry: string): number | null {
  const raw = (text ?? "").trim();
  if (!raw || raw.startsWith("-")) return null;
  let s = raw
    .toLowerCase()
    .replace(/,/g, "")
    .replace(/per year|\/year|\/yr|total|for the whole course|whole course/g, " ")
    .trim();

  let currency: string | null = null;
  for (const [token, code] of CURRENCY_TOKENS) {
    if (s.includes(token)) {
      currency = code;
      s = s.replace(token, " ");
      break;
    }
  }

  let multiplier = 1;
  let indianUnit = false;
  for (const [pattern, mult] of MULTIPLIERS) {
    if (pattern.test(s)) {
      multiplier = mult;
      indianUnit = mult === 1e5 || mult === 1e7;
      s = s.replace(pattern, " ");
      break;
    }
  }

  const match = s.match(/(\d+(?:\.\d+)?)/);
  if (!match) return null;
  const value = Number(match[1]) * multiplier;
  if (!Number.isFinite(value) || value <= 0) return null;

  if (!currency) {
    currency = indianUnit
      ? homeCountry === "Nepal"
        ? "NPR"
        : "INR"
      : (HOME_CURRENCY[homeCountry] ?? "USD");
  }
  const rate = RATES_PER_USD[currency] ?? 1;
  const inr = (value / rate) * RATES_PER_USD.INR;
  return Math.round(inr);
}

/** Indian-grouped rupee figure, e.g. Rs 25,00,000. */
export function formatInr(amount: number): string {
  return `Rs ${Math.round(amount).toLocaleString("en-IN")}`;
}

/**
 * The payload shape sent to search, compare, rerank and university
 * detail: the profile plus an explicit basis and, for a total budget,
 * the rupee total. Yearly stays the default for old saved profiles.
 */
export function withBudgetFields<T extends Partial<StudentPayload>>(profile: T): T {
  const basis = budgetBasisOf(profile);
  return {
    ...profile,
    budgetBasis: basis,
    totalBudgetInr:
      basis === "total"
        ? parseBudgetToInr(profile.budgetText ?? "", profile.homeCountry ?? "")
        : null,
  };
}
