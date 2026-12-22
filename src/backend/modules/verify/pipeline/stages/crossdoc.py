"""Stage 7 -- cross-document identity matching.

The engine (and only the engine) maintains a per-application identity
registry: every document's extracted identity fields are collected into a
registry list before this stage runs. The stage then compares THIS
document's identity against every OTHER document's identity:

* consistent name/dob/id across documents -> MODERATE support (all the
  documents belong to the same person);
* a name/dob/id that differs across documents -> MODERATE refute (identity
  swap / mixed-person application);
* no other document carries identity -> NEUTRAL skip (single-document apps).

All matching is deterministic (rapidfuzz when available, exact fallback), so
no stage depends on an LLM for identity logic.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage

NAME_MATCH_THRESHOLD = 85


def _normalize_name(value: str) -> str:
    return " ".join(str(value).lower().replace(".", " ").split())


def _normalize_date(value: str) -> str:
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    if len(digits) == 8:  # DDMMYYYY / YYYYMMDD -> canonical YYYYMMDD
        if digits[:2] in ("19", "20"):
            return digits
        return digits[4:] + digits[2:4] + digits[:2]
    return digits


def _fuzz_score(a: str, b: str) -> Optional[float]:
    try:
        from rapidfuzz import fuzz  # lazy, optional

        return float(fuzz.ratio(_normalize_name(a), _normalize_name(b)))
    except ImportError:
        return None


def names_match(a: str, b: str) -> bool:
    """Exact after normalization, or rapidfuzz ratio >= 85 when available."""
    na, nb = _normalize_name(a), _normalize_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    score = _fuzz_score(a, b)
    return score is not None and score >= NAME_MATCH_THRESHOLD


def dates_match(a: str, b: str) -> bool:
    return bool(a and b) and _normalize_date(a) == _normalize_date(b)


class CrossDocumentIdentityStage(Stage):
    """Compare this document's identity against its sibling documents."""

    name = "cross_document_identity"

    def __init__(self, registry: Optional[List[Dict[str, Any]]] = None):
        # Shared per-application identity registry, injected by the engine.
        self._registry = registry or []

    def _own_identity(self, ctx: DocumentContext) -> Dict[str, Any]:
        fields: Dict[str, str] = ctx.extracted.get("fields") or {}
        record: Dict[str, Any] = ctx.applicant_record or {}
        return {
            "doc_id": ctx.doc_id,
            "doc_type": ctx.declared_type,
            "name": fields.get("name") or record.get("name"),
            "dob": fields.get("date_of_birth") or record.get("date_of_birth"),
            "id_number": fields.get("id_number")
            or fields.get("passport_number")
            or record.get("id_number")
            or record.get("passport_number"),
        }

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        own = self._own_identity(ctx)
        ctx.extracted["identity"] = own

        others = [e for e in self._registry if e.get("doc_id") != ctx.doc_id]
        if not others:
            result.flags.append(
                "No other documents with identity fields; cross-document "
                "matching skipped."
            )
            result.skipped = True
            return result

        comparisons = 0
        name_mismatches: List[str] = []
        dob_mismatches: List[str] = []
        id_mismatches: List[str] = []
        name_matches = 0

        for other in others:
            other_name = other.get("name")
            if own.get("name") and other_name:
                comparisons += 1
                if names_match(own["name"], other_name):
                    name_matches += 1
                else:
                    name_mismatches.append(str(other.get("doc_type", "other")))

            other_dob = other.get("dob")
            if own.get("dob") and other_dob:
                comparisons += 1
                if not dates_match(own["dob"], other_dob):
                    dob_mismatches.append(str(other.get("doc_type", "other")))

            other_id = other.get("id_number")
            if own.get("id_number") and other_id:
                comparisons += 1
                if (
                    str(own["id_number"]).strip().lower()
                    != str(other_id).strip().lower()
                ):
                    id_mismatches.append(str(other.get("doc_type", "other")))

        if comparisons == 0:
            result.flags.append(
                "No identity fields overlap across documents; nothing to match."
            )
            result.skipped = True
            return result

        result.meta["comparisons"] = comparisons
        result.meta["name_matches"] = name_matches
        self._emit(result, name_matches, name_mismatches, dob_mismatches, id_mismatches)
        return result

    def _emit(
        self, result, name_matches, name_mismatches, dob_mismatches, id_mismatches
    ) -> None:
        if name_mismatches:
            result.flags.append(
                "Name differs across documents: "
                + ", ".join(sorted(set(name_mismatches)))
                + "."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="identity_name_mismatch",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.9,
                    detail=(
                        "The person named on this document does not match "
                        "the name on: "
                        + ", ".join(sorted(set(name_mismatches)))
                        + "."
                    ),
                    payload={"mismatched_with": sorted(set(name_mismatches))},
                )
            )
        elif name_matches:
            result.evidence.append(
                EvidenceItem(
                    kind="identity_name_consistent",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.9,
                    detail=(
                        "The applicant's name is consistent across all "
                        f"{name_matches + 1} document(s)."
                    ),
                )
            )

        if dob_mismatches:
            result.evidence.append(
                EvidenceItem(
                    kind="identity_dob_mismatch",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.9,
                    detail=(
                        "Date of birth differs across documents: "
                        + ", ".join(sorted(set(dob_mismatches)))
                        + "."
                    ),
                    payload={"mismatched_with": sorted(set(dob_mismatches))},
                )
            )
        if id_mismatches:
            result.evidence.append(
                EvidenceItem(
                    kind="identity_id_mismatch",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.85,
                    detail=(
                        "Identity number differs across documents: "
                        + ", ".join(sorted(set(id_mismatches)))
                        + ". (Different ID kinds, e.g. national ID vs "
                        "passport, are expected to differ; same-kind "
                        "differences are not.)"
                    ),
                    payload={"mismatched_with": sorted(set(id_mismatches))},
                )
            )