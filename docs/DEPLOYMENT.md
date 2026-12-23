# UniQ — Deployment, Auth, Analytics & Monetization

Researched 22 Dec 2026. Free tiers change often — re-check vendor pricing
pages before committing. Nothing here requires a signup or spend to read;
configs in the repo root + `frontend/` are ready to deploy as-is.

## TL;DR recommendation

| Layer | Pick | Why |
|---|---|---|
| Frontend | **Vercel Hobby** now; **Cloudflare Pages** the day money is charged | Best Next.js DX; but Hobby is contractually **non-commercial only**. Pages free tier allows commercial use, unmetered static bandwidth |
| Backend (FastAPI) | **Render free** (`render.yaml`) to start | Only true $0 long-running Python host, no card. Sleeps after 15 min, 512 MB RAM |
| Auth + DB + storage | **Supabase free** (GPT stack) *or* **Clerk + Neon + R2** (Gemini stack) — see comparison | Backend JWKS verifier already supports both |
| Analytics | **PostHog free** (wired, env-gated) | 1M events/mo free |
| Errors | **Sentry free** (env placeholder only) | 5k errors/mo, 1 user |
| Email | **Resend free** (env placeholder only) | 3,000/mo, 100/day cap, needs own domain |
| Payments (later) | **Razorpay** | 2% + 18% GST = 2.36% effective, UPI-native, no setup fee |

**Critical gap fixed in this pass:** production FastAPI requires
`X-API-Key` on verify/apply/SOP endpoints, but the browser never sent it —
a naive deploy would 401 those flows. `frontend/src/middleware.ts` now
injects it server-side from `UNIQ_API_KEY` (set on the frontend host,
server-only, never `NEXT_PUBLIC_`) and strips any client-supplied key.

**Second gap (not yet fixed, by design):** `current_user_id()` in
`src/backend/core/security.py` verifies JWKS tokens but **no endpoint
depends on it yet** — per-user ownership is not enforced. Sequence: ship
auth UI + token forwarding (done: `frontend/src/lib/auth.ts`, wired into
`api.ts`/`apply.ts`), then add `Depends(current_user_id)` per endpoint
and map `sub` → `student_id`, replacing the `X-Student-Id` honour system.

**RAM reality check:** the backend image carries opencv + PyMuPDF + numpy
+ Pillow + tesseract. Expect ~1.5–2.5 GB image and possible OOM on
verify/OCR uploads at 512 MB (Render/Railway free). Mitigations, in order:
test real uploads on Render free; split verify into its own service;
move to Fly 1 GB (~$5/mo allowance with card) or Render Starter $7/mo.
Also: free-tier disks are ephemeral — uploads/applications in
`storage/data` vanish on redeploy/spin-down. Move user files to Supabase
Storage (1 GB free) or Cloudflare R2 (10 GB free, zero egress) before
real users, and profiles/applications to Postgres.

## Free hosting comparison (Dec 2026)

| Host | Free offer | Catch that matters for UniQ |
|---|---|---|
| Vercel Hobby | 100 GB transfer, 1M fn invocations, 4 CPU-hrs/mo, 200 projects | **Personal/non-commercial only** (ToS §4); ads/payments/client work = Pro $20/seat/mo. Over limit = wait ~30 days |
| Cloudflare Pages | 500 builds/mo, unmetered static requests/bandwidth, 100 projects; Functions share Workers free 100k req/day, 10 ms CPU | Next.js SSR needs the Cloudflare adapter; middleware/rewrites behave differently — test before switching. Commercial use OK on free |
| Render | 750 instance-hrs/mo/workspace, 512 MB/0.1 CPU, Docker or Git, no card, Singapore region | Sleeps after 15 min idle (~1 min wake); 5 GB egress/mo; no persistent disk; free Postgres expires in 30 days |
| Railway | Trial $5/30 days no card; then Free plan (sources conflict: $1/mo vs $5/mo usage, 0.5 GB/service, sleeps) | Verify current allowance at signup; services stop when credit runs out. Hobby $5/mo |
| Fly.io | $1 credit/7 days no card; then ~$5/mo allowance **with card**, Mumbai (`bom`) region, 1 GB VM possible | No permanent free tier for new orgs; overage bills automatically |
| HF Spaces | Static Spaces free; CPU Basic 2 vCPU/16 GB hardware exists | Creating Docker/Gradio Spaces now needs PRO $9/mo — not a free backend route anymore |

