"""
Pluggable AI modules for the University Agent backend.

Each subpackage here is a self-contained module that ships its own routers,
schemas, domain layer, and services, and is mounted onto the host FastAPI
app in ``src/backend/api/routes.py``. This keeps the modules decoupled from
the University Agent core so future modules (LOR, Visa, Scholarship,
Interview Prep, Resume) can plug in the same way as the SOP module.

Modules MUST:
  * expose a router (an ``APIRouter``) under ``api/routers/``;
  * use only relative intra-package imports (so they import the same way
    regardless of where they are vendored);
  * avoid top-level imports of optional heavy deps (lazy-import them inside
    the functions that need them).
"""
