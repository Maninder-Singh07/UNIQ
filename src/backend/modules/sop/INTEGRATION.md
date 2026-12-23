# SOP Module — Embedded Integration

This document describes how the SOP (Statement of Purpose) generator is
integrated into the University Agent so the two read as **one application**,
and how the next AI module (LOR, Visa, Scholarship, Interview Prep, Resume)
plugs in the same way.

The integration model is **embedded Python**: the SOP package is mounted into
the *existing* host FastAPI app as a single `APIRouter`. There is **no second
service, no second port, no network hop, no Rust client**. The SOP generation
logic is reused verbatim — nothing was rewritten.

---

## 1. Topology

```
Browser  ──same-origin──►  Next.js /api proxy  ──►  FastAPI host app
                                                          │
                                              include_router(sop_router,
                                              prefix="/api/v1/sop")
                                                          │
                                                          ▼
                                              src/backend/modules/sop/
                                              (the vendored SOP package)
```

* The host FastAPI app is defined once in `src/backend/api/routes.py`
  (`app = FastAPI(...)`). It is the **only** FastAPI instance.
* The SOP package exposes an `APIRouter` at
  `src/backend/modules/sop/api/routers/sop.py` and is mounted with
  `app.include_router(sop_router, prefix="/api/v1/sop")`.
* All SOP routes therefore resolve to
  `/api/v1/sop/{health,fields,requirements,generate,revise}`.
* `next.config.mjs` proxies `/api/:path*` → the backend, so the SOP routes are
  reachable from the browser with **zero frontend routing or proxy config
  changes**. The browser never learns that a second package is involved.
* CORS is handled once, by the host app's middleware. The SOP router owns no
  CORS middleware of its own and is reached same-origin via the proxy.

This satisfies the brief's hard constraints: no second application opened, no
redirect, no embedded app, no separate dashboard.

---

## 2. Package layout

The package is vendored at `src/backend/modules/sop/` and is self-contained.
It is pure Python (33 `.py` files); the original Streamlit `main.py` and the
Windows `venv/` it shipped with were **not** vendored.

```
src/backend/modules/sop/
├── api/
│   ├── routers/sop.py     # the APIRouter (5 sync endpoints)
│   ├── adapters.py
│   ├── dependencies.py    # verify_api_key (no-op in embedded mode)
│   ├── errors.py          # SOPError + handle_sop_error
│   ├── middleware.py      # RequestIDMiddleware (NOT registered in embedded mode)
│   └── schemas.py         # Pydantic v2 I/O models
├── config/settings.py     # pydantic-settings, SOP_ env prefix
├── domain/models.py       # stdlib dataclasses (framework-free)
├── prompts/
├── services/
│   ├── sop_service.py
│   ├── completeness.py
│   ├── quality.py
│   ├── research.py
│   ├── rules.py
│   ├── fallback/          # deterministic template draft (no LLM)
│   └── llm/               # lazy-imported OpenAI client
└── utils/
```

The **only** coupling points between the host app and this package are the two
imports in `src/backend/api/routes.py`:

```python
from ..modules.sop.api.errors import SOPError, handle_sop_error
from ..modules.sop.api.routers.sop import router as sop_router
```

---

## 3. Endpoints

