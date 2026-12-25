"""
Wire-format (Pydantic) <-> domain (stdlib dataclass) conversion.

This is the only place that touches both worlds. Everything above here
(schema validation, FastAPI) and everything below (service calls, business
logic) stays in its own type system.

The naming convention: `to_domain_*` converts a Pydantic DTO into a domain
object; `to_schema_*` does the reverse. `to_domain_student_profile` is
the core mapping: it walks every field the schema knows about and passes
it through the domain's `_clean_optional()` so whitespace-only strings
become `None` instead of silently injecting garbage into the SOP.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..domain.models import (
    SOPDraft,
    StudentAnswers,
    UniversityInsights,
    UniversityTarget as DomainUniversityTarget,
)
from ..services.completeness import CompletenessReport as DomainCompletenessReport
from ..services.quality import QualityReport as DomainQualityReport


# ── Inbound: schema -> domain ────────────────────────────────────────────


def to_domain_student_profile(profile) -> StudentAnswers:
    """Convert a Pydantic DTO *or a plain dict* into the domain dataclass.

    The agents layer passes wire dicts; attribute access on a dict used to
    crash here and the fallback then crashed again on an unknown kwarg.
    """
    if isinstance(profile, StudentAnswers):
        return profile
    data = profile if isinstance(profile, dict) else vars(profile)
    allowed = set(StudentAnswers.field_names())
    return StudentAnswers(**{k: v for k, v in (data or {}).items() if k in allowed})


def to_domain_university_target(target) -> DomainUniversityTarget:
    """Convert a Pydantic DTO *or a plain dict* into the domain dataclass."""
    if isinstance(target, DomainUniversityTarget):
        return target
    data = target if isinstance(target, dict) else vars(target)
    allowed = {"university_name", "course_name", "country", "degree_level",
               "target_word_count", "specific_prompt"}
    clean = {k: v for k, v in (data or {}).items() if k in allowed}
    clean.setdefault("university_name", "")
    clean.setdefault("course_name", "")
    return DomainUniversityTarget(**clean)


def to_domain_insights(raw: Optional[Dict[str, Any]]) -> Optional[UniversityInsights]:
    """Convert a raw insights dict (from the wire) into a domain object.

    Accepts the output of `UniversityInsights.to_dict()` or any dict with
    the same keys. Unknown keys are silently ignored so the schema can evolve
    without breaking callers.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raw = vars(raw)
    def _str_list(v):
        return [str(x)[:300] for x in v[:10]] if isinstance(v, list) else []
    limit = raw.get("detected_word_limit")
    # Client-supplied insights are UNTRUSTED: a caller must not be able to
    # spoof verified_entities (fact-check allow-list), live-research status,
    # or source URLs. Only the descriptive signals are kept, clearly labelled.
    return UniversityInsights(
        values_and_mission=_str_list(raw.get("values_and_mission")),
        admission_criteria=_str_list(raw.get("admission_criteria")),
        notable_programs_or_faculty=_str_list(raw.get("notable_programs_or_faculty")),
        source_urls=[],
        research_notes="Client-supplied insights; not independently verified.",
        used_live_research=False,
        detected_word_limit=limit if isinstance(limit, int) and 100 <= limit <= 5000 else None,
        research_status="client_supplied",
        verified_entities=[],
    )


def to_domain_generation_options(
    options: Optional["GenerationOptions"],
) -> "GenerationOptions":  # noqa: F821 -- it's the service-layer type
    """Convert Pydantic GenerationOptions to the service-layer dataclass."""
    from ..services.sop_service import GenerationOptions as ServiceGenOptions

    if options is None:
        return ServiceGenOptions()
    data = options if isinstance(options, dict) else vars(options)
    return ServiceGenOptions(
        research=data.get("research"),
        allow_ai=data.get("allow_ai", True),
        faculty_enrichment=bool(data.get("faculty_enrichment", False)),
        writing_sample=data.get("writing_sample"),
        tone=data.get("tone"),
        outline_sections=data.get("outline_sections"),
    )


# ── Outbound: domain -> schema ───────────────────────────────────────────


def to_schema_generate_response(outcome: "SOPOutcome") -> "GenerateResponse":  # noqa: F821
    """Convert a service-layer SOPOutcome into the wire response."""
    from .schemas import (
        CompletenessReport,
        GenerateResponse,
        QualityReport,
    )

    quality = QualityReport(**outcome.quality.to_dict())

    completeness = None
    if outcome.completeness is not None:
        completeness = CompletenessReport(**outcome.completeness.to_dict())

    return GenerateResponse(
        sop_text=outcome.draft.sop_text,
        key_points=outcome.draft.key_points,
        word_count=outcome.draft.word_count,
        paragraph_count=outcome.draft.paragraph_count,
        generated_with_ai=outcome.draft.generated_with_ai,
        disclaimer=outcome.disclaimer,
        quality=quality,
        completeness=completeness,
        word_target=outcome.word_target,
        model=outcome.model,
        provider=getattr(outcome, 'provider', None),
        warnings=outcome.warnings,
        research_status=outcome.research_status,
        change_note=outcome.draft.change_note,
        blueprint=outcome.blueprint.to_dict() if outcome.blueprint else None,
        critic=(outcome.critic_report.to_dict()
                if outcome.critic_report is not None else None),
        fact_check=(outcome.fact_check.to_dict()
                    if outcome.fact_check is not None else None),
        evidence_ledger=getattr(outcome, "evidence_ledger", None),
        saved_version=outcome.saved_version,
        faculty_fit=getattr(outcome, "faculty_fit", None),
        voice_profile=getattr(outcome, "voice_profile", None),
        voice_match=getattr(outcome, "voice_match", None),
        ai_policy=getattr(outcome, "ai_policy", None),
        debug_diagnostics=outcome.debug_diagnostics,
    )


def to_schema_completeness(report: DomainCompletenessReport) -> "CompletenessReport":
    """Convert a domain CompletenessReport into the schema DTO."""
    from .schemas import CompletenessReport

    return CompletenessReport(**report.to_dict())


def to_schema_fields(fields: List[Dict[str, Any]]) -> List["FieldDefinition"]:
    """Convert field-spec dicts (from list_fields()) into Pydantic models."""
    from .schemas import FieldDefinition

    return [FieldDefinition(**f) for f in fields]
