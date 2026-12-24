/**
 * Minimal PostHog analytics — env-gated, dependency-free, privacy-first.
 *
 * Set NEXT_PUBLIC_POSTHOG_KEY (and optionally NEXT_PUBLIC_POSTHOG_HOST,
 * default https://us.i.posthog.com; use https://eu.i.posthog.com for EU)
 * to enable. Unset = complete no-op: no network calls, no cookies.
 *
 * Deliberately NOT autocapture/session-replay: UniQ handles passports,
 * marksheets and SOPs, so only explicit, PII-free events are sent
 * (page path, funnel step names). Never pass names, emails, document
 * contents, scores or free text as properties. Respects Do Not Track.
 *
 * Free tier (Dec 2026): 1M analytics events/mo, then pay-as-you-go;
 * usage stops at the limit on the free plan (no surprise bill).
 */

const KEY = process.env.NEXT_PUBLIC_POSTHOG_KEY;
const HOST = process.env.NEXT_PUBLIC_POSTHOG_HOST || "https://us.i.posthog.com";

function distinctId(): string {
  // Anonymous, rotating-per-browser id. Not tied to identity; replaced by
  // the auth user id via identify() once Clerk/Supabase lands.
  try {
    const k = "uniq_anon_id";
    let id = window.localStorage.getItem(k);
    if (!id) {
      id = crypto.randomUUID();
      window.localStorage.setItem(k, id);
    }
    return id;
  } catch {
    return "anonymous";
  }
}

export function track(event: string, properties: Record<string, unknown> = {}): void {
  if (!KEY || typeof window === "undefined") return;
  if (navigator.doNotTrack === "1") return;
  const body = JSON.stringify({
    api_key: KEY,
    event,
    distinct_id: distinctId(),
    properties: { ...properties, $lib: "uniq-web", $process_person_profile: false, $geoip_disable: true },
  });
  try {
    // sendBeacon survives page navigation; fetch keepalive is the fallback.
    if (!navigator.sendBeacon?.(`${HOST}/capture/`, new Blob([body], { type: "application/json" }))) {
      void fetch(`${HOST}/capture/`, {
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
