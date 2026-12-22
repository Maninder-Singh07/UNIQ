"""
Document Verification module (embedded).

Vendored from the standalone ``admission-verifier`` app and mounted onto the
host FastAPI app as a single ``APIRouter`` under ``/api/v1/verify`` -- same
pattern as the SOP module (see ``src/backend/modules/__init__.py``). There is
no second FastAPI app, no static frontend mount, and no CORS middleware here;
the browser reaches these routes same-origin through the Next.js ``/api``
proxy, and the UI is rendered by extending the host frontend.

Only the verification logic was carried over. The original standalone
frontend was intentionally NOT vendored.

Layout:
  api/routers/verify.py   the APIRouter (health / universities / applications / verify)
  api/errors.py           VerifyError + handler (structured envelopes)
  api/schemas.py          Pydantic I/O models for the JSON endpoints
  config/env.py           repo-root .env loader + ANTHROPIC_API_KEY resolver
  config/settings.py      pydantic-settings for this module
  pipeline/               the 5-step verification pipeline (pure Python)
  mock_data/              universities, document types, demo applicants, registries
"""
