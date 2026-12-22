"""Canonical verification states for the rebuilt Document Verification pipeline.

Five terminal states, exactly as specified:

    VERIFIED         Strong evidence of authenticity; no unresolved negatives.
    ACCEPTABLE       Genuine with minor, non-blocking observations.
    REVIEW_REQUIRED  Needs a human decision -- unresolved moderate signals.
    SUSPICIOUS       Strong evidence of tampering / fraud.
    UNSUPPORTED      The pipeline cannot process this document (format, doc
                     type, or tooling gap). UNSUPPORTED is NOT an allegation
                     of fraud -- it never contributes fraud risk on its own.
"""

from __future__ import annotations

from enum import Enum
from typing import Iterable, List, Optional


class VerificationState(str, Enum):
    VERIFIED = "VERIFIED"
    ACCEPTABLE = "ACCEPTABLE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    SUSPICIOUS = "SUSPICIOUS"
    UNSUPPORTED = "UNSUPPORTED"


# Best -> worst ordering used for weak-link merges. UNSUPPORTED sits last
# positionally ("most blocking for the application package") even though it
# carries no fraud connotation -- the Applying Agent gate blocks it either way.
_STATE_ORDER: List[VerificationState] = [
    VerificationState.VERIFIED,
    VerificationState.ACCEPTABLE,
    VerificationState.REVIEW_REQUIRED,
    VerificationState.SUSPICIOUS,
    VerificationState.UNSUPPORTED,
]


def state_rank(state: VerificationState) -> int:
    """Position in the best->worst order (0 = VERIFIED)."""
    return _STATE_ORDER.index(state)


def worst_state(states: Iterable[VerificationState]) -> Optional[VerificationState]:
    """The weakest-link state across an application's documents."""
    worst: Optional[VerificationState] = None
    for state in states:
        if worst is None or state_rank(state) > state_rank(worst):
            worst = state
    return worst


# ---------------------------------------------------------------------------
# Downstream contracts (frozen -- consumed by code this module must NOT edit)
# ---------------------------------------------------------------------------

# The Applying Agent's LiveDocVerificationService (modules/apply/integrations/
# live.py, untouched by this rebuild) maps the record it reads onto its own
# DocumentStatus vocabulary:
#     verdict/status "VERIFIED" -> verified, "REJECTED" -> rejected,
#     else uploaded -> pending, else missing.
# Only "verified" documents unblock the Apply-Now readiness gate. Because the
# apply reader honours ``verdict`` first and ``status`` second, the v2
# package writer stores the FIVE-state outcome under ``verification_state``
# (ignored by apply) and the value below under ``status``. The Applying Agent
# then blocks REVIEW_REQUIRED / SUSPICIOUS / UNSUPPORTED exactly as required,
# with zero changes to apply-side code.
APPLY_STATUS_MAP = {
    VerificationState.VERIFIED: "verified",
    VerificationState.ACCEPTABLE: "verified",
    VerificationState.REVIEW_REQUIRED: "pending",
    VerificationState.SUSPICIOUS: "rejected",
    VerificationState.UNSUPPORTED: "pending",
}

# Mapping onto the v1 wire vocabulary (frontend types/verify.ts) used until the
# VerifyFlow UI is migrated to the five-state contract. UNSUPPORTED maps to
# FLAGGED (manual review), never REJECTED -- it is not a fraud finding.
V1_VERDICT_MAP = {
    VerificationState.VERIFIED: "VERIFIED",
    VerificationState.ACCEPTABLE: "VERIFIED",
    VerificationState.REVIEW_REQUIRED: "FLAGGED",
    VerificationState.SUSPICIOUS: "REJECTED",
    VerificationState.UNSUPPORTED: "FLAGGED",
}