Configs shipped: `Dockerfile` + `.dockerignore` (backend, non-root,
tesseract/poppler, `$PORT`, healthcheck), `render.yaml` (Blueprint),
`fly.toml` (Mumbai, 1 GB, auto-stop), `railway.json` (Dockerfile builder),
`frontend/vercel.json` (bom1 region). No HF config (paid to create).

### Deploy in ~15 minutes (all free, no card)
1. Push repo to GitHub (private is fine).
2. Render → New → Blueprint → repo. Set `UNIQ_API_KEY` and `SECRET_KEY`
   (generate each: `python -c "import secrets; print(secrets.token_urlsafe(48))"`),
   `CORS_ORIGINS=https://<your-vercel-domain>`. Note the service URL.
   Production refuses to boot without both keys, with `DEBUG=true`, or
   with rate limiting disabled (`settings.validate_production()`).
3. Vercel → import repo, **Root Directory = `frontend`**. Env:
   `API_ORIGIN=https://<render-url>`, `UNIQ_API_KEY=<same value>`.
   (Do not set `NEXT_PUBLIC_API_URL` — it is only read server-side by the
   rewrite and the name invites leaking it into the bundle.)
   **Set `API_ORIGIN` before the first build:** Next.js bakes rewrite
   destinations into the build output (verified locally 22 Dec 2026 —
   changing it at `next start` time has no effect). On Vercel, env vars
   are present at build; if you change `API_ORIGIN` later, redeploy.
4. Open the Vercel URL, run a search + a verify upload. First request
   after idle takes ~1 min (Render wake). UI timeouts are 90 s (JSON) /
   120 s (SOP, uploads) and the app pings `/api/health` on first load
   to start the wake-up while the student fills the profile, so a cold
   backend should normally be warm by search time. Optionally add a
   free uptime pinger on `/api/health` every 10 min during demo
   periods (burns the 750 hrs: 24×31 = 744, just fits one service).
5. Custom domain (optional, first real spend): `.in` renewal ₹749–899/yr,
   `.com` ₹1,479–1,699/yr at Indian registrars excl. 18% GST; Porkbun
   flat $7.83 `.in` / $11.81 `.com`; Cloudflare Registrar at-cost
   (~$11.17 `.com`, no `.in`). Ignore ₹1 first-year offers tied to 3-yr
   terms. A domain is also required for Resend email + Clerk production.

## Auth: Clerk vs Supabase vs Better Auth

Backend is provider-agnostic already: set `UNIQ_JWKS_URL` (+ optional
`UNIQ_JWT_AUDIENCE`) and `current_user_id()` verifies RS256/ES256 JWTs.
Frontend token forwarding is wired (`lib/auth.ts`); registering a getter
is one line per provider.

| | Clerk | Supabase Auth | Better Auth |
|---|---|---|---|
| Free | 50,000 monthly **retained** users/app, ≤3 social logins, 7-day fixed sessions, Clerk branding | 50,000 MAU, bundled Postgres 500 MB + Storage 1 GB + 5 GB egress, 2 projects | $0 forever (MIT library in your app/DB), no per-user bill at any scale |
| First paid | Pro $25/mo ($20 annual) — needed for MFA/passkeys/branding removal; then $0.02/retained user >50k (100k ≈ $1,025/mo) | Pro from $25/mo (100k MAU, then $0.00325/MAU), no pausing | Your DB/email costs only |
| Users live | Clerk's servers (export available; webhooks to sync) | `auth.users` in your Postgres; RLS `auth.uid()` | Your tables (user/session/account) |
| UI | Prebuilt SignIn/UserButton — fastest | Build your own (or Auth UI helpers) | Build your own |
| Catch | Lock-in + per-user cliff at scale; **v7 needs Next ≥15.2.3** — this repo is Next 14.2, so pin `@clerk/nextjs@^6` or upgrade Next first | Free project **pauses after ~1 week idle**; built-in auth email ~2/hr to team only — real signups need custom SMTP (Resend); legacy HS256 projects won't verify — enable asymmetric (ES256) signing keys so JWKS works | You own migrations, email delivery, `AUTH_SECRET`, abuse protection; needs a real DB (Neon/Supabase) first |
| B2B orgs | Built-in (100 orgs × 20 members free) — good for counselor/college accounts | Roll your own | Org plugin available |

