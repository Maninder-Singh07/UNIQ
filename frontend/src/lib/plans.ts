/**
 * Freemium plan definitions (single source of truth for pricing UI/gating).
 * Not yet wired to payments — see docs/DEPLOYMENT.md "Monetization".
 * Prices in INR, one-time per application season (not subscription):
 * Indian study-abroad spend is seasonal and UPI one-time converts far
 * better than recurring mandates for students.
 */
export interface Plan {
  id: "free" | "plus" | "pro";
  name: string;
  /** INR; range = launch-test band, pick one price before checkout. */
  priceInr: { min: number; max: number };
  features: string[];
  limits: {
    searchesPerMonth: number | null; // null = unlimited
    sopGenerations: number | null;
    documentVerifications: number | null;
    applicationsTracked: number | null;
  };
}

export const PLANS: Plan[] = [
  {
    id: "free",
    name: "Free",
    priceInr: { min: 0, max: 0 },
    features: [
      "Eligibility-first university matches",
      "1 SOP draft",
      "Planning checklist + 1 readiness check",
      "Roadmap for 1 university",
    ],
    limits: { searchesPerMonth: 20, sopGenerations: 1, documentVerifications: 1, applicationsTracked: 3 },
  },
  {
    id: "plus",
    name: "Plus",
    priceInr: { min: 299, max: 499 },
    features: [
      "Unlimited matches + compare",
      "5 SOP generations + revisions",
      "10 document readiness checks",
      "Application tracker + deadline reminders",
    ],
    limits: { searchesPerMonth: null, sopGenerations: 5, documentVerifications: 10, applicationsTracked: 15 },
  },
  {
    id: "pro",
    name: "Pro",
    priceInr: { min: 999, max: 1499 },
    features: [
      "Everything in Plus, unlimited",
      "Priority SOP review queue",
      "Counselor session credit (marketplace)",
      "Visa + scholarship checklists",
    ],
    limits: { searchesPerMonth: null, sopGenerations: null, documentVerifications: null, applicationsTracked: null },
  },
];
