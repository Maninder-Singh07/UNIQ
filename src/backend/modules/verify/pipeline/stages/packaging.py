"""Stage 15 -- evidence fusion (deterministic dedupe/merge/weight).

Fusion is deterministic bookkeeping, not judgement: it dedupes repeated
evidence (same kind+polarity+strength from different stages collapses into
one with max confidence) and counts tiers. The tier summary is what the
decision layer reasons over. Judgement stays in risk + decision.
"""

from __future__ import annotations

from typing import Any, Dict, List

from ...core.decision import ApplicationDecision, DocumentDecision
from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from ...core.states import VerificationState
from ...issuers import adapter_inventory
from .base import Stage


def fuse_evidence(items: List[EvidenceItem]) -> Dict[str, Any]:
    """Dedupe + tier-count evidence. Deterministic; preserves order.

    Two items fuse when kind, polarity and strength all match -- e.g. a
    weak "no EXIF" flag from two different stages says the same thing once.
    Fused items keep max(confidence) and the earliest position.
    """
    fused: List[EvidenceItem] = []
    seen: Dict[tuple, int] = {}
    for item in items:
        key = (item.kind, item.polarity, item.strength)
        if key in seen:
            idx = seen[key]
            fused[idx].confidence = max(fused[idx].confidence, item.confidence)
        else:
            seen[key] = len(fused)
            fused.append(item)

    tiers = {"strong": 0, "moderate": 0, "weak": 0}
    refutes = {"strong": 0, "moderate": 0, "weak": 0}
    supports = {"strong": 0, "moderate": 0, "weak": 0}
    for item in fused:
        tier = item.strength.value
        tiers[tier] += 1
        if item.polarity is EvidencePolarity.REFUTES:
            refutes[tier] += 1
        elif item.polarity is EvidencePolarity.SUPPORTS:
            supports[tier] += 1

    return {
        "items": fused,
        "tier_summary": {
            "total": len(fused),
            "by_strength": tiers,
            "refuting": refutes,
            "supporting": supports,
        },
    }


class FusionStage(Stage):
    """Stamp the fused tier summary for the report (engine-side fusion)."""

    name = "evidence_fusion"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        # The engine fuses evidence itself (it needs cross-stage visibility);
        # this pseudo-stage stamps the summary so the pipeline order stays
        # honest and the report shows fusion ran.
        evidence = ctx.extracted.get("_evidence") or []
        summary = fuse_evidence(list(evidence))["tier_summary"]
        result.meta["tier_summary"] = summary
        result.skipped = not evidence
        return result


# ---------------------------------------------------------------------------
# Stage 18 -- verification packaging (function; engine invokes it)
# ---------------------------------------------------------------------------

_VERDICT_LABELS = {
    VerificationState.VERIFIED: "Verified",
    VerificationState.ACCEPTABLE: "Acceptable - minor observations",
    VerificationState.REVIEW_REQUIRED: "Needs human review",
    VerificationState.SUSPICIOUS: "Suspicious - fraud indicators",
    VerificationState.UNSUPPORTED: "Unsupported - cannot verify this document",
}

_V1_STATE_MAP = {
    VerificationState.VERIFIED: "VERIFIED",
    VerificationState.ACCEPTABLE: "VERIFIED",
    VerificationState.REVIEW_REQUIRED: "FLAGGED",
    VerificationState.SUSPICIOUS: "REJECTED",
    VerificationState.UNSUPPORTED: "FLAGGED",
}


def build_verification_package(
    trace_id: str,
    student_id: str,
    university_id: str,
    university_meta: dict,
    required_types: list,
    document_reports: list,
    decisions: dict,
    application: ApplicationDecision,
    pipeline_version: str,
    stage_manifest: dict,
    total_duration_ms: int,
) -> dict:
    """The structured verification package handed downstream.

    Consumed by:
    * the Applying Agent readiness gate (via the apply document store --
      pipeline/package_writer.py maps APPLY_STATUS_MAP onto the exact record
      shape apply's LiveDocVerificationService reads);
    * the frontend report view (v1-compatible verdict fields included);
    * human reviewers (every reason + evidence item is explainable).
    """
    documents = []
    for report in document_reports:
        decision: DocumentDecision = decisions[report["doc_type"]]
        documents.append(
            {
                "doc_id": report["doc_id"],
                "doc_type": report["doc_type"],
                "filename": report["filename"],
                "state": decision.state.value,
                # v1-compatible fields (frontend types/verify.ts) so the
                # existing UI renders v2 reports unchanged:
                "verdict": decision.v1_verdict,
                "verdict_label": _VERDICT_LABELS[decision.state],
                "trust_score": 100 - decision.risk_score,
                "evidence": report["evidence"],
                "risk": report["risk"],
                "decision": decision.to_dict(),
                "stages": report["stages"],
                "file_hash": report["file_hash"],
            }
        )

    return {
        "trace_id": trace_id,
        "pipeline_version": pipeline_version,
        "student_id": student_id,
        "university_id": university_id,
        "university_name": university_meta.get("name", university_id),
        "registry": university_meta.get("registry"),
        "required_documents": list(required_types),
        # Five-state application outcome:
        "verification_state": application.state.value,
        "application": application.to_dict(),
        # v1-compatible overall fields (frontend contract):
        "overall_verdict": _V1_STATE_MAP[application.state],
        "overall_verdict_label": _VERDICT_LABELS[application.state],
        "overall_trust_score": (
            min(100 - d.risk_score for d in decisions.values())
            if decisions
            else 0
        ),
        "missing_documents": application.missing_documents,
        "documents": documents,
        # Transparency:
        "stage_manifest": stage_manifest,
        "issuer_adapters": adapter_inventory(),
        "deterministic_first": True,
        "duration_ms": total_duration_ms,
    }