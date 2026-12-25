/**
 * Shared API types — mirrors backend/services.py serialization exactly.
 */

export interface University {
  key: string;
  name: string;
  officialUrl: string;
  country: string;
  city: string;
  institutionType: string;
  qsRank: number | null;
  theRank: number | null;
  nationalRank: number | null;
  subjectStrengths: string[];
  courseName: string;
  courseCategory: string;
  degreeLevel: string;
  durationYears: number;
  tuitionUsdPerYear: number;
  livingCostUsdPerYear: number;
  totalCostUsdPerYear: number;
  avgGradSalaryUsd: number;
  scholarships: string[];
  ieltsRequired: number;
  toeflRequired: number;
  pteRequired: number;
  duolingoRequired: number;
  gpaRequiredPercent: number;
  greGmatNote: string;
  acceptanceRatePercent: number;
  intakes: string[];
  deadlines: string;
  placementRatePercent: number;
  internshipSupport: boolean;
  studentPopulation: number;
  internationalStudentPercent: number;
  campusFacilities: string[];
  eligibilityCriteria: string;
  campusHighlight: string;
  facultyHighlight: string;
  curriculumHighlight: string;
  topRecruiters: string[];
  logoUrl: string;
  monogram: string;
}

/**
 * Verified-depth programme data, hand-checked against the official
 * programme page. Present only for programmes in the verified set;
 * fields the official page does not publish come back null/empty and
 * are listed in `unknowns` — the UI shows them as "Not published",
 * never as a synthesized estimate.
 */
export interface VerifiedInfo {
  programmeId: string;
  status: string;
  checkedOn: string;
  sourceUrl: string;
  confidence: string;
  confidenceReason: string | null;
  unknowns: string[];
  conditions: string[];
  tuitionDisplay: string | null;
  livingDisplay: string | null;
  totalProgrammeDisplay: string | null;
  totalProgrammeInr: number | null;
  perYearInr: number | null;
  rateNote: string | null;
  language: string | null;
  germanLevel: string | null;
  conversionCourse: boolean;
  gradeRule: string | null;
  ieltsOverall: number | null;
  otherTests: string[];
  intakes: string[];
  applicationRoute: string | null;
  apsRequired: boolean | string | null;
  durationLabel: string | null;
  applicationWindow?: string | null;
  nextRecheckDue?: string | null;
  /** True when the recheck date passed; card is downgraded server-side. */
  stale?: boolean;
  staleNote?: string | null;
  staleReason?: "overdue" | "missing_date" | "invalid_date" | null;
  courseMatch?: "exact" | "adjacent";
  courseMatchNote?: string;
  programmeField?: string;
  budgetBasis?: "yearly" | "total";
}

export interface RankedResult {
  university: University;
  /** Set when this programme was checked on its official page. */
  verified?: VerifiedInfo | null;
  fitLabel: string;
  headline: string;
  strengths: string[];
  reasons: string[];
  risks: string[];
  eligibilityStatus: "eligible" | "conditional" | "undetermined" | "ineligible";
  conditionalNote: string;
  englishStatus: "met" | "below" | "missing";
  englishDetail: string;
  budgetStatus: "within" | "stretch" | "over" | "unknown";
  budgetNote: string;
  tuitionDisplay: string;
  livingDisplay: string;
  totalDisplay: string;
  costEstimateNote: string;
}

export interface SearchResponse {
  ranked: RankedResult[];
  excluded: { university: University; failures: string[] }[];
  nEligible: number;
  nConditional: number;
  nUndetermined: number;
  nWithinBudget: number;
  budgetFloorUsd: number;
  budgetFloorDisplay: string;
  cheapestName: string;
  budgetCheck: { level: "ok" | "tight" | "unrealistic"; message: string };
  /** Basis the backend used for budget status, when it reports one. */
  budgetBasis?: "yearly" | "total";
  totalBudgetInr?: number | null;
  costEstimateNote?: string;
  fallbackAll: boolean;
  courseSupported?: boolean;
  courseNote?: string;
  allowBroader: boolean;
  /** Totals before any truncation of the ranked/excluded lists. */
  nRanked?: number;
  nExcluded?: number;
  truncated?: boolean;
  searchNote?: string;
  /** How many ranked programmes carry official-page verified data. */
  verifiedCount?: number;
  /** Divider copy explaining the verified programmes in the list. */
  verifiedNote?: string;
}

export interface Meta {
  dataVersion: string;
  dataRefreshed: string;
  courses: string[];
  degreeLevels: string[];
  countries: string[];
  citiesByCountry: Record<string, string[]>;
  homeCountries: string[];
  gradingSystems: string[];
  englishTests: string[];
  englishTestRanges: Record<string, { min: number; max: number; step: number; hint: string }>;
  aptitudeByDegree: Record<string, string[]>;
  aptitudeTests: Record<
    string,
    { min: number; max: number; step: number; hint: string; aliases: string[]; for: string }
  >;
  courseLibrary: { name: string; aliases: string[]; supported: boolean }[];
  priorities: string[];
  intakes: string[];
  pillars: Record<string, { label: string; icon: string }>;
}

export interface StudentPayload {
  targetCourse: string;
  degreeLevel: string;
  preferredCountries: string[];
  preferredCity: string;
  budgetText: string;
  /** How budgetText should be read. "yearly" is the default. */
  budgetBasis: "yearly" | "total";
  /** Rupee total for the whole course, set only when basis is "total". */
  totalBudgetInr?: number | null;
  homeCountry: string;
  gradingSystem: string;
  gradingValue: string;
  intakeSession: string;
  wantsScholarship: boolean;
  workExperienceYears: string;
  backlogs: string;
  priorityFocus: string;
  priorityNote: string;
  englishTests: Record<string, number>;
  /** Optional IELTS component bands, clears published subscore minima. */
  ieltsBandScores?: Record<string, number>;
  /** Optional self-reported transcript credits by broad area. */
  subjectCredits?: Record<string, number>;
  aptitudeTests?: Record<string, number>;
  allowBroader?: boolean;
}

export interface ValidationResponse {
  budget: { ok: boolean; note: string; error: string; amountUsd: number };
  academic: { ok: boolean; display: string; error: string; percent: number };
  city: {
    query: string;
    resolvedCity: string;
    method: string;
    note: string;
    hasUniversities: boolean;
  };
  course: {
    query: string;
    matched: string;
    supported: boolean;
    method: string;
    note: string;
  };
}

export interface Roadmap {
  summary: string;
  strengths: string[];
  gaps: string[];
  items: { priority: "High" | "Medium" | "Optional"; area: string; action: string; impact: string }[];
  disclaimer: string;
}

export interface UniversityDetail {
  result: RankedResult;
  verdict: {
    status: "eligible" | "conditional" | "undetermined" | "ineligible";
    failures: string[];
    conditions: string[];
    missing: string[];
    englishStatus: "met" | "below" | "missing";
    englishDetail: string;
    budgetStatus: string;
    budgetNote: string;
  };
  whyChoose: string;
  pros: string[];
  cons: string[];
  digest: {
    sentimentLabel: string;
    summary: string;
    praised: string[];
    concerns: string[];
    approxSignals: number;
    refreshed: string;
    basisNote: string;
  };
  siblingCourses: string[];
  ieltsEquivalent: number | null;
  budgetDisplay: string | null;
}

export interface RerankEntry {
  name: string;
  oldRank: number;
  newRank: number;
  movement: string;
  reason: string;
}
