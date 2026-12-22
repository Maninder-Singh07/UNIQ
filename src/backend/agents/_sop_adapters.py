"""
Conversion helpers between wire-format dicts and the SOP module's domain types.

Mirrors the structure of ``src/backend/modules/sop/api/adapters.py`` but keeps
the agents package import-cheap: if the module's adapter import fails (e.g.
the SOP module was deliberately excluded from a slim build), we fall back to
constructing the dataclasses directly from the dict.
"""

from __future__ import annotations

from typing import Any, Dict, List


def _to_student_answers(data: Dict[str, Any]):
    try:
        from ..modules.sop.api.adapters import to_domain_student_profile

        return to_domain_student_profile(data)
    except Exception:
        from ..modules.sop.domain.models import StudentAnswers

        allowed = set(StudentAnswers.field_names())
        return StudentAnswers(**{k: v for k, v in (data or {}).items() if k in allowed})


def _to_university_target(data: Dict[str, Any] | None):
    if data is None:
        return None
    try:
        from ..modules.sop.api.adapters import to_domain_university_target

        return to_domain_university_target(data)
    except Exception:
        from ..modules.sop.domain.models import UniversityTarget

        if not data:
            return None
        allowed = set(_target_fields())
        return UniversityTarget(**{k: v for k, v in data.items() if k in allowed})


def _to_university_insights(data: Dict[str, Any]):
    try:
        from ..modules.sop.api.adapters import to_domain_insights

        return to_domain_insights(data)
    except Exception:
        from ..modules.sop.domain.models import UniversityInsights

        allowed = set(getattr(UniversityInsights, "__dataclass_fields__", {}).keys())
        clean = {k: v for k, v in (data or {}).items() if k in allowed}
        # Never trust caller-supplied verification claims, and never let
        # malformed types (str word limit, non-list signals) reach the
        # service where they would crash word-target arithmetic.
        for key in ("values_and_mission", "admission_criteria",
                    "notable_programs_or_faculty"):
            v = clean.get(key)
            clean[key] = [str(x)[:300] for x in v[:10]] if isinstance(v, list) else []
        limit = clean.get("detected_word_limit")
        clean["detected_word_limit"] = (
            limit if isinstance(limit, int) and not isinstance(limit, bool)
            and 100 <= limit <= 5000 else None)
        clean.update(verified_entities=[], used_live_research=False,
                     source_urls=[], research_status="client_supplied",
                     research_notes="Client-supplied insights; not independently verified.")
        return UniversityInsights(**clean)


def _to_generation_options(payload: Dict[str, Any]):
    from ..modules.sop.services.sop_service import GenerationOptions

    return GenerationOptions(
        research=payload.get("research"),
        allow_ai=bool(payload.get("allow_ai", True)),
        faculty_enrichment=bool(payload.get("faculty_enrichment", False)),
        writing_sample=payload.get("writing_sample"),
    )


def _target_fields() -> List[str]:
    from ..modules.sop.domain.models import UniversityTarget

    return list(getattr(UniversityTarget, "__dataclass_fields__", {}).keys())


def _field_to_dict(field) -> Dict[str, Any]:
    """Best-effort dict view of a field definition object."""
    out: Dict[str, Any] = {}
    for attr in ("key", "label", "type", "required", "help", "options"):
        if hasattr(field, attr):
            out[attr] = getattr(field, attr)
    return out


def _completeness_to_dict(report) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for attr in (
        "complete",
        "missing_required",
        "missing_optional",
        "next_questions",
        "percent",
        "summary",
    ):
        if hasattr(report, attr):
            out[attr] = getattr(report, attr)
    return out


def _outcome_to_dict(outcome) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "disclaimer": getattr(outcome, "disclaimer", None),
        "word_target": getattr(outcome, "word_target", None),
        "model": getattr(outcome, "model", None),
        "warnings": list(getattr(outcome, "warnings", []) or []),
        "faculty_fit": getattr(outcome, "faculty_fit", None),
        "voice_profile": getattr(outcome, "voice_profile", None),
        "voice_match": getattr(outcome, "voice_match", None),
        "ai_policy": getattr(outcome, "ai_policy", None),
    }
    draft = getattr(outcome, "draft", None)
    if draft is not None:
        out["draft"] = {
            "sop_text": getattr(draft, "sop_text", ""),
            "key_points": list(getattr(draft, "key_points", []) or []),
            "word_count": getattr(draft, "word_count", None),
            "generated_with_ai": getattr(draft, "generated_with_ai", None),
            "change_note": getattr(draft, "change_note", None),
        }
    quality = getattr(outcome, "quality", None)
    if quality is not None and hasattr(quality, "__dict__"):
        out["quality"] = dict(quality.__dict__)
    completeness = getattr(outcome, "completeness", None)
    if completeness is not None:
        out["completeness"] = _completeness_to_dict(completeness)
    return out
