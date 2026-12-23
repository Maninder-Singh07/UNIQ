import { NextResponse, type NextRequest } from "next/server";

/**
 * Server-side API-key injection for the /api/* proxy (next.config rewrites).
 *
 * Why this exists: in production the FastAPI backend requires header
 * X-API-Key on protected endpoints (verify/apply/SOP) and refuses to boot
 * without UNIQ_API_KEY. The browser must NEVER hold that shared secret, so
 * the Next.js server adds it here, after the request leaves the browser and
 * before the rewrite forwards it to FastAPI. Set the same UNIQ_API_KEY
 * value on the frontend host (Vercel) as a server-only env var — never
 * NEXT_PUBLIC_UNIQ_API_KEY.
 *
 * Any client-supplied X-API-Key is stripped first so a browser can neither
 * probe nor override the service credential.
 *
 * No-op when UNIQ_API_KEY is unset (local demo flow unchanged).
 *
 * Clerk note: when Clerk is added (docs/DEPLOYMENT.md), merge this logic
 * into clerkMiddleware's handler instead of replacing it — both must run.
 */
export function middleware(request: NextRequest) {
  const headers = new Headers(request.headers);
  headers.delete("x-api-key");
  // Rate-limit identity: the backend trusts X-Uniq-Client-Ip only when it
  // arrives with the valid X-API-Key injected below, so strip any
  // client-supplied value and set it from the platform-observed IP
  // (request.ip on Vercel; x-real-ip as set by the hosting platform).
  headers.delete("x-uniq-client-ip");
  const clientIp = request.ip ?? headers.get("x-real-ip");
  if (clientIp) headers.set("x-uniq-client-ip", clientIp);
  const apiKey = process.env.UNIQ_API_KEY;
  if (apiKey) headers.set("x-api-key", apiKey);
  return NextResponse.next({ request: { headers } });
}

export const config = {
  matcher: ["/api/:path*"],
};
