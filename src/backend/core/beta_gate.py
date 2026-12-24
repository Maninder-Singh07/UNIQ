"""Phase 0 beta gate for document upload and SOP generation.

Public beta has no consent flow, per-user auth or durable private
storage yet, so endpoints that accept real documents or personal
SOP/profile data are closed by default on the server (not just hidden
in the UI). Open them only by explicitly setting
UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP=true after consent, auth and storage
are in place. Eligibility/search/checklist reads stay open.
"""
from __future__ import annotations

import os

from fastapi import HTTPException

GATE_ENV = "UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP"
GATE_MESSAGE = (
    "Beta gate: document upload and SOP generation are closed in the "
    "public beta. Do not send real documents or personal data until "
    "consent, sign-in and private storage are live. Eligibility "
    "search and the country-pattern planning checklist still work."
)


def document_sop_gate_open() -> bool:
    return os.getenv(GATE_ENV, "false").strip().lower() in ("true", "1", "yes", "on")


def require_document_sop_gate() -> None:
    """FastAPI dependency: 403 while the Phase 0 beta gate is closed."""
    if not document_sop_gate_open():
        raise HTTPException(status_code=403, detail=GATE_MESSAGE)
