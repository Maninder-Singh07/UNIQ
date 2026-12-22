"""Five-state decision with evidence-hierarchy overrides.

Decision order (each rule short-circuits and is recorded as a reason, so
every verdict is explainable after the fact):

1. Any STRONG refuting evidence         -> SUSPICIOUS (hard floor; nothing
                                          overrides demonstrated fraud).
2. Any stage hinting UNSUPPORTED        -> UNSUPPORTED (tooling/format gap,
                                          never a fraud finding).
3. Any stage failed to run (safe-fail)  -> REVIEW_REQUIRED (a human must look
                                          because the machine could not; we
                                          never guess SUSPICIOUS from a crash).
4. STRONG supporting evidence present   -> WEAK refuting evidence is
   (strong overrides weak):               disregarded (recorded as overridden)
                                          and the score is capped at 35.
5. Moderate/strong refutes remaining    -> at least REVIEW_REQUIRED; ANY
                                          remaining refute blocks VERIFIED.
6. Thresholds on the final score        -> <=20 VERIFIED, <=40 ACCEPTABLE,
                                          <=65 REVIEW_REQUIRED, else SUSPICIOUS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from .evidence import EvidenceItem, EvidencePolarity, EvidenceStrength
from .risk import RiskAssessment
from .states import (
    APPLY_STATUS_MAP,
    V1_VERDICT_MAP,
    VerificationState,
    worst_state,
)


@dataclass
class DocumentDecision:
    state: VerificationState
    reasons: List[str] = field(default_factory=list)
    overridden_evidence: List[str] = field(default_factory=list)
    risk_score: int = 0
    apply_status: str = ""       # value the Applying Agent's gate honours
    v1_verdict: str = ""         # legacy wire vocabulary (frontend compat)

    def to_dict(self) -> dict:
        return {
            "state": self.state.value,
            "reasons": list(self.reasons),
            "overridden_evidence": list(self.overridden_evidence),
            "risk_score": self.risk_score,
            "apply_status": self.apply_status,
            "v1_verdict": self.v1_verdict,
        }


@dataclass
class ApplicationDecision:
    state: VerificationState
    document_states: Dict[str, VerificationState] = field(default_factory=dict)
    missing_documents: List[str] = field(default_factory=list)
    complete: bool = True
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "state": self.state.value,
            "document_states": {k: v.value for k, v in self.document_states.items()},
            "missing_documents": list(self.missing_documents),
            "complete": self.complete,
            "reasons": list(self.reasons),
        }


def _finalize(
    state: VerificationState,
    reasons: List[str],
    overridden: List[str],
    assessment: RiskAssessment,
    score: Optional[float] = None,
) -> DocumentDecision:
    return DocumentDecision(
        state=state,
        reasons=reasons,
        overridden_evidence=overridden,
        risk_score=int(score) if score is not None else assessment.score,
        apply_status=APPLY_STATUS_MAP[state],
        v1_verdict=V1_VERDICT_MAP[state],
    )


def decide_document(
    evidence: List[EvidenceItem],
    assessment: RiskAssessment,
    state_hints: Iterable[VerificationState],
    failed_stages: Optional[List[str]] = None,
) -> DocumentDecision:
    """Apply the evidence hierarchy to produce one document's final state."""
    reasons: List[str] = []
    overridden: List[str] = []

    strong_refutes = [
        e for e in evidence
        if e.strength == EvidenceStrength.STRONG
        and e.polarity == EvidencePolarity.REFUTES
    ]
    strong_supports = [
        e for e in evidence
        if e.strength == EvidenceStrength.STRONG
        and e.polarity == EvidencePolarity.SUPPORTS
    ]
    hints = list(dict.fromkeys(state_hints))  # dedupe, preserve order

    # 1. Strong refuting evidence is a hard floor -- nothing overrides fraud.
    if strong_refutes:
        reasons.append(
            "Strong refuting evidence present: "
            + "; ".join(e.kind for e in strong_refutes)
        )
        return _finalize(VerificationState.SUSPICIOUS, reasons, overridden, assessment)

    # 2. UNSUPPORTED: the pipeline cannot process this document. A capability
    #    gap, NOT an allegation of fraud.
    if VerificationState.UNSUPPORTED in hints:
        reasons.append(
            "Pipeline cannot fully process this document "
            "(unsupported type/format or unavailable tooling)."
        )
        return _finalize(
            VerificationState.UNSUPPORTED, reasons, overridden, assessment
        )

    # 3. A stage crashed: fail safe to human review, never to a fraud verdict.
    if failed_stages:
        reasons.append(
            f"Stage(s) failed to run: {', '.join(sorted(failed_stages))}."
        )
        return _finalize(
            VerificationState.REVIEW_REQUIRED, reasons, overridden, assessment
        )

    score = float(assessment.score)

    # 4. Evidence hierarchy: strong support overrides weak negatives.
    if strong_supports:
        weak_refutes = [
            e for e in evidence
            if e.strength == EvidenceStrength.WEAK
            and e.polarity == EvidencePolarity.REFUTES
        ]
        if weak_refutes:
            overridden.extend(e.id for e in weak_refutes)
            reasons.append(
                "Strong supporting evidence overrides weak negative signals: "
                + "; ".join(e.kind for e in weak_refutes)
            )
        score = min(score, 35.0)
        evidence = [
            e for e in evidence
            if not (e.strength == EvidenceStrength.WEAK
                    and e.polarity == EvidencePolarity.REFUTES)
        ]

    remaining_refutes = [
        e for e in evidence if e.polarity == EvidencePolarity.REFUTES
    ]
    moderate_or_strong_refutes = [
        e for e in remaining_refutes if e.strength != EvidenceStrength.WEAK
    ]

    # 5. Moderate+ negatives force review; any negative blocks VERIFIED.
    if moderate_or_strong_refutes:
        reasons.append(
            "Moderate-or-strong negative evidence present: "
            + "; ".join(e.kind for e in moderate_or_strong_refutes)
        )
        if score < 41:
            score = 41.0

    # 5b. VERIFIED requires real supporting evidence: at least one
    # MODERATE-or-stronger support. Absence of negatives / trivial
    # self-asserted weak supports can never verify a document.
    meaningful_supports = [
        e for e in evidence
        if e.polarity == EvidencePolarity.SUPPORTS
        and e.strength != EvidenceStrength.WEAK
    ]
    if not meaningful_supports and score <= 40:
        reasons.append(
            "No moderate-or-stronger supporting evidence; "
            "document cannot be VERIFIED on absence of negatives alone."
        )
        score = 41.0  # at best REVIEW_REQUIRED

    # 6. Thresholds on the (possibly capped/raised) score.
    if score <= 20:
        if remaining_refutes:
            reasons.append("Unresolved negative observation(s) prevent VERIFIED.")
            state = VerificationState.ACCEPTABLE
        else:
            state = VerificationState.VERIFIED
    elif score <= 40:
        state = VerificationState.ACCEPTABLE
        if remaining_refutes:
            reasons.append("Minor unresolved observations keep this below VERIFIED.")
    elif score <= 65:
        state = VerificationState.REVIEW_REQUIRED
    else:
        state = VerificationState.SUSPICIOUS

    return _finalize(state, reasons, overridden, assessment, score)