**Verdict:** Supabase if you want one free vendor for auth+DB+storage now
(GPT stack); Clerk if sign-in polish/orgs matter most and you accept the
50k cliff; Better Auth + Neon if zero lock-in/no MAU tax is the priority
and you can spend 1–2 days on UI/email (Gemini stack). All three plug
into the existing JWKS verifier except Better Auth, whose sessions are
cookie/DB-based — it would need a JWT plugin or a backend session check
instead of `UNIQ_JWKS_URL`. That extra backend work is why it is not the
immediate pick despite the best long-term economics.

### Clerk exact steps (when keys exist; ~30 min)
1. clerk.com → create application (Google + email). Copy keys.
2. `cd frontend && npm i @clerk/nextjs@^6`  ← v6 because Next 14;
   upgrade Next to ≥15.2.3 first if you want Clerk v7 (`<Show>` replaces
   `<SignedIn>/<SignedOut>`, provider moves inside `<body>`).
3. Env on Vercel + `frontend/.env.local`:
   `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=pk_...`, `CLERK_SECRET_KEY=sk_...`
4. Merge into existing `frontend/src/middleware.ts` — do **not** replace
   the API-key injection:
   ```ts
   import { clerkMiddleware } from "@clerk/nextjs/server";
   export default clerkMiddleware(async (_auth, request) => {
     const headers = new Headers(request.headers);
     headers.delete("x-api-key");
     if (process.env.UNIQ_API_KEY) headers.set("x-api-key", process.env.UNIQ_API_KEY);
     return NextResponse.next({ request: { headers } });
   });
   export const config = { matcher: ["/((?!_next|.*\\..*).*)", "/api/:path*"] };
   ```
5. Wrap app in `<ClerkProvider>` in `src/app/layout.tsx`; add
   `<SignInButton/>`/`<UserButton/>` to `TopBar.tsx`.
6. Register the token getter (client component under the provider):
   ```tsx
   const { getToken } = useAuth();
   useEffect(() => { setAuthTokenGetter(() => getToken()); }, [getToken]);
   ```
   `api.ts`/`apply.ts` already attach `Authorization: Bearer …` per request.
7. Backend env: `UNIQ_JWKS_URL=https://<instance>.clerk.accounts.dev/.well-known/jwks.json`
   (production instance domain differs — copy from Clerk dashboard →
   API keys / JWKS URL). Then add `Depends(current_user_id)` to
   endpoints and enforce `sub == student_id` ownership.
8. Production instance needs a custom domain + DNS records in Clerk.

Why not pre-installed here: ClerkProvider without keys is not safe to
build/deploy, v6-on-Next-14 is a dead-end pin, and it adds a large dep +
lockfile churn for zero benefit until an account exists. The scaffold
above makes it a 30-minute job later.

### Supabase exact steps (alternative)
1. Create project (Mumbai `ap-south-1` if available). Enable asymmetric
   JWT signing keys (Auth settings) so tokens are ES256 + JWKS-verifiable.
2. `npm i @supabase/supabase-js @supabase/ssr`; env
   `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`.
3. Register getter: `setAuthTokenGetter(async () =>
   (await supabase.auth.getSession()).data.session?.access_token ?? null)`.
4. Backend: `UNIQ_JWKS_URL=https://<project>.supabase.co/auth/v1/.well-known/jwks.json`.
5. Custom SMTP via Resend before public signups (built-in mailer is
   team-only, ~2/hr). Keep the project awake (weekly ping) or accept
   pause/restore on free.

## Stack comparison: GPT vs Gemini

