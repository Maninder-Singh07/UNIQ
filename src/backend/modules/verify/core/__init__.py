"""Core domain model for the rebuilt (v2) Document Verification pipeline.

Isolated package: nothing outside ``modules/verify`` may import from here.
Every pipeline stage emits structured evidence; risk is an explainable
factor sum; the final outcome is one of the five canonical verification
states (VERIFIED / ACCEPTABLE / REVIEW_REQUIRED / SUSPICIOUS / UNSUPPORTED).
"""

from .decision import (
    ApplicationDecision,
    DocumentDecision,
    decide_application,
    decide_document,
)
from .evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceSource,
    EvidenceStrength,
    StageResult,
)
from .name_match import is_name_like, match_name, names_match
from .risk import RiskAssessment, RiskFactor, assess_risk
from .states import VerificationState, worst_state

__all__ = [
    "ApplicationDecision",
    "DocumentDecision",
    "decide_application",
    "decide_document",
    "DocumentContext",
    "EvidenceItem",
    "EvidencePolarity",
    "EvidenceSource",
    "EvidenceStrength",
    "StageResult",
    "RiskAssessment",
    "RiskFactor",
    "assess_risk",
    "VerificationState",
    "worst_state",
]