def decide_application(
    document_decisions: Dict[str, DocumentDecision],
    required_types: List[str],
) -> ApplicationDecision:
    """Weakest-link across submitted documents + required-doc completeness.

    Missing documents never fabricate a state for themselves; they are
    reported separately so the Applying Agent's own readiness gate (which
    already understands "missing") stays the authority on completeness.
    """
    reasons: List[str] = []
    missing = [t for t in required_types if t not in document_decisions]

    if not document_decisions:
        reasons.append("No documents were submitted for verification.")
        return ApplicationDecision(
            state=VerificationState.UNSUPPORTED,
            document_states={},
            missing_documents=list(missing),
            complete=False,
            reasons=reasons,
        )

    states = [d.state for d in document_decisions.values()]
    overall = worst_state(states) or VerificationState.REVIEW_REQUIRED

    if missing:
        reasons.append(f"Missing required document(s): {', '.join(missing)}.")
        # Incomplete packet can never be VERIFIED/ACCEPTABLE overall.
        if overall in (VerificationState.VERIFIED, VerificationState.ACCEPTABLE):
            overall = VerificationState.REVIEW_REQUIRED
            reasons.append(
                "Overall state capped at REVIEW_REQUIRED until all "
                "required documents are submitted."
            )
    if overall == VerificationState.UNSUPPORTED:
        reasons.append(
            "At least one document could not be processed by the pipeline."
        )

    return ApplicationDecision(
        state=overall,
        document_states={t: d.state for t, d in document_decisions.items()},
        missing_documents=missing,
        complete=not missing,
        reasons=reasons,
    )