| Layer | GPT stack | Gemini stack |
|---|---|---|
| Frontend | Vercel Hobby (non-commercial!) | Cloudflare Pages (commercial OK, unmetered static) |
| Auth | Supabase Auth (50k MAU) | Better Auth (self-hosted, $0 at any MAU) or Supabase |
| DB | Supabase Postgres 500 MB, pauses idle | Neon Postgres 1 GB/project, 100 CU-hrs/mo, scale-to-zero after 5 min, branching |
| Files | Supabase Storage 1 GB, 50 MB/file | R2 10 GB, 1M writes/10M reads, **zero egress** |
| Analytics/errors/email | PostHog + Sentry + Resend (both stacks) | same |
| Vendors/logins | Fewer (Supabase = auth+DB+storage) | More, but each best-in-class free tier |
| Lock-in / cliff | Supabase pause + $25 Pro; Vercel commercial ban | Lowest; Pages Next.js adapter friction is the main cost |
| Effort to ship | **Lower** — start here | Higher — migrate frontend/storage when revenue or egress demands |

Pragmatic path: launch on GPT stack (Vercel+Render+Supabase+PostHog+
Sentry+Resend, all free), move frontend to Cloudflare Pages + files to
R2 when charging money (Vercel ToS) or when Supabase storage/egress bites.

## Analytics / errors / email (free)
- **PostHog** — wired in `lib/analytics.ts` + pageviews in
  `providers.tsx`. Set `NEXT_PUBLIC_POSTHOG_KEY` to enable; unset = no-op.
  Free: 1M events/mo, 5k session replays, 1M flag requests, 100k
  exceptions; usage stops at limits on free (no surprise bill).
  **Privacy:** no autocapture/replay by design — UniQ sees passports and
  marksheets. Only explicit PII-free events; never send names, scores,
  document text. Add funnel events (`search_completed`, `sop_generated`,
  `verify_completed`, `apply_started`) with counts/enums only.
- **Sentry** — env placeholders only (`NEXT_PUBLIC_SENTRY_DSN`,
  `SENTRY_DSN`). Free Developer: 1 user, 5k errors/mo, 50 replays,
  30-day lookback. Install `@sentry/nextjs` + `sentry-sdk` when DSNs
  exist; scrub PII (`sendDefaultPii: false`) — same document concern.
- **Resend** — env placeholder (`RESEND_API_KEY`). Free: 3,000/mo,
  **100/day cap**, 3 domains; real users need a verified custom domain.
  Use for Supabase custom SMTP, deadline reminders, receipts.

## Monetization (India edtech, ranked by effort/impact)

Context: incumbents (Leap, Leverage, IDP, Shiksha) mostly give counselling
free and monetize via university placement commissions (often 10–25% of
first-year tuition in agent models), education-loan distribution
(~1.5–2.5% of disbursement), forex/insurance/accommodation cross-sell,
and paid test-prep/premium counselling (Yocket Premium ₹59,999–1,34,999;
Leap paid tools ₹99–~₹1.2 lakh). UniQ cannot win that game head-on yet;
it can win on transparent, eligibility-first self-serve + trust.

**Trust rules (non-negotiable, Claude input):** every monetized pitch
(counselor, loan, forex, voucher) must be **sourced and checked** (named
partner, real terms, dated), clearly labelled as partner/affiliate, and
the **student approves** before any data is shared or any partner
contacts them — explicit opt-in per partner, never pre-ticked, never
sell leads silently like the Shiksha model. Rankings/matches must never
be pay-to-rank; disclose commissions. This is UniQ's differentiator
against commission-driven agents.

1. **Freemium self-serve (first revenue)** — tiers in
   `frontend/src/lib/plans.ts`: Free / **Plus ₹299–499** / **Pro
   ₹999–1,499**, one-time per application season (UPI one-time converts
   better than mandates for students). Gate SOP generations, verify
   count, tracker/reminders — not basic matches (keep funnel wide).
   Razorpay: 2% + GST = 2.36% (₹499 → ~₹487 net), no setup fee;
   Payment Links/Pages add 0.2% if you want zero-code first sales.
   Needs: auth + entitlement check on backend + GST/invoice basics.
2. **Affiliate cross-sell (Gemini input)** — education loans, forex/
   remittance, IELTS/PTE vouchers, insurance, SIM/accommodation via
   partner referral links with student-approved, labelled placement at
   the right journey step (post-shortlist: loan estimate; post-offer:
   forex/voucher). Zero inventory, commission per conversion; requires
   partner agreements + disclosure UI + click/conversion tracking in
   PostHog. Loan/forex advice is regulated-adjacent: referral only, no
   personalized financial advice, partner does KYC.
