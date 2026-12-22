"""Stages 6 + 8 -- internal consistency & academic logic (both deterministic).

internal_consistency: in-document sanity on extracted fields -- value ranges
(percentage 0-100, GPA 0-10, plausible years), date arithmetic, and
self-contradictions (e.g. an exam year in the future, a DOB after the exam).

academic_logic: cross-field academic semantics -- grading-scale consistency
(percentage vs GPA vocabulary) and arithmetic on subject/marks tables when
the OCR text carries them (deterministic parsing, never the LLM).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage

# A "future" document is suspicious; allow a small clock-skew margin.
_MAX_FUTURE_YEARS = 1
_MIN_EXAM_YEAR = 1950
_SUBJECT_ROW = re.compile(
    r"([A-Za-z][A-Za-z ./&]{1,40}?)\s+([0-9]{1,3})\s+([0-9]{1,3})"
)


def _current_year() -> int:
    return date.today().year


def _to_float(value) -> Optional[float]:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _to_int_year(value) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_year_from_date(value: str) -> Optional[int]:
    years = re.findall(r"(?:19|20)\d{2}", str(value))
    return int(years[0]) if years else None


class InternalConsistencyStage(Stage):
    """Deterministic in-document field sanity."""

    name = "internal_consistency"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        fields: Dict[str, str] = ctx.extracted.get("fields") or {}
        if not fields:
            result.flags.append("No extracted fields; internal consistency skipped.")
            result.skipped = True
            return result

        current = _current_year()
        checks: List[Tuple[str, bool, str]] = []

        percentage = _to_float(fields.get("percentage"))
        if percentage is not None:
            checks.append(
                (
                    "percentage_range",
                    0.0 <= percentage <= 100.0,
                    f"Percentage {percentage} is outside the 0-100 range.",
                )
            )

        gpa = _to_float(fields.get("gpa"))
        if gpa is not None:
            checks.append(
                (
                    "gpa_range",
                    0.0 <= gpa <= 10.0,
                    f"GPA/CGPA {gpa} is outside the 0-10 range.",
                )
            )

        for year_field in ("exam_year", "graduation_year"):
            year = _to_int_year(fields.get(year_field))
            if year is not None:
                checks.append(
                    (
                        f"{year_field}_plausible",
                        _MIN_EXAM_YEAR <= year <= current + _MAX_FUTURE_YEARS,
                        f"{year_field} {year} is implausible "
                        f"(expected {_MIN_EXAM_YEAR}-{current + _MAX_FUTURE_YEARS}).",
                    )
                )

        dob = fields.get("date_of_birth")
        if dob:
            dob_year = _parse_year_from_date(dob)
            exam_year = _to_int_year(
                fields.get("exam_year")
            ) or _to_int_year(fields.get("graduation_year"))
            if dob_year is not None and exam_year is not None:
                checks.append(
                    (
                        "dob_before_exam",
                        dob_year < exam_year,
                        f"Date of birth ({dob_year}) is not before the "
                        f"examination year ({exam_year}).",
                    )
                )
                age = exam_year - dob_year
                checks.append(
                    (
                        "exam_age_plausible",
                        10 <= age <= 80,
                        f"Age at examination ({age}) is implausible.",
                    )
                )

        for kind, ok, message in checks:
            if ok:
                result.evidence.append(
                    EvidenceItem(
                        kind=kind,
                        stage=self.name,
                        polarity=EvidencePolarity.SUPPORTS,
                        strength=EvidenceStrength.WEAK,
                        confidence=0.8,
                        detail=message.replace(" is implausible", " is plausible").replace(" is outside", " is inside").replace(" is not before", " is before"),
                    )
                )
            else:
                result.flags.append(message)
                result.evidence.append(
                    EvidenceItem(
                        kind=kind,
                        stage=self.name,
                        polarity=EvidencePolarity.REFUTES,
                        strength=EvidenceStrength.MODERATE,
                        confidence=0.9,
                        detail=message,
                    )
                )

        result.meta["checks_run"] = len(checks)
        if not checks:
            result.flags.append(
                "No numeric/date fields extracted; nothing to sanity-check."
            )
        return result


class AcademicLogicStage(Stage):
    """Cross-field academic semantics (scale consistency, marks arithmetic)."""

    name = "academic_logic"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        fields: Dict[str, str] = ctx.extracted.get("fields") or {}
        text = ctx.extracted.get("raw_text") or ""
        if not fields and "ielts" not in text.lower():
            result.skipped = True
            result.flags.append("No extracted fields; academic logic skipped.")
            return result

        doc_type = ctx.declared_type

        # ── grading vocabulary vs document type ──────────────────────────
        if doc_type in ("tenth_marksheet", "twelfth_marksheet"):
            if _to_float(fields.get("gpa")) is not None:
                result.flags.append(
                    "Marksheet reports a GPA-style number where a percentage "
                    "is expected for this board document."
                )
                result.evidence.append(
                    EvidenceItem(
                        kind="grading_vocabulary_mismatch",
                        stage=self.name,
                        polarity=EvidencePolarity.REFUTES,
                        strength=EvidenceStrength.WEAK,
                        confidence=0.6,
                        detail="Board marksheet uses GPA vocabulary.",
                    )
                )
        if doc_type == "high_school_transcript":
            if _to_float(fields.get("percentage")) is not None:
                result.flags.append(
                    "Transcript reports a percentage where a GPA is expected."
                )
                result.evidence.append(
                    EvidenceItem(
                        kind="grading_vocabulary_mismatch",
                        stage=self.name,
                        polarity=EvidencePolarity.REFUTES,
                        strength=EvidenceStrength.WEAK,
                        confidence=0.6,
                        detail="Transcript uses percentage vocabulary.",
                    )
                )

        # ── subject-marks arithmetic (when a table is present) ───────────
        obtained, maximum = _sum_subject_rows(text)
        if obtained is not None and maximum:
            computed = round(obtained / maximum * 100, 2)
            declared = _to_float(fields.get("percentage"))
            if declared is not None:
                delta = abs(computed - declared)
                if delta > 5.0:
                    result.flags.append(
                        f"Subject totals compute to {computed}% but the "
                        f"document declares {declared}%."
                    )
                    result.evidence.append(
                        EvidenceItem(
                            kind="percentage_arithmetic_mismatch",
                            stage=self.name,
                            polarity=EvidencePolarity.REFUTES,
                            strength=EvidenceStrength.MODERATE,
                            confidence=0.9,
                            detail=(
                                f"Marks sum to {computed}% ({obtained}/{maximum}) "
                                f"but the declared percentage is {declared}%."
                            ),
                            payload={
                                "computed": computed,
                                "declared": declared,
                                "obtained": obtained,
                                "maximum": maximum,
                            },
                        )
                    )
                else:
                    result.evidence.append(
                        EvidenceItem(
                            kind="percentage_arithmetic_consistent",
                            stage=self.name,
                            polarity=EvidencePolarity.SUPPORTS,
                            strength=EvidenceStrength.MODERATE,
                            confidence=0.9,
                            detail=(
                                f"Subject totals compute to {computed}%, "
                                f"consistent with the declared {declared}%."
                            ),
                        )
                    )

        # ── IELTS TRF arithmetic (official overall-band rounding) ──────
        # Authoritative check is the IELTS Results Service TRF lookup
        # (registered organisations only); this catches edited bands
        # for free: overall must equal the rounded mean of the skills.
        try:
            from ..ielts_check import check_ielts_trf
            ielts = check_ielts_trf(text)
        except Exception:
            ielts = {"applicable": False, "issues": []}
        if ielts.get("applicable"):
            result.meta["ielts"] = {
                "fields": ielts.get("fields"),
                "computed_overall": ielts.get("computed_overall"),
            }
            for issue in ielts.get("issues") or []:
                strong = issue.get("severity") == "strong"
                result.flags.append(issue["detail"])
                result.evidence.append(
                    EvidenceItem(
                        kind=issue["kind"],
                        stage=self.name,
                        polarity=EvidencePolarity.REFUTES,
                        strength=(EvidenceStrength.STRONG if strong
                                  else EvidenceStrength.WEAK),
                        confidence=0.9 if strong else 0.7,
                        detail=issue["detail"],
                    )
                )
            if not ielts.get("issues") and ielts.get("computed_overall"):
                result.evidence.append(
                    EvidenceItem(
                        kind="ielts_band_arithmetic_consistent",
                        stage=self.name,
                        polarity=EvidencePolarity.SUPPORTS,
                        strength=EvidenceStrength.MODERATE,
                        confidence=0.9,
                        detail=(
                            "IELTS skill bands average to the stated "
                            f"overall {ielts['computed_overall']:.1f} under "
                            "official rounding. Source verification still "
                            "needs the IELTS Results Service TRF lookup."
                        ),
                    )
                )

        result.meta["ran"] = True
        return result


def _sum_subject_rows(text: str) -> Tuple[Optional[int], Optional[int]]:
    """Sum (obtained, maximum) from 'Subject 87 100'-style OCR rows.

    Only rows where 0 < obtained <= maximum <= 200 count, so headers, roll
    numbers and dates never poison the sum. Returns (None, None) when fewer
    than 3 plausible rows exist (i.e. no marks table).
    """
    rows: List[Tuple[int, int]] = []
    for match in _SUBJECT_ROW.finditer(text):
        try:
            obtained = int(match.group(2))
            maximum = int(match.group(3))
        except ValueError:
            continue
        if 0 < obtained <= maximum <= 200 and len(match.group(1).strip()) >= 3:
            rows.append((obtained, maximum))
    if len(rows) < 3:
        return None, None
    return sum(r[0] for r in rows), sum(r[1] for r in rows)