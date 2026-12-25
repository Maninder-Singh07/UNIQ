"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { StudentPayload } from "@/types/api";

/**
 * Profile store — the single source of truth for the student's answers.
 * Persisted to localStorage so navigation and reloads never lose data
 * (the same guarantee the previous UI made with its keep-alive pattern).
 */

const STORAGE_KEY = "study-abroad-profile-v1";

export const emptyProfile: StudentPayload = {
  targetCourse: "",
  degreeLevel: "",
  preferredCountries: [],
  preferredCity: "",
  budgetText: "",
  budgetBasis: "yearly",
  totalBudgetInr: null,
  homeCountry: "",
  gradingSystem: "",
  gradingValue: "",
  intakeSession: "",
  wantsScholarship: false,
  workExperienceYears: "",
  backlogs: "0",
  priorityFocus: "No specific priority",
  priorityNote: "",
  englishTests: {},
  ieltsBandScores: {},
  subjectCredits: {},
  aptitudeTests: {},
  allowBroader: false,
};

/**
 * Single completeness gate shared by TopBar unlock and the results page.
 * Whitespace-only answers must NOT count (a tampered/blank-padded store
 * previously unlocked Matches and ran a search with empty fields).
 */
export function isProfileComplete(p: StudentPayload): boolean {
  return Boolean(
    p.targetCourse.trim() &&
    p.degreeLevel.trim() &&
    p.intakeSession.trim() &&
    p.homeCountry.trim() &&
    p.budgetText.trim() &&
    p.gradingSystem.trim() &&
    p.gradingValue.trim() &&
    // Empty backlogs means 0 (placeholder "0 if none"): a student with
    // no backlogs never touches the field, so blank must be complete.
    (p.backlogs.trim() === "" ||
      (/^\d+$/.test(p.backlogs.trim()) && Number(p.backlogs) <= 50))
  );
}


/**
 * Coerce any untrusted profile-shaped value (localStorage, a saved
 * profile slot) into a safe StudentPayload. Only known keys with the
 * right primitive shape survive; nested test/credit maps are deep
 * cleaned. A corrupted or hand-edited store must never crash rendering
 * downstream (an object-valued test score once did, on wizard step 4).
 */
export function sanitizeProfile(input: unknown): StudentPayload {
  const stored: Partial<StudentPayload> =
    input && typeof input === "object" && !Array.isArray(input)
      ? (input as Partial<StudentPayload>)
      : {};
  const clean: StudentPayload = { ...emptyProfile };
  (Object.keys(emptyProfile) as (keyof StudentPayload)[]).forEach((k) => {
    const v = stored[k];
    if (v !== undefined && typeof v === typeof emptyProfile[k] && v !== null) {
      (clean as unknown as Record<string, unknown>)[k] = v;
    }
  });
  clean.preferredCountries = Array.isArray(clean.preferredCountries)
    ? clean.preferredCountries.filter((c): c is string => typeof c === "string")
    : [];
  const cleanTests = (v: unknown): Record<string, number> =>
    v && typeof v === "object" && !Array.isArray(v)
      ? Object.fromEntries(
          Object.entries(v as Record<string, unknown>).filter(
            (e): e is [string, number] => typeof e[1] === "number" && Number.isFinite(e[1])
          )
        )
      : {};
  clean.englishTests = cleanTests(clean.englishTests);
  clean.aptitudeTests = cleanTests(clean.aptitudeTests);
  clean.ieltsBandScores = Object.fromEntries(
    Object.entries(cleanTests(clean.ieltsBandScores)).filter(
      ([k, v]) =>
        ["listening", "reading", "writing", "speaking"].includes(k) &&
        v > 0 && v <= 9 && Number.isInteger(v * 2)
    )
  );
  // Older stores may hold the score as a number; coerce, don't drop it.
  if (typeof stored.gradingValue === "number" && Number.isFinite(stored.gradingValue)) {
    clean.gradingValue = String(stored.gradingValue);
  }
  clean.subjectCredits = Object.fromEntries(
    Object.entries(cleanTests(clean.subjectCredits)).filter(
      ([k, v]) =>
        ["computer_science", "mathematics", "programming", "thesis_project"].includes(k) &&
        v > 0 && v <= 400
    )
  );
  // Empty/invalid backlogs means 0 ("0 if none" placeholder semantics).
  clean.backlogs =
    typeof stored.backlogs === "string" && /^\d+$/.test(stored.backlogs.trim()) &&
    Number(stored.backlogs) <= 50
      ? stored.backlogs.trim()
      : "0";
  // Old saved profiles have no basis field and stay yearly.
  clean.budgetBasis = stored.budgetBasis === "total" ? "total" : "yearly";
  clean.totalBudgetInr =
    typeof stored.totalBudgetInr === "number" &&
    Number.isFinite(stored.totalBudgetInr) &&
    stored.totalBudgetInr > 0
      ? stored.totalBudgetInr
      : null;
  return clean;
}

