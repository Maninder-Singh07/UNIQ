"use client";

import { ArrowRight, BadgeCheck, ExternalLink, Loader2, RotateCcw, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CostBreakup } from "@/components/university/CostBreakup";
import { EligibilityMatch } from "@/components/university/EligibilityMatch";
import { flagOf } from "@/components/university/Bits";
import { buttonClasses } from "@/components/ui/Button";
import { inputClass } from "@/components/ui/Field";
import { api } from "@/lib/api";
import type { UniversitySearchResult } from "@/types/api";

/**
 * Search your own university: the student names a university they
 * already have in mind and UniQ shows what it actually holds for it,
 * checked programmes first, with eligibility match and cost rows when
 * the backend returns them.
 *
 * Full mode searches as they type (debounced, stale requests aborted).
 * Compact mode is a doorway on the home page that carries the query
 * to /universities. Every failure lands in a plain retry panel here,
 * never on an error page.
 */

const FALLBACK_COUNTRIES = [
  "Australia",
  "Canada",
  "France",
  "Germany",
  "Ireland",
  "Italy",
  "Netherlands",
  "New Zealand",
  "Singapore",
  "United Kingdom",
  "USA",
];

type SearchState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error" }
  | { status: "done"; results: UniversitySearchResult[] };

function verifiedLabel(result: UniversitySearchResult): string | null {
  const value = result.verifiedProgrammes;
  if (value === null || value === 0) return null;
  if (Array.isArray(value)) {
    return `${value.length} checked programme${value.length === 1 ? "" : "s"} in UniQ`;
  }
  return `${value} checked programme${value === 1 ? "" : "s"} in UniQ`;
}

