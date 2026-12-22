"""Stage -- content-based document classification (Phase 2, slice 2).

Classifies WHAT the uploaded document actually is from its extracted text
alone: an independent, content-level second opinion that complements the
identification stage (which validates the DECLARED type against the
catalogue -- see stages/identify.py; no logic is duplicated here). The
declared type is only read AFTER classification, to compare against it.

Deterministic-first: the classifier counts DISTINCT keyword-signal hits
per known document type, so every conclusion is countable and
explainable.

Evidence calibration (Phase-2 floors):
* agreement with the declared type      -> WEAK support (text quantity
  proves little on its own);
* disagreement with 3+ distinct hits    -> deterministic inconsistency ->
  MODERATE refute (mirrors extension-content and field mismatches);
* disagreement with exactly 2 hits     -> advisory WEAK refute;
* unresolved text (no/tied signals)    -> NEUTRAL gap; sparse or messy
  OCR NEVER implies fraud.

Bus publications (consumed by the slice-3 reference comparator):
``ctx.extracted['content_type']`` (key or None), ``content_type_confidence``
and ``content_type_scores`` (per-type distinct-hit counts).
"""

from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage

# Distinct keyword signals per catalogue doc type. Patterns are specific
# enough to separate adjacent types (Class X vs Class XII) and deliberately
# exclude generic vocabulary (roll no, percentage, board) shared by several
# types, so a single shared word can never tip a classification.
_CONTENT_SIGNALS: Dict[str, Tuple[str, ...]] = {
    "tenth_marksheet": (
        r"\bclass\s*x\b",
        r"\bclass\s*10(?:th)?\b",
        r"\bsecondary\sschool\b",
        r"\bmatriculation\b",
        r"\bsslc\b",
    ),
    "twelfth_marksheet": (
        r"\bclass\s*xii\b",
        r"\bclass\s*12(?:th)?\b",
        r"\bsenior\sschool\b",
        r"\bhigher\ssecondary\b",
        r"\bhsc\b",
    ),
    "transfer_certificate": (
        r"\btransfer\scertificate\b",
        r"\bconduct\scertificate\b",
        r"\bschool\sleaving\scertificate\b",
    ),
    "id_proof": (
        r"\baadhaar\b",
        r"\buidai\b",
        r"\bunique\sidentification\b",
        r"\bidentity\scard\b",
        r"\bdriving\slicen[cs]e\b",
    ),
    "high_school_transcript": (
        r"\btranscript\b",
        r"\bacademic\srecord\b",
        r"\bgpa\b",
        r"\bsemester\b",
        r"\bcredit\shours?\b",
    ),
    "bachelor_transcript": (
        # Shared transcript vocabulary: a bachelor's transcript IS a
        # transcript, so these tie with high_school_transcript and resolve
        # unresolved/neutral rather than misclassifying either way (ties
        # below are unresolved, so a shared word alone can never tip).
        r"\btranscript\b",
        r"\bgpa\b",
        r"\bsemester\b",
        # Degree-level signals: only these unshared words can break a tie.
        r"\bbachelor(?:'s)?\s+(?:of|degree|transcript)\b",
        r"\bundergraduate\s+(?:degree|transcript|record|studies)\b",
    ),
    "passport": (
        r"\bpassport\b",
        r"\brepublic\sof\sindia\b",
        r"\bplace\sof\sissue\b",
        r"\bnationality\b",
        r"\bdate\sof\sbirth\b",
    ),
    "sop": (
        r"\bstatement\sof\spurpose\b",
        r"\bcareer\sobjectives?\b",
        r"\bmotivation\sletter\b",
        r"\baspir(?:e|ing)\sto\spursue\b",
    ),
    "recommendation_letter": (
        r"\bletter\sof\srecommendation\b",
        r"\brecommendation\sletter\b",
        r"\bpleased\sto\srecommend\b",
        r"\bstrongly\srecommend\b",
    ),
    "english_proficiency": (
        r"\btoefl\b",
        r"\bielts\b",
        r"\btest\sof\senglish\b",
        r"\benglish\sproficiency\b",
    ),
}

