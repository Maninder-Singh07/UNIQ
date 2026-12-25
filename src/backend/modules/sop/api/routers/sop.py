"""
SOP endpoints (embedded module).

This router is mounted by the University Agent's FastAPI app under the prefix
``/api/v1/sop`` (see ``src/backend/api/routes.py``). The route paths below are
therefore RELATIVE and resolve to:

    GET  /health        -> /api/v1/sop/health        (liveness + capability flags)
    GET  /fields        -> /api/v1/sop/fields        (field registry, dynamic UI)
    POST /requirements  -> /api/v1/sop/requirements  (what's still missing?)
    POST /generate      -> /api/v1/sop/generate      (produce a full SOP draft)
    POST /revise        -> /api/v1/sop/revise        (apply feedback to a draft)

Every mutating endpoint is a **sync** function. FastAPI runs it in a thread
pool, which matches the workload: a handful of long blocking calls (LLM
requests, web scraping) rather than many short async operations.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response

from ..adapters import (
    to_domain_generation_options,
    to_domain_insights,
    to_domain_student_profile,
    to_domain_university_target,
    to_schema_completeness,
    to_schema_fields,
    to_schema_generate_response,
)
from ..dependencies import get_app_settings, get_sop_service, verify_api_key
from ..schemas import (
    ErrorResponse,
    FieldDefinition,
    GenerateRequest,
    GenerateResponse,
    HealthResponse,
    RequirementsRequest,
    ReviseRequest,
    CompletenessReport,
    InterviewStartRequest,
    InterviewFollowUpRequest,
    EvidenceRequest,
    CritiqueRequest,
    FactCheckRequest,
    VersionListItem,
    VersionContent,
)
from ...config.settings import Settings
from ...services.sop_service import SOPService
from .....core.beta_gate import (
    require_document_sop_gate,
    require_sop_demo_or_real_gate,
    sop_demo_mode,
)
from ...services.rules import clamp_demo_word_target, missing_substance_fields

router = APIRouter(
    tags=["SOP"],
    dependencies=[Depends(verify_api_key)],
)

# Standard error responses documented in OpenAPI
_422 = {"model": ErrorResponse, "description": "Validation error"}
_401 = {"model": ErrorResponse, "description": "Missing or invalid API key"}


# ── Anonymised demo mode ─────────────────────────────────────────────────
# Real gate closed + demo gate on (the public-beta default): interview,
# requirements, generate and revise run ONLY anonymised. Identity is
# stripped here at the edge and again in the service; version saving is
# disabled in the service; responses are no-store. Evidence, critique,
# fact-check and saved-version routes stay on the real gate only.

def _apply_demo(response: Response, demo: bool) -> None:
    if demo:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"


def _strip_identity(answers) -> None:
    if answers is not None:
        answers.full_name = None


def _prepare_options(raw_options, demo: bool):
    options = to_domain_generation_options(raw_options)
    options.anonymised_demo = demo
    if demo:
        options.writing_sample = None
    return options


def _clamp_demo_target(target, demo: bool) -> None:
    if demo and target is not None:
        target.target_word_count = clamp_demo_word_target(
            target.target_word_count)


# ── Health ───────────────────────────────────────────────────────────────


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health(settings: Settings = Depends(get_app_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        ai_enabled=settings.ai_enabled,
        research_enabled=settings.research_enabled,
        environment=settings.environment,
    )


# ── Field registry ───────────────────────────────────────────────────────


@router.get(
    "/fields",
    response_model=list[FieldDefinition],
    summary="List all questionnaire fields",
    description=(
        "Returns the full field registry so the frontend can render a dynamic "
        "form. The order matches the recommended interview flow."
    ),
)
def list_fields() -> list[FieldDefinition]:
    from ...services.completeness import list_fields as get_fields

    return to_schema_fields(get_fields())


# ── Requirements check ──────────────────────────────────────────────────


@router.post(
    "/requirements",
    dependencies=[Depends(require_sop_demo_or_real_gate)],
    response_model=CompletenessReport,
    summary="Check what information is still missing",
    description=(
        "Evaluates the student's profile against the field registry and "
        "returns a completeness report with the next questions to ask. "
        "The `next_questions` array is ordered by importance so the frontend "
        "can present them one at a time."
    ),
    responses={401: _401, 422: _422},
)
def check_requirements(
    body: RequirementsRequest,
    response: Response,
    service: SOPService = Depends(get_sop_service),
) -> CompletenessReport:
    demo = sop_demo_mode()
    _apply_demo(response, demo)
    if demo:
        _strip_identity(body.answers)
        _clamp_demo_target(body.target, demo)
    answers = to_domain_student_profile(body.answers)
    target = (
        to_domain_university_target(body.target) if body.target else None
    )
    report = service.check_completeness(
        answers,
        target,
        include_optional_questions=body.include_optional_questions,
    )
    return to_schema_completeness(report)


# ── Generate ─────────────────────────────────────────────────────────────


@router.post(
    "/generate",
    dependencies=[Depends(require_sop_demo_or_real_gate)],
    response_model=GenerateResponse,
    summary="Generate a complete SOP",
    description=(
        "Produces a full SOP draft. The service runs research (unless skipped "
        "or pre-supplied), then attempts AI generation, falling back to a "
        "template engine if the LLM is unavailable or fails. The response "
        "includes a quality report, completeness report, and any warnings."
    ),
    responses={401: _401, 422: _422},
)
def generate_sop(
    body: GenerateRequest,
    response: Response,
    service: SOPService = Depends(get_sop_service),
) -> GenerateResponse:
    demo = sop_demo_mode()
    _apply_demo(response, demo)
    if demo:
        _strip_identity(body.answers)
        _clamp_demo_target(body.target, demo)
    target = to_domain_university_target(body.target)
    answers = to_domain_student_profile(body.answers)
    options = _prepare_options(body.options, demo)
    insights = to_domain_insights(body.insights)
    if demo:
        missing = missing_substance_fields(answers)
        if missing:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Add more substance before generating. These "
                        "answers need at least 40 characters of real "
                        "detail: " + ", ".join(missing)),
                    "missing_substance_fields": missing,
                },
            )

    try:
        outcome = service.generate(
            target=target,
            answers=answers,
            options=options,
            insights=insights,
        )
    except HTTPException:
        raise
    except Exception:
        # Never 500 the student: retry once with every external dependency
        # off (no live research, no faculty lookup, no LLM) so the template
        # draft still ships. A second failure is a real bug and propagates.
        options.research = False
        options.faculty_enrichment = False
        options.allow_ai = False
        outcome = service.generate(
            target=target,
            answers=answers,
            options=options,
            insights=None,
        )
        outcome.warnings.append(
            "Live enrichment was unavailable; this draft was generated "
            "from your answers only.")

    return to_schema_generate_response(outcome)


# ── Revise ───────────────────────────────────────────────────────────────


@router.post(
    "/revise",
    dependencies=[Depends(require_sop_demo_or_real_gate)],
    response_model=GenerateResponse,
    summary="Revise an existing SOP with student feedback",
    description=(
        "Applies natural-language feedback to an existing draft. No research "
        "is performed. The response includes the revised SOP, a quality report, "
        "and a `change_note` summarising what was modified."
    ),
    responses={401: _401, 422: _422},
)
def revise_sop(
    body: ReviseRequest,
    response: Response,
    service: SOPService = Depends(get_sop_service),
) -> GenerateResponse:
    demo = sop_demo_mode()
    _apply_demo(response, demo)
    if demo:
        body.student_name = None
        _strip_identity(body.answers)
        _clamp_demo_target(body.target, demo)
    target = (
        to_domain_university_target(body.target) if body.target else None
    )
    options = _prepare_options(body.options, demo)
    answers = (
        to_domain_student_profile(body.answers) if body.answers else None
    )

    outcome = service.revise(
        sop_text=body.sop_text,
        key_points=body.key_points,
        feedback=body.feedback,
        target=target,
        options=options,
        student_name=body.student_name,
        answers=answers,
    )

    return to_schema_generate_response(outcome)


# ── Agent-2 intelligence endpoints ──────────────────────────────────────


@router.post(
    "/interview/start",
    dependencies=[Depends(require_sop_demo_or_real_gate)],
    summary="Start an adaptive SOP interview",
    description=(
        "Returns what is already known about the student (from Agent 1's "
        "profile), the specific gaps worth asking, and the right UI component "
        "for each question. Deterministic; no AI call."
    ),
    responses={401: _401, 422: _422},
)
def interview_start(
    body: InterviewStartRequest,
    response: Response,
    service: SOPService = Depends(get_sop_service),
) -> dict:
    demo = sop_demo_mode()
    _apply_demo(response, demo)
    if demo:
        _strip_identity(body.answers)
        _clamp_demo_target(body.target, demo)
    answers = to_domain_student_profile(body.answers)
    target = to_domain_university_target(body.target) if body.target else None
    return service.plan_interview(answers, target, body.include_optional)


@router.post(
    "/interview/followup",
    dependencies=[Depends(require_sop_demo_or_real_gate)],
    summary="Get an adaptive follow-up for an answer",
    description=(
        "Analyzes one answer and returns a targeted follow-up question, or "
        "null when the answer already has enough structure."
    ),
    responses={401: _401, 422: _422},
)
def interview_followup(
    body: InterviewFollowUpRequest,
    response: Response,
    service: SOPService = Depends(get_sop_service),
) -> dict:
    demo = sop_demo_mode()
    _apply_demo(response, demo)
    if demo:
        _strip_identity(body.answers)
        if body.key == "full_name":
            # Anonymised demo never collects or echoes a name.
            return {"follow_up": None}
    answers = to_domain_student_profile(body.answers)
    follow_up = service.suggest_followup(body.key, body.answer, answers)
    return {"follow_up": follow_up}


@router.post(
    "/evidence",
    dependencies=[Depends(require_document_sop_gate)],
    summary="Extract structured evidence from the profile",
    description=(
        "Converts free-text answers into experience -> problem -> action -> "
        "result entries. The 'Build Your Story' review step renders this so "
        "the student can correct the interpretation before generation."
    ),
    responses={401: _401, 422: _422},
)
def evidence_endpoint(
    body: EvidenceRequest,
    service: SOPService = Depends(get_sop_service),
) -> dict:
    return service.extract_evidence(to_domain_student_profile(body.answers))


@router.post(
    "/critique",
    dependencies=[Depends(require_document_sop_gate)],
    summary="Score a draft across quality dimensions",
    description=(
        "Deterministic 8-dimension critique with an overall internal quality "
        "indicator (/100). This is a draft-quality score, never an admission "
        "probability."
    ),
    responses={401: _401, 422: _422},
)
def critique_endpoint(
    body: CritiqueRequest,
    service: SOPService = Depends(get_sop_service),
) -> dict:
    answers = (
        to_domain_student_profile(body.answers) if body.answers else None
    )
    return service.critique(
        body.sop_text, to_domain_university_target(body.target), answers
    )


@router.post(
    "/factcheck",
    dependencies=[Depends(require_document_sop_gate)],
    summary="Cross-check a draft against supplied facts",
    description=(
        "Flags years/numbers/entities in the draft that were never provided by "
        "the student, plus grade contradictions. Advisory, never blocking."
    ),
    responses={401: _401, 422: _422},
)
def factcheck_endpoint(
    body: FactCheckRequest,
    service: SOPService = Depends(get_sop_service),
) -> dict:
    return service.check_facts(
        body.sop_text,
        to_domain_student_profile(body.answers),
        to_domain_university_target(body.target),
    )


@router.get(
    "/versions",
    response_model=list[VersionListItem],
    summary="List saved SOP versions for a student+target",
    dependencies=[Depends(require_document_sop_gate)],
    responses={401: _401, 422: _422},
)
def list_versions(
    student_name: str,
    university_name: str,
    course_name: str,
    service: SOPService = Depends(get_sop_service),
) -> list[VersionListItem]:
    return [
        VersionListItem(**v)
        for v in service.list_versions(student_name, university_name, course_name)
    ]


@router.get(
    "/versions/{version_id}",
    response_model=VersionContent,
    summary="Fetch one saved version (restore)",
    dependencies=[Depends(require_document_sop_gate)],
    responses={401: _401, 422: _422},
)
def get_version(
    version_id: int,
    student_name: str,
    university_name: str,
    course_name: str,
    service: SOPService = Depends(get_sop_service),
) -> VersionContent:
    data = service.get_version(
        student_name, university_name, course_name, version_id
    )
    if data is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Version not found.")
    return VersionContent(**data)