function ResultRow({ result }: { result: UniversitySearchResult }) {
  const verified = verifiedLabel(result);
  const programmes = Array.isArray(result.verifiedProgrammes)
    ? result.verifiedProgrammes.slice(0, 3)
    : [];
  const place = [result.city, result.country].filter(Boolean).join(", ");
  const detailHref = result.key ? `/university/${encodeURIComponent(result.key)}` : null;

  return (
    <article className="panel panel-hover min-w-0 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-serif text-xl font-semibold leading-snug">
            {detailHref ? (
              <Link
                href={detailHref}
                className="underline-offset-4 hover:text-blue-deep hover:underline"
              >
                {result.name}
              </Link>
            ) : (
              result.name
            )}
          </h3>
          {place && (
            <p className="mt-0.5 text-[13px] text-ink-faint">
              <span aria-hidden>{result.country ? flagOf(result.country) : ""}</span> {place}
            </p>
          )}
        </div>
        {verified ? (
          <span className="tag tag-green flex-none">
            <BadgeCheck className="h-3.5 w-3.5" aria-hidden /> {verified}
          </span>
        ) : (
          <span className="tag tag-neutral flex-none">No checked programme in UniQ yet</span>
        )}
      </div>

      {programmes.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm leading-relaxed text-ink-soft">
          {programmes.map((programme) => (
            <li key={programme} className="flex gap-2">
              <span className="mt-[9px] h-1.5 w-1.5 flex-none rounded-full bg-blue" aria-hidden />
              <span className="min-w-0">{programme}</span>
            </li>
          ))}
          {Array.isArray(result.verifiedProgrammes) &&
            result.verifiedProgrammes.length > programmes.length && (
              <li className="pl-3.5 text-ink-faint">
                and {result.verifiedProgrammes.length - programmes.length} more
              </li>
            )}
        </ul>
      )}

      <EligibilityMatch match={result.match} compact className="mt-4" />
      <CostBreakup rows={result.cost_breakup} compact className="mt-3" />

      <div className="mt-4 flex flex-wrap items-center gap-3">
        {detailHref ? (
          <Link href={detailHref} className={buttonClasses("soft")}>
            Open the UniQ page <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        ) : result.officialUrl ? (
          <a
            href={result.officialUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={buttonClasses("soft")}
          >
            Official university site <ExternalLink className="h-4 w-4" aria-hidden />
          </a>
        ) : (
          <p className="text-sm text-ink-faint">
            UniQ does not have a detail page for this record yet. Search the official university
            site for programme fees and requirements.
          </p>
        )}
        {detailHref && result.officialUrl && (
          <a
            href={result.officialUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex min-h-[44px] items-center gap-1 text-sm font-semibold text-blue-deep underline-offset-4 hover:underline"
          >
            Official site <ExternalLink className="h-3.5 w-3.5" aria-hidden />
          </a>
        )}
      </div>
    </article>
  );
}

export function UniversitySearch({
  mode = "full",
  initialQuery = "",
  initialCountry = "",
}: {
  mode?: "full" | "compact";
  initialQuery?: string;
  initialCountry?: string;
}) {
  const router = useRouter();
  const [query, setQuery] = useState(initialQuery);
  const [country, setCountry] = useState(initialCountry);
  const [countries, setCountries] = useState<string[]>(FALLBACK_COUNTRIES);
  const [state, setState] = useState<SearchState>({ status: "idle" });
  const [retryCount, setRetryCount] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  // Country options come from UniQ meta when it answers; the fallback
  // list keeps the filter usable if it does not.
  useEffect(() => {
    let cancelled = false;
    api
      .meta()
      .then((meta) => {
        if (!cancelled && Array.isArray(meta.countries) && meta.countries.length) {
          setCountries([...meta.countries].sort((a, b) => a.localeCompare(b)));
        }
      })
      .catch(() => {
        /* fallback list already in place */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (mode !== "full") return;
    const q = query.trim();
    if (q.length < 2 && !country) {
      abortRef.current?.abort();
      setState({ status: "idle" });
      return;
    }
    const timer = window.setTimeout(() => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setState({ status: "loading" });
      api
        .searchUniversities(q, country, controller.signal)
        .then((results) => {
          if (!controller.signal.aborted) setState({ status: "done", results });
        })
        .catch(() => {
          if (!controller.signal.aborted) setState({ status: "error" });
        });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [mode, query, country, retryCount]);

  const goToFullSearch = () => {
    const params = new URLSearchParams();
    if (query.trim()) params.set("q", query.trim());
    if (country) params.set("country", country);
    router.push(`/universities${params.toString() ? `?${params.toString()}` : ""}`);
  };

  const form = (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (mode === "compact") goToFullSearch();
        else setRetryCount((n) => n + 1);
      }}
      className="grid gap-3 sm:grid-cols-[1fr,220px,auto]"
    >
      <div className="min-w-0">
        <label htmlFor={mode === "compact" ? "uni-search-home" : "uni-search-page"} className="sr-only">
          University name
        </label>
        <div className="relative">
          <Search
            className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-faint"
            aria-hidden
          />
          <input
            id={mode === "compact" ? "uni-search-home" : "uni-search-page"}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value.slice(0, 120))}
            placeholder="University name, for example Waterloo or TU Munich"
            autoComplete="off"
            className={`${inputClass} pl-10`}
          />
        </div>
      </div>
      <div className="min-w-0">
        <label
          htmlFor={mode === "compact" ? "uni-country-home" : "uni-country-page"}
          className="sr-only"
        >
          Country
        </label>
        <select
          id={mode === "compact" ? "uni-country-home" : "uni-country-page"}
          value={country}
          onChange={(event) => setCountry(event.target.value)}
          className={inputClass}
        >
          <option value="">All countries</option>
          {(country && !countries.includes(country) ? [country, ...countries] : countries).map(
            (name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
      </div>
      <button type="submit" className={buttonClasses("primary", "w-full sm:w-auto")}>
        <Search className="h-4 w-4" aria-hidden /> Search
      </button>
    </form>
  );

  if (mode === "compact") return form;

  return (
    <div className="min-w-0">
      {form}
      <div className="mt-5" aria-live="polite">
        {state.status === "idle" && (
          <div className="well p-5 text-sm leading-relaxed text-ink-soft">
            Type at least two letters of a university name, or pick a country to browse what UniQ
            holds there. Checked programmes are labelled with the date UniQ read the official
            page. Anything else is an estimate to confirm.
          </div>
        )}
        {state.status === "loading" && (
          <div>
            <p className="flex items-center gap-2 text-sm font-medium text-ink-faint" role="status">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
              Searching UniQ records…
            </p>
            <div className="mt-3 space-y-3" aria-hidden>
              <div className="skeleton h-28" />
              <div className="skeleton h-28" />
            </div>
          </div>
        )}
        {state.status === "error" && (
          <div className="panel p-6 text-center">
            <p className="font-serif text-xl font-semibold">Search could not reach UniQ just now</p>
            <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-ink-soft">
              The service may have been waking up. Your profile is kept in this browser. Try the
              search again in a moment.
            </p>
            <button
              type="button"
              onClick={() => setRetryCount((n) => n + 1)}
              className={buttonClasses("primary", "mt-4")}
            >
              <RotateCcw className="h-4 w-4" aria-hidden /> Try the search again
            </button>
          </div>
        )}
        {state.status === "done" && state.results.length === 0 && (
          <div className="well p-5">
            <p className="font-serif text-lg font-semibold">
              No university found in UniQ data{query.trim() ? ` for “${query.trim()}”` : ""}
              {country ? ` in ${country}` : ""}
            </p>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
              Try a shorter name, check the spelling, or clear the country filter. Not being in
              UniQ yet says nothing about the university itself. Its official site is still the
              place to confirm programmes, fees and deadlines.
            </p>
          </div>
        )}
        {state.status === "done" && state.results.length > 0 && (
          <>
            <p className="text-sm font-medium text-ink-faint">
              {state.results.length} universit{state.results.length === 1 ? "y" : "ies"} found in
              UniQ data
              {country ? ` in ${country}` : ""}.
            </p>
            <div className="mt-3 space-y-4">
              {state.results.map((result, index) => (
                <ResultRow key={result.key ?? `${result.name}-${index}`} result={result} />
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
