import type {
  ChatCitation,
  ChatProfile,
  ChatResponse,
  CostBreakupRow,
  CostKind,
  EligibilityMatch,
  StudentPayload,
  UniversitySearchCatalogue,
  UniversitySearchResponse,
  UniversitySearchResult,
  UniversitySearchState,
} from "@/types/api";

/**
 * Phase 3 helpers: defensive normalising of backend payloads, global
 * money formatting (no currency is assumed), and the small anonymised
 * profile slice the chat pilot is allowed to see.
 *
 * The backend is built in parallel with the frontend, so nothing here
 * trusts the wire shape. Unknown or malformed fields become empty or
 * null, and the UI shows an honest "not published" state instead of
 * crashing or inventing a figure.
 */

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function asString(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => {
      if (typeof item === "string") return item.trim();
      const rec = asRecord(item);
      return rec ? asString(rec.label ?? rec.name ?? rec.text ?? rec.requirement) : "";
    })
    .filter(Boolean);
}

function asFiniteNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value.replace(/,/g, ""));
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/** Only http(s) links are ever rendered from backend payloads. */
export function safeHttpUrl(value: unknown): string | null {
  const raw = asString(value);
  if (!raw) return null;
  try {
    const url = new URL(raw);
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
  } catch {
    return null;
  }
}

/**
 * Format an amount in its own currency. The currency always comes
 * from the data or the student's own words, never from an assumption
 * about where the student lives.
 */
export function formatMoney(amount: number, currency?: string | null): string {
  const code = asString(currency).toUpperCase();
  if (/^[A-Z]{3}$/.test(code)) {
    try {
      return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency: code,
        maximumFractionDigits: Number.isInteger(amount) ? 0 : 2,
      }).format(amount);
    } catch {
      /* unknown code: fall through to the plain form */
    }
    return `${code} ${amount.toLocaleString()}`;
  }
  return amount.toLocaleString();
}

function normaliseKind(value: unknown, amount: number | null): CostKind {
  const kind = asString(value).toLowerCase();
  if (kind === "verified" || kind === "checked" || kind === "official") return "verified";
  if (kind === "estimate" || kind === "estimated" || kind === "modelled" || kind === "modeled")
    return "estimate";
  if (kind === "unknown" || kind === "not_published" || kind === "not published") return "unknown";
  // No kind stated: a figure with no provenance is an estimate at best,
  // and a missing figure is unknown. Never upgrade silently.
  return amount === null ? "unknown" : "estimate";
}

export function normaliseCostBreakup(value: unknown): CostBreakupRow[] {
  const rec = asRecord(value);
  const list = Array.isArray(value)
    ? value
    : Array.isArray(rec?.lines)
      ? (rec.lines as unknown[])
      : [];
  const rows: CostBreakupRow[] = [];
  for (const item of list) {
    const rec = asRecord(item);
    if (!rec) continue;
    const label = asString(rec.label ?? rec.name ?? rec.item);
    if (!label) continue;
    const amount = asFiniteNumber(rec.amount ?? rec.value ?? rec.cost);
    rows.push({
      label,
      amount: amount !== null && amount >= 0 ? amount : null,
      currency: asString(rec.currency) || null,
      kind: normaliseKind(rec.kind ?? rec.basis ?? rec.status ?? rec.source, amount),
      period: asString(rec.period ?? rec.basis ?? rec.frequency) || null,
      note: asString(rec.note) || null,
    });
  }
  return rows;
}

export function normaliseMatch(value: unknown): EligibilityMatch | null {
  const rec = asRecord(value);
  if (!rec) return null;
  const rawPercent = asFiniteNumber(rec.percent ?? rec.percentage ?? rec.score);
  const percent =
    rawPercent === null ? null : Math.min(100, Math.max(0, Math.round(rawPercent)));
  const match: EligibilityMatch = {
    percent,
    met: asStringList(rec.met),
    missing: asStringList(rec.missing),
    unknown: asStringList(rec.unknown),
    label: asString(rec.label) || null,
  };
  // A completely empty object carries no information. Treat it as
  // absent so older payloads render exactly as before.
  if (
    match.percent === null &&
    !match.label &&
    match.met.length === 0 &&
    match.missing.length === 0 &&
    match.unknown.length === 0
  ) {
    return null;
  }
  return match;
}