All endpoints are synchronous and use relative route paths (normalized from
the package's original absolute paths so the router works under any prefix).

| Method | Path                        | Purpose                                           |
|--------|-----------------------------|---------------------------------------------------|
| GET    | `/api/v1/sop/health`        | Liveness + `ai_enabled` flag (no optional deps).  |
| GET    | `/api/v1/sop/fields`        | Catalogue of narrative fields the SOP can use.    |
| POST   | `/api/v1/sop/requirements`  | Detect which fields are still missing → `next_questions`. |
| POST   | `/api/v1/sop/generate`      | Produce the SOP (AI if key set, else template).   |
| POST   | `/api/v1/sop/revise`        | Revise a generated SOP given feedback.            |

Request/response bodies are defined in `api/schemas.py` with
`populate_by_name=True`, so **both** snake_case and camelCase are accepted on
input; output is snake_case. The frontend TypeScript mirror lives at
`frontend/src/types/sop.ts` and uses snake_case to match the wire output.

---

## 4. Lazy-import safety (the no-optional-deps guarantee)

The package never imports `openai`, `requests`, `bs4`, or `ddgs` at module
top level. They are imported lazily, inside the functions that need them.
This was verified by an AST audit: **0 top-level optional-dep imports** across
all 33 files.

Consequence:

* `/health`, `/fields`, and `/requirements` work with **no** optional deps
  installed.
* `/generate` degrades to the deterministic template draft
  (`services/fallback/`) when `OPENAI_API_KEY` is unset or the OpenAI library
  is unavailable — it returns `200` with `generated_with_ai: false`, **never
  a 500**.

This must be preserved: never re-introduce top-level imports of the optional
deps in this package.

---

## 5. Authentication (embedded mode)

`api/dependencies.py`'s `verify_api_key` is a **no-op when
`settings.api_key is None`**. In embedded mode `SOP_API_KEY` is unset, so the
router's `Depends(verify_api_key)` dependency passes through with no key
check.

**`SOP_API_KEY` must stay UNSET.** The host app has no auth boundary of its
own at `/api/v1/sop/*`; setting `SOP_API_KEY` would force the frontend to send
`X-API-Key`, shipping a secret to the browser. There is no benefit, because
the only path to the router is same-origin through the Next.js proxy.

---

## 6. Error handling precedence

The host app registers a global `@app.exception_handler(Exception)` catch-all
(via `setup_middleware`) that turns any uncaught exception into a `500`.

The SOP module registers a more specific handler:

```python
app.add_exception_handler(SOPError, handle_sop_error)
```

Starlette resolves exception handlers by walking the exception's MRO and
breaking on the first match, so `SOPError` (and its subclasses
`NotFoundError` → `404`, `RateLimitError` → `429`) are handled by the SOP
handler with a structured envelope, **without** disturbing the host's existing
`/api/*` `422`/`500` paths. Everything that is not an `SOPError` still falls
through to the host catch-all.

Two SOP-specific behaviours are intentionally **not** active in embedded mode:

* `RequestIDMiddleware` is not registered (the host owns request plumbing), so
  `get_request_id()` returns `None` and SOP error envelopes carry
  `request_id: null`.
* `configure_logging()` is not called (the host owns the root logger).

---

## 7. No second FastAPI app

A prior AST audit confirmed the vendored package defines **0** `create_app`
functions and **0** `FastAPI(...)` instantiations. The package only defines an
`APIRouter`; the host owns the single `FastAPI` instance. This guarantees
there is no shadow app, no duplicate middleware stack, and no port conflict.

---

## 8. Relative imports

The package uses only relative intra-package imports (verified by the AST
audit in `outputs/sop_audit.py`: 58 `ImportFrom` nodes across all 33 files, 0
unresolved). This is a hard requirement documented in
`src/backend/modules/__init__.py`: it lets the package import identically no
matter where it is vendored, and keeps it decoupled from the host's import
root.

---

## 9. Environment variables

The SOP `Settings` (`config/settings.py`) reads env vars with the `SOP_`
prefix, **except `OPENAI_API_KEY`**, which keeps its conventional unprefixed
name. `get_settings()` calls `config/env.py:load_env()` first, which loads the
**repo-root** `.env` into `os.environ` (located relative to the source file —
NOT the CWD, so it works regardless of how uvicorn was launched) and then reads
the key via `get_openai_key()`. Process-env values always win over the file.
This loader was added on 2026-07-28: previously nothing loaded `.env`, so a
configured key was silently ignored and the service ran permanently in template
mode.

See the **SOP MODULE** section of the repo-root `.env.example` for the full,
commented list. The non-negotiable rules for embedded mode:

* `SOP_API_KEY` — **must stay UNSET** (see §5).
* `SOP_CORS_ORIGINS` — **must stay EMPTY** (the router owns no CORS; the
  browser reaches it same-origin via the proxy).
* `OPENAI_API_KEY` — optional. Set it to enable AI-drafted SOPs; leave it
  unset for deterministic template drafts. It must never be exposed to the
  browser (no `NEXT_PUBLIC_` prefix; it is server-side only).
* Free-provider keys — `NVIDIA_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`,
  `OPENROUTER_API_KEY`, `SAMBANOVA_API_KEY`, `COHERE_API_KEY` (all
  optional, unprefixed). Set **several at once** for cross-provider
  failover: priority OpenAI > NVIDIA > Gemini > Groq > OpenRouter >
  SambaNova > Cohere > Ollama, each with its own default base URL/model;
  a failed call (401/404/429/timeout/5xx) moves to the next provider and
  template mode happens only after all fail. `SOP_MODEL` and
  `SOP_LLM_BASE_URL` overrides apply to the **primary provider only** —
  leave both unset for multi-key redundancy. Failover bounds (defaults
  fit the frontend 120s limit): `SOP_LLM_ATTEMPT_TIMEOUT_SECONDS=35`,
  `SOP_LLM_REQUEST_BUDGET_SECONDS=105`, `SOP_LLM_MAX_PROVIDER_ATTEMPTS=4`,
  `SOP_LLM_PROVIDER_COOLDOWN_SECONDS=90`. A single key keeps the original
  `SOP_LLM_TIMEOUT_SECONDS`/`SOP_LLM_MAX_RETRIES` behaviour unchanged.
* Never prefix any SOP value with `NEXT_PUBLIC_`.

The frontend needs **no** SOP-specific env vars — it calls the proxy paths
directly. See `frontend/.env.example` for the confirmation note.

---

## 10. Frontend topology

The frontend talks to the SOP module through the same Next.js `/api` proxy it
already uses for the ranking endpoints, so from the browser's perspective the
SOP routes are just more host routes.

* **API client** — `frontend/src/lib/api.ts` adds five methods
  (`sopHealth`, `sopFields`, `sopRequirements`, `sopGenerate`, `sopRevise`)
  that hit `/api/v1/sop/*`. No new transport, no new auth, no new base URL.
* **Types** — `frontend/src/types/sop.ts` is a faithful snake_case mirror of
  `api/schemas.py`.
* **Payload builders** — `frontend/src/lib/sop.ts` builds the SOP request from
  data the student already entered (`buildSopTarget` from the selected
  `University` + `buildSopAnswers` from the `StudentProfile`), so the student
  is **never re-asked** for information that already exists. The frontend
  calls the SOP router directly — there is no backend mapper.
* **Inline overlay** — `frontend/src/components/sop/SopFlow.tsx` renders the
  requirements interview and the generated SOP **inside** the University Agent
  as a modal overlay. It is not a route, not a redirect, not an embedded app.

### Why SopFlow portals to `document.body`

`SopFlow`'s root is `position: fixed; inset: 0` so it covers the viewport.
However, it is *mounted* inside a `.panel` card, and `.panel` uses
`backdrop-filter` (`backdrop-blur`). Per the CSS spec, an ancestor with
`backdrop-filter` (like `filter`, `transform`, or `perspective`) establishes a
**containing block** for `position: fixed` descendants — so a naive
`fixed inset-0` overlay would be clipped to the card's box instead of covering
the viewport (confirmed Chrome behaviour).

`SopFlow` therefore renders its whole tree via `createPortal(..., document.body)`
(with an `if (typeof document === "undefined") return null;` SSR guard). This
makes it a true fullscreen overlay regardless of where it is mounted, and
makes it safely reusable from the university-detail page later, with **no**
portal logic leaking into the host component (`ResultCard` only toggles a
boolean flag).

---

## 11. Adding the next AI module

The pluggable-module contract is documented in
`src/backend/modules/__init__.py`. A new module:

1. lives at `src/backend/modules/<module>/` and is self-contained;
2. exposes an `APIRouter` at `api/routers/<module>.py`;
3. uses only relative intra-package imports;
4. lazy-imports any optional heavy deps;
5. is mounted in `src/backend/api/routes.py` with
   `app.include_router(<module>_router, prefix="/api/v1/<module>")`;
6. (optionally) registers a structured error handler with
   `app.add_exception_handler(<ModuleError>, handle_<module>_error)` — the
   host's global catch-all stays in place for everything else.

On the frontend, add the proxy paths to `frontend/src/lib/api.ts`, mirror the
schemas in `frontend/src/types/<module>.ts`, and reuse `SopFlow`'s portal
pattern for any inline overlay. No routing, proxy, or auth changes are
required.

---

## 12. How to re-audit the integration (static)

These checks need no running services and no network:

* `routes.py` contains `include_router(sop_router, prefix="/api/v1/sop")` and
  `add_exception_handler(SOPError, handle_sop_error)`.
* The vendored package has **0** `create_app` defs and **0** `FastAPI(...)`
  instantiations (no second app).
* The vendored package has **0** top-level imports of `openai`/`requests`/`bs4`
  /`ddgs` (lazy-import guarantee).
* All 58 relative `ImportFrom` nodes across the package resolve (0
  unresolved).
* `frontend/src` contains no `API_KEY`/`SECRET`/`TOKEN` literals (no secrets
  shipped to the browser); `OPENAI_API_KEY` and `SOP_API_KEY` never appear
  client-side.
* `frontend/src/types/sop.ts` field names match `api/schemas.py` (snake_case).
* `SopFlow` uses `createPortal(..., document.body)` and has no stale
  references to a removed `revising` prop.

### Operational constraints (Dropbox-sync)

* **Never** run the backend with `--reload`. The repo is in a Dropbox-synced
  folder; `--reload` watches the whole tree and restarts on every Dropbox
  mtime touch (`.next/`, `node_modules/`, conflict copies), briefly closing
  port 8000 and surfacing as intermittent "Connection problem" outages.
  Restart the backend manually after editing `src\`.
* Run the frontend in production mode (`build` then `start`); after editing
  `frontend/src`, delete `.next` and relaunch — do not rely on hot reload.
* The package must never be re-vendored with the Windows `venv/`
  (`venv/Lib/site-packages/` + `Scripts/`) that the original `sop_agent/`
  source shipped with. The vendored package stays at 33 `.py` files.
