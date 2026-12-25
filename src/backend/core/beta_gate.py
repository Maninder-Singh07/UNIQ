"""Phase 0 beta gates: real personal data vs anonymised SOP demo.

Two separate gates, deliberately not interchangeable:

1. Real gate (``UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP``, default OFF).
   Public beta has no consent flow, per-user auth or durable private
   storage yet, so endpoints that accept real documents or personal
   SOP/profile data are closed by default on the server (not just hidden
   in the UI). Open them only by explicitly setting the env to true
   after consent, auth and storage are in place; production boot also
   refuses to open this gate without that config (config/settings.py).
   Document verify, apply, readiness and saved-version routes use
   this gate and only this gate.

2. Anonymised SOP demo (``UNIQ_SOP_ANONYMISED_DEMO``, default ON in
   code so no deploy-env change is needed; set it to ``false`` to
   disable). While the real gate is closed and the demo is on, the SOP
   interview / requirements / generate / revise routes are reachable
   ONLY in anonymised mode: the caller's name is stripped server-side,
   nothing is saved to disk (no version history), and responses carry
   no-store headers. It never opens document, verify, apply or
   readiness routes.

Eligibility/search/checklist reads stay open either way.
"""
from __future__ import annotations

import os

from fastapi import HTTPException

GATE_ENV = "UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP"
DEMO_ENV = "UNIQ_SOP_ANONYMISED_DEMO"
GATE_MESSAGE = (
    "Beta gate: document upload and SOP generation are closed in the "
    "public beta. Do not send real documents or personal data until "
    "consent, sign-in and private storage are live. Eligibility "
    "search and the country-pattern planning checklist still work."
)
DEMO_GATE_MESSAGE = (
    "Beta gate: SOP generation is closed. Do not send real documents "
    "or personal data until consent, sign-in and private storage are "
    "live. Eligibility search and the country-pattern planning "
    "checklist still work."
)

_TRUE = ("true", "1", "yes", "on")
_FALSE = ("false", "0", "no", "off")


def document_sop_gate_open() -> bool:
    """Real gate: personal/document routes. Default closed."""
    return os.getenv(GATE_ENV, "false").strip().lower() in _TRUE


def anonymised_demo_open() -> bool:
    """Anonymised SOP demo. Default ON; explicit false disables.

    An unrecognised non-empty value fails closed rather than guessing.
    """
    raw = os.getenv(DEMO_ENV)
    if raw is None or not raw.strip():
        return True
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    return False


def sop_demo_mode() -> bool:
    """True when SOP routes must run anonymised: demo on, real gate off."""
    return anonymised_demo_open() and not document_sop_gate_open()


def require_document_sop_gate() -> None:
    """FastAPI dependency: 403 while the real (personal data) gate is closed.

    Used by document verify, apply, readiness and saved-version routes.
    The anonymised demo never satisfies this dependency.
    """
    if not document_sop_gate_open():
        raise HTTPException(status_code=403, detail=GATE_MESSAGE)


def require_sop_demo_or_real_gate() -> None:
    """FastAPI dependency for SOP interview/requirements/generate/revise.

    Passes when the real gate is open (normal mode) or when the
    anonymised demo is on (the router then strips identity, disables
    saving and sets no-store headers). 403 only when both are closed.
    """
    if document_sop_gate_open() or anonymised_demo_open():
        return
    raise HTTPException(status_code=403, detail=DEMO_GATE_MESSAGE)