export function normaliseChatResponse(value: unknown): ChatResponse {
  const rec = asRecord(value) ?? {};
  const citations: ChatCitation[] = [];
  if (Array.isArray(rec.citations)) {
    for (const item of rec.citations) {
      const c = asRecord(item);
      const url = c ? safeHttpUrl(c.url ?? c.href ?? c.source_url) : safeHttpUrl(item);
      // Chat citations are official https sources only.
      if (!url || !url.startsWith("https://")) continue;
      citations.push({
        url,
        checked_date: c ? asString(c.checked_date ?? c.checkedDate ?? c.checked_on) || null : null,
        title: c ? asString(c.title ?? c.label) || null : null,
      });
    }
  }
  const confidenceRaw = rec.confidence;
  const confidence =
    typeof confidenceRaw === "string" && confidenceRaw.trim()
      ? confidenceRaw.trim()
      : asFiniteNumber(confidenceRaw);
  return {
    answer: asString(rec.answer ?? rec.reply ?? rec.message),
    citations,
    confidence,
    follow_ups: asStringList(rec.follow_ups ?? rec.followUps ?? rec.suggested_follow_ups).slice(0, 4),
    pilot: rec.pilot !== false,
    freshness: asString(rec.freshness) || null,
  };
}

function normaliseVerifiedProgrammes(value: unknown): number | string[] | null {
  const count = asFiniteNumber(value);
  if (count !== null) return Math.max(0, Math.round(count));
  if (Array.isArray(value)) {
    const names = asStringList(value);
    return names.length ? names : value.length;
  }
  if (value === true) return 1;
  return null;
}

const SEARCH_STATES: UniversitySearchState[] = [
  "verified-programme",
  "suspended",
  "identity-verified",
  "discovery-only",
];

/**
 * Normalise one backend search row. The backend names the institution
 * `institutionName` and carries its trust tier in `state`/`tierLabel`;
 * both must survive, or verified and identity rows render as nothing
 * or with the wrong label. Identity rows keep programme/fee facts as
 * the word "unknown" and never gain a cost breakup or match here.
 */
export function normaliseUniversitySearch(value: unknown): UniversitySearchResult[] {
  const rec = asRecord(value);
  const list = Array.isArray(value)
    ? value
    : Array.isArray(rec?.results)
      ? (rec.results as unknown[])
      : Array.isArray(rec?.universities)
        ? (rec.universities as unknown[])
        : [];
  const results: UniversitySearchResult[] = [];
  for (const item of list) {
    const r = asRecord(item);
    if (!r) continue;
    const name = asString(
      r.institutionName ?? r.name ?? r.university ?? r.university_name
    );
    if (!name) continue;
    const stateRaw = asString(r.state ?? r.status);
    const state = SEARCH_STATES.includes(stateRaw as UniversitySearchState)
      ? (stateRaw as UniversitySearchState)
      : null;
    const isVerified = state === "verified-programme";
    results.push({
      name,
      country: asString(r.country),
      city: asString(r.city),
      state,
      tierLabel: asString(r.tierLabel ?? r.tier_label) || null,
      programmeName: asString(r.programmeName ?? r.programme_name) || null,
      checkedOn: asString(r.checkedOn ?? r.checked_on) || null,
      note: asString(r.note) || null,
      programmeData: asString(r.programmeData) || null,
      feesEligibilityDeadlines: asString(r.feesEligibilityDeadlines) || null,
      // Only an explicit detail-page key links inside UniQ. A
      // programmeId/institutionId is not that key.
      key: asString(r.key ?? r.slug ?? r.university_key) || null,
      officialUrl: safeHttpUrl(r.officialUrl ?? r.official_url ?? r.url ?? r.website),
      verifiedProgrammes: isVerified
        ? (normaliseVerifiedProgrammes(
            r.verified_programmes ?? r.verifiedProgrammes ?? r.verified_count
          ) ?? 1)
        : null,
      match: isVerified ? normaliseMatch(r.match ?? r.matchScore) : null,
      cost_breakup: isVerified
        ? normaliseCostBreakup(r.cost_breakup ?? r.costBreakup)
        : [],
    });
  }
  return results;
}

function normaliseCatalogue(value: unknown): UniversitySearchCatalogue | null {
  const rec = asRecord(value);
  if (!rec) return null;
  const num = (v: unknown) => {
    const n = asFiniteNumber(v);
    return n === null ? 0 : Math.max(0, Math.round(n));
  };
  return {
    verifiedProgrammes: num(rec.verifiedProgrammes),
    verifiedProgrammeInstitutions: num(rec.verifiedProgrammeInstitutions),
    identityVerifiedInstitutions: num(rec.identityVerifiedInstitutions),
    identityVerifiedCountries: num(rec.identityVerifiedCountries),
    legacyDiscoveryInstitutions: num(rec.legacyDiscoveryInstitutions),
  };
}

