"""Explainable, factor-based risk scoring.

The score is NOT a black box: it is a base plus the sum of signed factor
weights, and every factor names the evidence that produced it. Strength
weights implement the evidence hierarchy -- one strong refuting fact weighs
more than several weak heuristics:

    base 10  +  SUM refutes  (strong 45 / moderate 20 / weak  8)
             -  SUM supports (strong 30 / moderate 12 / weak  4)   clamp 0..100

Confidence scales each factor, so a 0.5-confident heuristic contributes half
its weight. NEUTRAL evidence contributes nothing (gaps are not risk).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .evidence import EvidenceItem, EvidencePolarity, EvidenceStrength
from .states import VerificationState

BASE_RISK = 10.0

RISK_WEIGHTS = {
    EvidenceStrength.STRONG: 45.0,
    EvidenceStrength.MODERATE: 20.0,
    EvidenceStrength.WEAK: 8.0,
}

MITIGATION_WEIGHTS = {
    EvidenceStrength.STRONG: 30.0,
    EvidenceStrength.MODERATE: 12.0,
    EvidenceStrength.WEAK: 4.0,
}


@dataclass
class RiskFactor:
    """One named, weighted contribution to the risk score."""

    name: str
    direction: str                     # "risk" | "mitigation"
    weight: float
    explanation: str
    evidence_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "direction": self.direction,
            "weight": round(self.weight, 2),
            "explanation": self.explanation,
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass
class RiskAssessment:
    score: int
    band_hint: VerificationState
    factors: List[RiskFactor] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "band_hint": self.band_hint.value,
            "factors": [f.to_dict() for f in self.factors],
        }


def _band(score: float) -> VerificationState:
    """Score-only hint; the decision layer refines it with override rules."""
    if score <= 20:
        return VerificationState.VERIFIED
    if score <= 40:
        return VerificationState.ACCEPTABLE
    if score <= 65:
        return VerificationState.REVIEW_REQUIRED
    return VerificationState.SUSPICIOUS


def assess_risk(evidence: List[EvidenceItem]) -> RiskAssessment:
    """Deterministically translate evidence into explainable risk factors."""
    factors: List[RiskFactor] = []
    total = BASE_RISK

    for item in evidence:
        if item.polarity == EvidencePolarity.NEUTRAL:
            continue
        confidence = min(max(item.confidence, 0.0), 1.0)
        if item.polarity == EvidencePolarity.REFUTES:
            weight = RISK_WEIGHTS[item.strength] * confidence
            total += weight
            direction = "risk"
        else:
            weight = MITIGATION_WEIGHTS[item.strength] * confidence
            total -= weight
            direction = "mitigation"
        factors.append(
            RiskFactor(
                name=f"{item.kind}:{item.strength.value}",
                direction=direction,
                weight=weight,
                explanation=item.detail or item.kind,
                evidence_ids=[item.id],
            )
        )

    score = int(max(0.0, min(100.0, total)))
    return RiskAssessment(score=score, band_hint=_band(score), factors=factors)
