/**
 * Privacy-safe first-party analytics (27 Dec 2026).
 *
 * No third party, no cookie, no user/session/device id, no
 * localStorage id, and no profile data. Only seven allowlisted
 * aggregate funnel events are sent, same-origin, to
 * POST /api/analytics/events with two coarse enum dimensions
 * (surface, result bucket). Anything else is dropped here and
 * rejected again server-side. Respects Do Not Track.
 *
 * shortlist_completed, university_search and Ask UniQ
 * success/unknown are counted server-side where the outcome is
 * known; the browser only reports shortlist_started, sop_started
 * and sop_completed.
 */

export type AnalyticsEvent =
  | "shortlist_started"
  | "shortlist_completed"
  | "university_search"
  | "ask_uniq_success"
  | "ask_uniq_unknown"
  | "sop_started"
  | "sop_completed";

const ALLOWED = new Set<string>([
  "shortlist_started",
  "shortlist_completed",
  "university_search",
  "ask_uniq_success",
  "ask_uniq_unknown",
  "sop_started",
  "sop_completed",
]);

const SURFACES = new Set([
  "home", "wizard", "results", "universities", "ask", "chat_widget",
  "sop", "guide", "sample", "unknown",
]);

const BUCKETS = new Set(["none", "0", "1-5", "6-20", "21+", "unknown"]);

export function track(
  event: string,
  properties: { surface?: string; resultBucket?: string } = {}
): void {
  if (typeof window === "undefined" || !ALLOWED.has(event)) return;
  if (navigator.doNotTrack === "1") return;
  const surface =
    properties.surface && SURFACES.has(properties.surface)
      ? properties.surface
      : "unknown";
  const resultBucket =
    properties.resultBucket && BUCKETS.has(properties.resultBucket)
      ? properties.resultBucket
      : "none";
  const body = JSON.stringify({ event, surface, resultBucket });
  try {
    if (
      !navigator.sendBeacon?.(
        "/api/analytics/events",
        new Blob([body], { type: "application/json" })
      )
    ) {
      void fetch("/api/analytics/events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        keepalive: true,
      }).catch(() => {});
    }
  } catch {
    /* analytics must never break the product */
  }
}