class DocClassificationStage(Stage):
    """Classifies the document from its text, then compares with declared."""

    name = "doc_classification"

    # Distinct hits needed for a classification disagreement to count as a
    # deterministic inconsistency (MODERATE) rather than advisory (WEAK).
    STRONG_DISAGREE_HITS = 3

    def __init__(
        self, signals: Optional[Dict[str, Tuple[str, ...]]] = None
    ) -> None:
        # Injectable signal table (tests use curated tables; production
        # uses the catalogue defaults above).
        self._signals = signals if signals is not None else _CONTENT_SIGNALS

    def classify(self, text: str) -> Tuple[Optional[str], float, Dict[str, int]]:
        """Best type, confidence and per-type distinct-signal hit counts.

        Returns ``(None, 0.0, scores)`` when no type wins outright (no hits
        at all, or a tie at the top): sparse text is unresolved, never fraud.
        """
        scores: Dict[str, int] = {}
        for doc_type, patterns in self._signals.items():
            hits = sum(
                1
                for pattern in patterns
                if re.search(pattern, text, re.IGNORECASE)
            )
            if hits:
                scores[doc_type] = hits

        if not scores:
            return None, 0.0, scores

        # Deterministic ranking: most hits wins; ties are unresolved.
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        best_type, best_count = ranked[0]
        if len(ranked) > 1 and ranked[1][1] == best_count:
            return None, 0.0, scores

        total = sum(scores.values())
        confidence = round(best_count / total, 3) if total else 0.0
        return best_type, confidence, scores

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        declared = ctx.declared_type
        text = str(ctx.extracted.get("raw_text", "") or "")

        # Bus defaults -- always present after this stage, even on skips.
        ctx.extracted["content_type"] = None
        ctx.extracted["content_type_confidence"] = 0.0
        ctx.extracted["content_type_scores"] = {}

        if not text.strip():
            # No text is the OCR stage's capability gap, not ours: nothing
            # to classify, so this stage has no opinion at all.
            result.skipped = True
            result.flags.append("No extracted text available to classify.")
            return result

        best_type, confidence, scores = self.classify(text)
        ctx.extracted["content_type"] = best_type
        ctx.extracted["content_type_confidence"] = confidence
        ctx.extracted["content_type_scores"] = scores
        result.meta["classified_type"] = best_type
        result.meta["confidence"] = confidence

        if best_type is None:
            # Unresolved (sparse or tied signals) -> neutral gap; messy OCR
            # NEVER implies fraud.
            result.flags.append(
                "Text lacks enough distinguishing signals to classify the type."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="content_type_unresolved",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.3,
                    detail=(
                        "The extracted text does not contain enough "
                        "distinguishing signals to classify the document type."
                    ),
                    payload={"types_with_signals": sorted(scores)},
                )
            )
            return result

        if best_type == declared:
            result.evidence.append(
                EvidenceItem(
                    kind="content_type_match",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=confidence,
                    detail=(
                        "The document's content signals are consistent with "
                        f"the declared type '{best_type}'."
                    ),
                    payload={
                        "declared_type": declared,
                        "classified_type": best_type,
                        "classified_hits": scores[best_type],
                    },
                )
            )
            return result

        # Disagreement between content and declaration.
        hits = scores[best_type]
        if hits >= self.STRONG_DISAGREE_HITS:
            # 3+ distinct signals: a deterministic inconsistency, mirroring
            # extension-content and field mismatches elsewhere in the
            # pipeline.
            strength = EvidenceStrength.MODERATE
            ev_confidence = 0.75
        else:
            strength = EvidenceStrength.WEAK
            ev_confidence = 0.55
        result.evidence.append(
            EvidenceItem(
                kind="content_type_mismatch",
                stage=self.name,
                polarity=EvidencePolarity.REFUTES,
                strength=strength,
                confidence=ev_confidence,
                detail=(
                    f"Content signals point to '{best_type}' "
                    f"({hits} distinct signal(s)) while the document is "
                    f"declared as '{declared}'."
                ),
                payload={
                    "declared_type": declared,
                    "classified_type": best_type,
                    "classified_hits": hits,
                    "classification_confidence": confidence,
                },
            )
        )
        return result