3. **Counselor marketplace** — vetted independent counselors, paid
   30–45 min sessions (e.g. ₹499–999, UniQ keeps 20–30% via Razorpay
   Route split +0.25%). High trust value, high ops: vetting, scheduling,
   no-show/refund policy, quality reviews, student approves sharing
   their profile with the chosen counselor only.
4. **B2B colleges/coaching institutes** — white-label eligibility checker
   / lead-qualification widget for study-abroad consultancies and
   colleges' international offices; per-seat or per-qualified-lead
   pricing. Longest sales cycle; needs multi-tenancy (Clerk orgs help),
   DPDP data-processing agreements, and proof of student volume first.
5. **University partnerships/commissions** — only after real enrolment
   volume; disclose always, never let it reorder matches.

## DPDP consent (India) — build before public launch
UniQ processes passports, marksheets, finances: high-sensitivity personal
data. Under the DPDP Act 2023 + Rules 2025 (main duties commence
13 May 2027; consent-manager rule already live Nov 2026), plan for:
- Clear notice + **free, specific, informed, unambiguous consent** per
  purpose (matching, SOP, verification, partner sharing are separate
  consents), in English + major Indian languages, withdrawable as easily
  as given; consent records with timestamp/version.
- **Under-18s are "children"**: verifiable parental/guardian consent
  before processing (Section 9), no tracking/behavioural monitoring or
  targeted ads to children. Many UG aspirants are 16–17 — age gate +
  parent-consent flow is a launch blocker, not a nice-to-have.
- Purpose limitation, data minimization, retention/deletion schedule
  (delete documents after verification by default), breach notification,
  grievance officer + contact, access/correction/erasure within timelines.
- Processor contracts with Supabase/Clerk/PostHog/Sentry/Resend/Razorpay;
  prefer India-region data residency where free tiers allow.
This is product guidance, not legal advice — get a DPDP review before
charging money or sharing data with partners.

## 30-day roadmap
- **Days 1–3:** Deploy Render + Vercel from shipped configs; smoke-test
  search/SOP/verify/apply on the public URL; fix cold-start UX (warming
  message / health pinger); buy `.in` domain (~₹899/yr) and attach.
- **Days 4–7:** Supabase project (auth + Postgres + storage) *or* Clerk;
  wire token getter; add `Depends(current_user_id)` + ownership checks;
  move uploads to object storage; PostHog + Sentry keys on.
- **Days 8–12:** DPDP pack: privacy notice, granular consent UI, age
  gate + parental consent, deletion flow, grievance contact. Resend
  domain + transactional emails (welcome, deadline reminders).
- **Days 13–18:** Freemium gating from `plans.ts` (usage counters per
  user), Razorpay test→live, Plus ₹399 / Pro ₹1,199 launch prices,
  invoice/receipt emails, refund policy page.
- **Days 19–24:** Affiliate placements (loans/forex/vouchers) with
  sourced/checked partner terms, labels, student-approval opt-ins,
  PostHog conversion events. Counselor waitlist + vetting rubric.
- **Days 25–30:** Beta with 20–50 real students (college societies,
  Reddit/Discord study-abroad groups); watch funnel + Sentry; fix top
  drop-off; decide Vercel→Cloudflare Pages move before first charge;
  B2B one-pager for 5 local consultancies.

## Rate limiting (fixed 23 Dec 2026)

`ENABLE_RATE_LIMITING` was previously a dead flag; it now wires a real
tiered sliding-window limiter (`src/backend/core/ratelimit.py`, stdlib
only, no new dependency), **on by default** — set it `false` only for
local debugging/load tests. Defaults per identity per 60s window:
AI/SOP generation 10, document verify/upload 20, apply/writes 30,
search/rank/compare 60, reads 300; health/docs exempt. Over-limit
returns `429` + `Retry-After` + `X-RateLimit-*` headers. Tune via
`RATE_LIMIT_{AI,UPLOAD,WRITE,SEARCH,READ}_PER_MINUTE` and
`RATE_LIMIT_WINDOW_SECONDS` (see `.env.example`).