interface ProfileContextValue {
  profile: StudentPayload;
  setProfile: (p: StudentPayload) => void;
  update: (patch: Partial<StudentPayload>) => void;
  reset: () => void;
  compareKeys: string[];
  toggleCompare: (key: string) => void;
  clearCompare: () => void;
  hydrated: boolean;
}

const ProfileContext = createContext<ProfileContextValue | null>(null);

export function ProfileProvider({ children }: { children: React.ReactNode }) {
  const [profile, setProfileState] = useState<StudentPayload>(emptyProfile);
  const [compareKeys, setCompareKeys] = useState<string[]>([]);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as {
          profile?: Partial<StudentPayload>;
          compareKeys?: unknown;
        };
        setProfileState(sanitizeProfile(parsed.profile));
        const keys = Array.isArray(parsed.compareKeys)
          ? parsed.compareKeys.filter((k): k is string => typeof k === "string")
          : [];
        setCompareKeys(Array.from(new Set(keys)).slice(0, 4));
      }
    } catch {
      /* corrupted storage must never break the app */
    }
    setHydrated(true);
  }, []);

  // Single persistence path: always writes the latest committed state, so
  // rapid updates can never overwrite each other via stale closures.
  useEffect(() => {
    if (!hydrated) return;
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ profile, compareKeys }));
    } catch {
      /* storage full/blocked — in-memory state still works */
    }
  }, [profile, compareKeys, hydrated]);

  const setProfile = useCallback((p: StudentPayload) => {
    // Saved-profile slots come from localStorage: same trust level as
    // hydration, so they go through the same sanitizer.
    setProfileState(sanitizeProfile(p));
  }, []);

  const update = useCallback((patch: Partial<StudentPayload>) => {
    setProfileState((prev) => ({ ...prev, ...patch }));
  }, []);

  const reset = useCallback(() => {
    setProfileState(emptyProfile);
    setCompareKeys([]);
    try {
      window.localStorage.removeItem(STORAGE_KEY);
      window.localStorage.removeItem("study-abroad-student-name-v1");
      window.localStorage.removeItem("uniq-saved-profiles-v1");
      // SOP answers are stored per university under a shared prefix.
      Object.keys(window.localStorage)
        .filter((k) => k.startsWith("study-abroad-sop-answers-v1"))
        .forEach((k) => window.localStorage.removeItem(k));
    } catch {
      /* noop */
    }
  }, []);

  const toggleCompare = useCallback((key: string) => {
    setCompareKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : prev.length >= 4 ? prev : [...prev, key]
    );
  }, []);

  const clearCompare = useCallback(() => setCompareKeys([]), []);

  const value = useMemo(
    () => ({
      profile,
      setProfile,
      update,
      reset,
      compareKeys,
      toggleCompare,
      clearCompare,
      hydrated,
    }),
    [profile, setProfile, update, reset, compareKeys, toggleCompare, clearCompare, hydrated]
  );

  return <ProfileContext.Provider value={value}>{children}</ProfileContext.Provider>;
}

export function useProfile(): ProfileContextValue {
  const ctx = useContext(ProfileContext);
  if (!ctx) throw new Error("useProfile must be used inside <ProfileProvider>");
  return ctx;
}
