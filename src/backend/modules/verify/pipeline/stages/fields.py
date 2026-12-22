"""Stage 5 -- deterministic per-field extraction + application cross-check.

Regex/label parsing extracts each field the document type declares
(document_types.json drives the vocabulary). Extracted values are then
compared against the applicant record (the University Agent's live profile)
with rapidfuzz: an exact/near match is MODERATE support (consistency), a
fuzzy miss is MODERATE refutation. The student is never re-asked -- the
record arrives via the API layer exactly as in v1.

Deterministic-first: no LLM here. GLM semantic assistance on messy OCR is a
later stage's concern and always labelled weak, validated, and optional.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Pattern, Tuple

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage

# Fuzzy thresholds (rapidfuzz partial_ratio): >=85 match, 60..85 partial,
# <60 mismatch. Partial_ratio is generous with substring noise, so the
# thresholds are deliberately tight.
MATCH_THRESHOLD = 85
PARTIAL_THRESHOLD = 60

_FIELD_PATTERNS: Dict[str, List[Pattern[str]]] = {
    "name": [
        re.compile(r"\bname\b\s*[:\-]\s*([A-Za-z .'\-]+)", re.I),
        re.compile(
            r"(?:candidate|student|holder|applicant)[^\n:]{0,20}[:\-]\s*([A-Za-z .'\-]+)",
            re.I,
        ),
    ],
    "roll_number": [
        re.compile(r"roll\s*(?:no|number)?\.?\s*[:\-]\s*([A-Za-z0-9/\-]+)", re.I),
        re.compile(
            r"registration\s*(?:no|number)?\.?\s*[:\-]\s*([A-Za-z0-9/\-]+)", re.I
        ),
    ],
    "board": [
        re.compile(r"board\s*[:\-]\s*([A-Za-z .()]+)", re.I),
    ],
    "percentage": [
        re.compile(
            r"percentage\s*[:\-]\s*([0-9]{1,3}(?:\.[0-9]+)?)\s*%?", re.I
        ),
    ],
    "gpa": [
        re.compile(r"\bCGPA\b\s*[:\-]?\s*([0-9]{1,2}(?:\.[0-9]+)?)", re.I),
        re.compile(r"\bGPA\b\s*[:\-]?\s*([0-9]{1,2}(?:\.[0-9]+)?)", re.I),
    ],
    "exam_year": [
        re.compile(r"(?:exam(?:ination)?\s*)?year\s*[:\-]\s*((?:19|20)\d{2})", re.I),
    ],
    "school_name": [
        re.compile(
            r"(?:school|institute|college|academy)[^\n:]{0,25}[:\-]\s*([A-Za-z .,'()\-]+)",
            re.I,
        ),
    ],
    "id_number": [
        re.compile(
            r"(?:id|identity|aadhaar|aadhar)\s*(?:no|number)?\.?\s*[:\-]\s*([A-Za-z0-9\-]+)",
            re.I,
        ),
    ],
    "passport_number": [
        re.compile(r"passport\s*(?:no|number)?\.?\s*[:\-]\s*([A-Za-z0-9]+)", re.I),
    ],
    "nationality": [
        re.compile(r"nationality\s*[:\-]\s*([A-Za-z ]+)", re.I),
    ],
    "date_of_birth": [
        re.compile(
            r"(?:date of birth|d\.?o\.?b\.?)\s*[:\-]\s*([0-9]{1,4}[/.-][0-9]{1,2}[/.-][0-9]{1,4})",
            re.I,
        ),
    ],
    "test_type": [
        re.compile(
            r"\b(IELTS|TOEFL|PTE\s*Academic|Duolingo\s*English\s*Test|Cambridge)\b",
            re.I,
        ),
    ],
    "score": [
        re.compile(r"(?:overall\s*)?score\s*[:\-]\s*([0-9]{1,3}(?:\.[0-9]+)?)", re.I),
        re.compile(r"(?:IELTS|TOEFL)[^\n]{0,30}?\b([0-9](?:\.[0-9])?)\b", re.I),
    ],
    "graduation_year": [
        re.compile(r"graduat\w*\s*(?:year)?\s*[:\-]\s*((?:19|20)\d{2})", re.I),
    ],
    "recommender_name": [
        re.compile(
            r"(?:recommender|referee|professor|teacher)[^\n:]{0,20}[:\-]\s*([A-Za-z .'\-]+)",
            re.I,
        ),
    ],
}

# Bare fallback for percentage when no label is present.
_PERCENT_BARE = re.compile(r"\b([0-9]{1,3}(?:\.[0-9]+)?)\s*%")

# Fields extracted for EVERY document regardless of its declared profile.
# The declared profile (document_types.json -- shared with the v1 pipeline,
# hence not modified) governs what "missing" means and what the applicant
# record is cross-checked on first; the auxiliary set exists so the
# consistency/academic/cross-document stages always have identity and
# timeline fields to reason about.
AUXILIARY_FIELDS = [
    "name",
    "date_of_birth",
    "exam_year",
    "graduation_year",
    "gpa",
    "percentage",
]


def _fuzz_module() -> Any:
    from rapidfuzz import fuzz  # lazy, optional dependency

    return fuzz


def extract_fields(
    text: str, field_names: List[str]
) -> Dict[str, Tuple[str, float]]:
    """Deterministic label-driven extraction: field -> (value, confidence).

    Confidence 1.0 = label-adjacent regex hit; 0.5 = bare-pattern fallback
    (e.g. any percentage on the page when no 'Percentage:' label exists).
    """
    out: Dict[str, Tuple[str, float]] = {}
    for name in field_names:
        patterns = _FIELD_PATTERNS.get(name, [])
        for pattern in patterns:
            match = pattern.search(text)
            if match:
                out[name] = (match.group(1).strip(), 1.0)
                break
        else:
            if name == "percentage":
                bare = _PERCENT_BARE.search(text)
                if bare:
                    out[name] = (bare.group(1), 0.5)
    return out


def compare_field(expected: str, extracted: str, fuzz: Any) -> Tuple[str, float]:
    """Compare an applicant-record value with the extracted value.

    Returns (verdict, score): verdict in {"match","partial","mismatch"},
    score is the fuzzy partial ratio 0..100.
    """
    exp = str(expected).strip().lower()
    got = str(extracted).strip().lower()
    if not exp or not got:
        return "mismatch", 0.0
    if exp == got:
        return "match", 100.0
    score = float(fuzz.partial_ratio(exp, got))
    if score >= MATCH_THRESHOLD:
        return "match", score
    if score >= PARTIAL_THRESHOLD:
        return "partial", score
    return "mismatch", score


class FieldExtractionStage(Stage):
    """Parse declared fields from OCR text; cross-check against the record."""

    name = "field_extraction"

    def __init__(self, fields_by_type: Optional[Dict[str, List[str]]] = None):
        # document_types.json vocabulary, injectable for tests.
        self._fields_by_type = fields_by_type

    def _field_names(self, ctx: DocumentContext) -> List[str]:
        if self._fields_by_type is not None:
            return list(self._fields_by_type.get(ctx.declared_type, []))
        return list(ctx.doc_meta.get("fields", []))

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        text = ctx.extracted.get("raw_text", "") or ""
        field_names = self._field_names(ctx)
        ctx.extracted["fields"] = {}

        if not text:
            result.flags.append("No OCR text available; field extraction skipped.")
            result.skipped = True
            return result

        if not field_names:
            result.flags.append(
                f"No field profile for '{ctx.declared_type}'; only identity "
                "fields will be attempted."
            )
            field_names = ["name"]

        declared_names = list(field_names)
        # Declared + auxiliary (deduped, declared order preserved).
        extract_names = list(dict.fromkeys(declared_names + AUXILIARY_FIELDS))

        extracted = extract_fields(text, extract_names)
        ctx.extracted["fields"] = {k: v[0] for k, v in extracted.items()}
        ctx.extracted["field_confidence"] = {
            k: v[1] for k, v in extracted.items()
        }
        result.meta["extracted_count"] = len(extracted)
        result.meta["fields_found"] = sorted(extracted)

        # Only DECLARED fields count as "missing" -- the auxiliary set is a
        # bonus for consistency stages, never a requirement.
        missing = [f for f in declared_names if f not in extracted]
        if missing:
            result.flags.append(
                "Could not locate expected field(s): " + ", ".join(missing) + "."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="fields_missing",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.5,
                    detail=(
                        "Label-based extraction did not find: "
                        + ", ".join(missing)
                        + " (may be OCR noise rather than absence)."
                    ),
                    payload={"missing_fields": missing},
                )
            )

        record: Dict[str, Any] = ctx.applicant_record or {}
        if not record:
            result.flags.append(
                "No applicant record supplied; cross-check skipped."
            )
            return result
        self._crosscheck(result, extracted, record)
        return result

    def _crosscheck(self, result, extracted, record) -> None:
        """Compare extracted values against the applicant record."""
        try:
            fuzz = _fuzz_module()
        except ImportError:
            result.flags.append(
                "rapidfuzz not installed; cross-check limited to exact matches."
            )
            fuzz = None

        checked = 0
        for field, (value, confidence) in extracted.items():
            expected = record.get(field)
            if expected is None or str(expected).strip() == "":
                continue  # record doesn't hold this field -> nothing to check
            checked += 1
            if fuzz is not None:
                verdict, score = compare_field(str(expected), value, fuzz)
            else:
                verdict = (
                    "match"
                    if str(expected).strip().lower() == value.strip().lower()
                    else "mismatch"
                )
                score = 100.0 if verdict == "match" else 0.0

            base_confidence = min(confidence, score / 100.0)
            if verdict == "match":
                result.evidence.append(
                    EvidenceItem(
                        kind="field_match",
                        stage=self.name,
                        polarity=EvidencePolarity.SUPPORTS,
                        strength=EvidenceStrength.MODERATE,
                        confidence=max(0.5, base_confidence),
                        detail=(
                            f"'{field}' on the document matches the "
                            "application record."
                        ),
                        payload={"field": field, "score": round(score, 1)},
                    )
                )
            elif verdict == "partial":
                result.evidence.append(
                    EvidenceItem(
                        kind="field_partial_match",
                        stage=self.name,
                        polarity=EvidencePolarity.NEUTRAL,
                        strength=EvidenceStrength.WEAK,
                        confidence=base_confidence,
                        detail=(
                            f"'{field}' is only a partial match with the "
                            "application record (possible OCR noise)."
                        ),
                        payload={"field": field, "score": round(score, 1)},
                    )
                )
            else:
                result.evidence.append(
                    EvidenceItem(
                        kind="field_mismatch",
                        stage=self.name,
                        polarity=EvidencePolarity.REFUTES,
                        strength=EvidenceStrength.MODERATE,
                        confidence=max(0.6, base_confidence),
                        detail=(
                            f"'{field}' on the document does not match the "
                            "application record."
                        ),
                        payload={"field": field, "score": round(score, 1)},
                    )
                )

        result.meta["fields_crosschecked"] = checked
        if checked == 0:
            result.flags.append(
                "Applicant record has no overlapping fields to cross-check."
            )