Production guidance:
- Keep `RATE_LIMIT_TRUST_PROXY=false` on Render (set explicitly in
  `render.yaml`): the Render URL is directly reachable, so trusting
  `X-Forwarded-For` would let direct callers spoof a fresh IP per
  request. Per-user buckets still work via the proxy-shared-secret
  path (23 Dec 2026): the Next.js middleware strips any
  client-supplied `X-Uniq-Client-Ip`, sets it from the
  platform-observed client IP, and injects `X-API-Key`; the backend
  trusts the client-IP header only when the key matches
  `UNIQ_API_KEY`. Direct callers without the key share the socket-IP
  bucket and cannot spoof. Search/read endpoints do not require the
  key, but the middleware injects it on every `/api/*` request, so
  they get per-IP buckets too. Only set `RATE_LIMIT_TRUST_PROXY=true`
  if the backend becomes reachable solely through a trusted proxy.
- The limiter is in-memory per process: with N workers/instances the
  effective limit multiplies by N. Run one worker, or move to a shared
  store (Redis) when scaling out.
- Identity is verified user id when an auth layer provides one,
  otherwise client IP — never the shared `UNIQ_API_KEY`.

## Env vars (summary; full list in `.env.example`)
Backend: `ENVIRONMENT=production`, `UNIQ_API_KEY` + `SECRET_KEY` (both required), `DEBUG=false`, `ENABLE_RATE_LIMITING=true`, `RATE_LIMIT_TRUST_PROXY=false`,
`CORS_ORIGINS`, `UNIQ_JWKS_URL`, `UNIQ_JWT_AUDIENCE`, one SOP LLM key.
Frontend host: `API_ORIGIN`, `UNIQ_API_KEY` (same value, server-only),
`NEXT_PUBLIC_POSTHOG_KEY`, later Clerk/Supabase/Sentry public keys.
Never put secrets in `NEXT_PUBLIC_*`.

## Sources (checked 22 Dec 2026)
- Clerk pricing/limits & Next versioning: https://scratchdb.com/tools/clerk/ · https://shipkit.davrapps.dev/en/blog/clerk-to-better-auth-migration · https://Clerk.com/changelog/2024-10-22-clerk-nextjs-v6 · https://unstale.sh/npm/%40clerk/nextjs/
- Supabase free tier: https://wowsql.com/blog/supabase-free-tier-limits · https://www.indietoolkit.in/blog/supabase-review-india-2026
- Vercel Hobby: https://startupcredits.fyi/blog/is-vercel-free/ · https://oxypages.com/blog/vercel-hobby-plan
- Render/Railway/Fly/HF: https://gregale.dev/articles/free-docker-container-hosting · https://snapdeploy.dev/state-of-free-hosting · https://aifree.dev/learn/free-hosting-ai-apps
- PostHog: https://startupcredits.fyi/blog/posthog-pricing/ · https://maple.dev/guides/posthog-pricing/
- Sentry/Resend: https://stacksfree.com/blog/free-developer-stack-audit-tools-that-cost-nothing-in-2026/ · https://freetiertracker.com/stacks/saas-mvp/
- Better Auth vs Clerk/Supabase: https://shipyardmcp.com/blog/clerk-vs-supabase-auth-vs-authjs · https://www.turbostarter.dev/blog/better-auth-vs-clerk-vs-nextauth-vs-supabase-auth
- Cloudflare Pages/R2/Neon: https://tensorvale.dev/tools/best-free-tools-for-solo-builders · https://www.spacevibe.dev/en/free-tier
- Domains India: https://www.worklancio.in/blog/best-domain-registrars-renewal-prices · https://widox.in/guides/domain-name-price-india/
- Monetization models: https://skone.app/how-we-differ · https://akta.pro/company-profiles/0000cbi/leap · https://academyfind.com/blog/top-study-abroad-consultants-india-idp-leverage-leap
- Razorpay: https://listopedia.io/company/razorpay/ · https://scalesaathi.in/comparisons/cashfree-vs-razorpay/
- DPDP children/consent: https://dpdpfix.com/dpdp/childrens-data · https://secureroot.co/en/dpdp-act-childrens-data-and-parental-consent/