export function normaliseUniversitySearchResponse(
  value: unknown
): UniversitySearchResponse {
  const rec = asRecord(value) ?? {};
  const counts = asRecord(rec.counts);
  const suggestions: UniversitySearchResponse["suggestions"] = [];
  if (Array.isArray(rec.suggestions)) {
    for (const item of rec.suggestions) {
      const s = asRecord(item);
      const name = s ? asString(s.institutionName ?? s.name) : "";
      if (s && name) {
        suggestions.push({
          name,
          country: asString(s.country),
          city: asString(s.city),
        });
      }
    }
  }
  const results = normaliseUniversitySearch(value);
  const totalMatched = asFiniteNumber(counts?.totalMatched);
  return {
    results,
    catalogue: normaliseCatalogue(rec.catalogue),
    totalMatched:
      totalMatched === null ? results.length : Math.max(0, Math.round(totalMatched)),
    note: asString(rec.note),
    suggestions,
  };
}

/* ------------------------------------------------------------------ */
/* Chat profile slice                                                  */
/* ------------------------------------------------------------------ */

// Currency words a student might type, longest first so "ca$" wins
// over "$". Only used to read the student's own budget words back.
const BUDGET_CURRENCY_TOKENS: [string, string][] = [
  ["usd", "USD"], ["us$", "USD"], ["inr", "INR"], ["rs.", "INR"], ["rs ", "INR"],
  ["₹", "INR"], ["gbp", "GBP"], ["£", "GBP"], ["eur", "EUR"], ["euro", "EUR"],
  ["€", "EUR"], ["cad", "CAD"], ["ca$", "CAD"], ["c$", "CAD"], ["aud", "AUD"],
  ["au$", "AUD"], ["a$", "AUD"], ["sgd", "SGD"], ["s$", "SGD"], ["nzd", "NZD"],
  ["nz$", "NZD"], ["aed", "AED"], ["dirham", "AED"], ["npr", "NPR"],
  ["pkr", "PKR"], ["bdt", "BDT"], ["lkr", "LKR"], ["zar", "ZAR"], ["ngn", "NGN"],
  ["kes", "KES"], ["dollar", "USD"], ["$", "USD"],
];

const HOME_CURRENCY: Record<string, string> = {
  India: "INR", "United Kingdom": "GBP", Germany: "EUR", France: "EUR",
  Italy: "EUR", Netherlands: "EUR", Ireland: "EUR", Spain: "EUR",
  Canada: "CAD", Australia: "AUD", USA: "USD", "United States": "USD",
  Singapore: "SGD", UAE: "AED", Nepal: "NPR", Pakistan: "PKR",
  Bangladesh: "BDT", "Sri Lanka": "LKR", "New Zealand": "NZD",
  "South Africa": "ZAR", Nigeria: "NGN", Kenya: "KES",
};

/**
 * Read the budget the student typed, in the currency they typed it
 * in. No conversion happens here: converting would quietly assume an
 * exchange rate and a home currency the student may not use.
 */
export function parseOwnBudget(
  text: string,
  homeCountry: string
): { amount: number; currency: string } | null {
  const raw = (text ?? "").trim();
  if (!raw || raw.startsWith("-")) return null;
  let s = raw
    .toLowerCase()
    .replace(/,/g, "")
    .replace(/per year|\/year|\/yr|total|for the whole course|whole course/g, " ")
    .trim();
  let currency: string | null = null;
  for (const [token, code] of BUDGET_CURRENCY_TOKENS) {
    if (s.includes(token)) {
      currency = code;
      s = s.replace(token, " ");
      break;
    }
  }
  let multiplier = 1;
  const multipliers: [RegExp, number][] = [
    [/crores?|cr\b/, 1e7],
    [/lakhs?|lacs?/, 1e5],
    [/millions?|mn\b/, 1e6],
    [/thousands?|k\b/, 1e3],
  ];
  for (const [pattern, mult] of multipliers) {
    if (pattern.test(s)) {
      multiplier = mult;
      s = s.replace(pattern, " ");
      break;
    }
  }
  const match = s.match(/(\d+(?:\.\d+)?)/);
  if (!match) return null;
  const amount = Number(match[1]) * multiplier;
  if (!Number.isFinite(amount) || amount <= 0) return null;
  if (!currency) currency = HOME_CURRENCY[homeCountry] ?? null;
  if (!currency) return null;
  return { amount: Math.round(amount), currency };
}

/**
 * The only profile fields the chat pilot receives: IELTS, budget with
 * its currency, and target course. No name, no documents, nothing
 * that identifies the student.
 */
export function chatProfileFromProfile(profile: StudentPayload): ChatProfile | undefined {
  const out: ChatProfile = {};
  const ieltsEntry = Object.entries(profile.englishTests ?? {}).find(
    ([name, score]) => name.toLowerCase().includes("ielts") && Number.isFinite(score) && score > 0
  );
  if (ieltsEntry) out.ielts = ieltsEntry[1];
  const budget = parseOwnBudget(profile.budgetText, profile.homeCountry);
  if (budget) {
    out.budget = budget.amount;
    out.currency = budget.currency;
  }
  const course = profile.targetCourse.trim();
  if (course) out.target_course = course;
  return Object.keys(out).length ? out : undefined;
}
