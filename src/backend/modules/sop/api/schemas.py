"""
Pydantic v2 request/response schemas.

These are the wire contract between the University Agent's Next.js frontend
and this embedded SOP module. Field names and types here are what the
frontend codes against. Domain-layer models are a separate concern -- the
adapter module maps between the two.

Design notes:
  - Every field that maps to a stdlib `Optional[str]` in `domain/models.py`
    is `Optional[str] = None` here. The adapter calls the domain's
    `_clean_optional()` so the DTO layer stays declarative and the cleaning
    logic lives in exactly one place.
  - `model_config` uses `populate_by_name` so either `university_name` or
    `universityName` works on input. Outputs serialize by field name
    (snake_case); the Next.js frontend uses snake_case types to match.
"""

from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ── Student profile ──────────────────────────────────────────────────────


class StudentProfile(BaseModel):
    """
    The student's background, as collected by the University Agent during its
    university-search flow. Not every field will be present on the first call --
    the `/requirements` endpoint tells the caller what is still missing.

    Every field is optional so that partial profiles can be submitted and
    incrementally filled.
    """

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True,
                              extra="forbid")

    full_name: Optional[str] = Field(default=None, max_length=4000)
    current_education: Optional[str] = Field(default=None, max_length=4000)
    academic_achievements: Optional[str] = Field(default=None, max_length=4000)
    why_this_field: Optional[str] = Field(default=None, max_length=4000)
    why_this_university: Optional[str] = Field(default=None, max_length=4000)
    work_experience: Optional[str] = Field(default=None, max_length=4000)
    research_or_projects: Optional[str] = Field(default=None, max_length=4000)
    extracurriculars: Optional[str] = Field(default=None, max_length=4000)
    knowledge_gap: Optional[str] = Field(default=None, max_length=4000)
    gap_explanation: Optional[str] = Field(default=None, max_length=4000)
    contribution: Optional[str] = Field(default=None, max_length=4000)
    challenges_overcome: Optional[str] = Field(default=None, max_length=4000)
    unique_strengths: Optional[str] = Field(default=None, max_length=4000)
    career_goals_short_term: Optional[str] = Field(default=None, max_length=4000)
    career_goals_long_term: Optional[str] = Field(default=None, max_length=4000)
    anything_else: Optional[str] = Field(default=None, max_length=4000)


# ── University target ────────────────────────────────────────────────────


class UniversityTarget(BaseModel):
    """Which university and course the SOP is for."""

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True,
                              extra="forbid")

    university_name: str = Field(..., min_length=1, max_length=200)
    course_name: str = Field(..., min_length=1, max_length=200)
    country: Optional[str] = Field(default=None, max_length=200)
    degree_level: Optional[str] = Field(default=None, max_length=200)
    target_word_count: Optional[int] = Field(default=None, ge=100, le=5000)
    specific_prompt: Optional[str] = Field(default=None, max_length=2000)


# ── Generation options ───────────────────────────────────────────────────


class GenerationOptions(BaseModel):
    """Per-request overrides. Omit to use server defaults."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    research: Optional[bool] = Field(
        default=None,
        description="true=enable, false=disable, null=use server default.",
    )
    allow_ai: bool = Field(
        default=True,
        description="Set false to skip the LLM and return the template draft directly.",
    )
    faculty_enrichment: bool = Field(
        default=False,
        description="Opt-in: look up verified recent faculty papers "
        "(OpenAlex/Semantic Scholar, free) to ground program fit.",
    )
    tone: Optional[str] = Field(
        default=None, max_length=40,
        description="Student-chosen tone: Neutral, Confident or "
        "Research-focused. Voice only; never licenses new facts.",
    )
    outline_sections: Optional[List[str]] = Field(
        default=None, max_length=6,
        description="Student-approved outline section ids in order "
        "(hook, academic, proof, bridge, fit, career).",
    )
    writing_sample: Optional[str] = Field(
        default=None, max_length=12000,
        description="Student's OWN writing (200+ words) for voice "
        "matching. Aggregated into style targets only; never stored "
        "or sent to the LLM raw.",
    )

    @field_validator("tone")
    @classmethod
    def _tone_allowlist(cls, v):
        allowed = {"Neutral", "Confident", "Research-focused"}
        return v if v in allowed else None

    @field_validator("outline_sections")
    @classmethod
    def _outline_allowlist(cls, v):
        if not v:
            return None
        allowed = ["hook", "academic", "proof", "bridge", "fit", "career"]
        seen = [x for x in allowed if x in v]
        return seen or None


# ── Request bodies ───────────────────────────────────────────────────────


class GenerateRequest(BaseModel):
    """POST /api/v1/sop/generate"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    target: UniversityTarget
    answers: StudentProfile
    options: Optional[GenerationOptions] = None
    # Pre-researched insights from the University Agent. When supplied the
    # SOP Agent skips its own research call, saving 5-10 seconds.
    insights: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "UniversityInsights dict from a prior /requirements call or from the "
            "University Agent's own research pipeline. Pass to skip live research."
        ),
    )


class ReviseRequest(BaseModel):
    """POST /api/v1/sop/revise"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    sop_text: str = Field(..., min_length=1, max_length=60000,
                          description="The existing SOP to revise.")
    key_points: List[Annotated[str, Field(max_length=1000)]] = Field(
        default_factory=list, max_length=50)
    feedback: str = Field(
        ..., min_length=1, max_length=2000, description="Student's revision instructions."
    )
    target: Optional[UniversityTarget] = None
    options: Optional[GenerationOptions] = None
    student_name: Optional[str] = Field(
        default=None, max_length=200,
        description="Used only to key the SOP version history; never written into the draft.",
    )
    answers: Optional[StudentProfile] = Field(
        default=None,
        description=(
            "The student's profile answers. When supplied, the revised draft is "
            "fact-checked against them so a revision can never silently introduce "
            "contradictions."
        ),
    )


class RequirementsRequest(BaseModel):
    """POST /api/v1/sop/requirements"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    answers: StudentProfile
    target: Optional[UniversityTarget] = None
    include_optional_questions: bool = Field(
        default=False,
        description="Include optional questions in next_questions (for 'want to add more?' step).",
    )


# ── Response bodies ──────────────────────────────────────────────────────


class QualityReport(BaseModel):
    word_count: int
    paragraph_count: int
    cliches: List[str] = Field(default_factory=list)
    cliche_count: int = 0
    placeholder_count: int = 0
    target_word_count: Optional[int] = None
    within_target: Optional[bool] = None
    delta_words: Optional[int] = None
    length_verdict: str = ""


class CompletenessReport(BaseModel):
    can_generate: bool
    is_ready: bool
    readiness_score: int
    readiness_label: str
    blocking_reasons: List[str] = Field(default_factory=list)
    missing_required: List[str] = Field(default_factory=list)
    missing_recommended: List[str] = Field(default_factory=list)
    missing_optional: List[str] = Field(default_factory=list)
    weak_fields: List[str] = Field(default_factory=list)
    provided_fields: List[str] = Field(default_factory=list)
    next_questions: List[Dict[str, Any]] = Field(default_factory=list)


class FieldDefinition(BaseModel):
    key: str
    label: str
    question: str
    importance: str
    category: str
    help_text: str = ""
    example: str = ""
    multiline: bool = True


class GenerateResponse(BaseModel):
    """Successful response from /generate or /revise."""

    sop_text: str
    key_points: List[str] = Field(default_factory=list)
    word_count: int
    paragraph_count: int
    generated_with_ai: bool
    disclaimer: str
    quality: QualityReport
    completeness: Optional[CompletenessReport] = None
    word_target: Optional[int] = None
    model: Optional[str] = None
    provider: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    # Structured research verification state for clean UI rendering
    # (verified|partial|unavailable|failed|timeout|no_results|disabled|skipped|
    # not_run). Students never see raw failure reasons; the UI maps this to a
    # calm status message.
    research_status: str = "not_run"
    # revision-only
    change_note: Optional[str] = None
    # Agent-2 intelligence layer (generate + revise; all optional/additive):
    blueprint: Optional[Dict[str, Any]] = None
    critic: Optional[Dict[str, Any]] = None
    fact_check: Optional[Dict[str, Any]] = None
    # Evidence ledger: every draft sentence traced to a student answer,
    # the chosen target, or a verified programme-page entity. Unsupported
    # material claims are flagged; `passed` is the grounding gate.
    evidence_ledger: Optional[Dict[str, Any]] = None
    saved_version: Optional[Dict[str, Any]] = None
    faculty_fit: Optional[Dict[str, Any]] = None
    voice_profile: Optional[Dict[str, Any]] = None
    voice_match: Optional[Dict[str, Any]] = None
    ai_policy: Optional[Dict[str, Any]] = None
    # Developer diagnostics -- populated only when the backend runs with
    # debug=True. Never present in normal student traffic.
    debug_diagnostics: Optional[Dict[str, Any]] = None


# ── Agent-2 intelligence endpoints ──────────────────────────────────────


class InterviewStartRequest(BaseModel):
    """POST /api/v1/sop/interview/start"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    answers: StudentProfile
    target: Optional[UniversityTarget] = None
    include_optional: bool = False


class InterviewFollowUpRequest(BaseModel):
    """POST /api/v1/sop/interview/followup"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    answers: StudentProfile
    key: str = Field(..., min_length=1, max_length=100)
    answer: str = Field(..., min_length=1, max_length=4000)


class EvidenceRequest(BaseModel):
    """POST /api/v1/sop/evidence"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    answers: StudentProfile


class CritiqueRequest(BaseModel):
    """POST /api/v1/sop/critique"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    sop_text: str = Field(..., min_length=1, max_length=60000)
    target: UniversityTarget
    answers: Optional[StudentProfile] = None


class FactCheckRequest(BaseModel):
    """POST /api/v1/sop/factcheck"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    sop_text: str = Field(..., min_length=1, max_length=60000)
    answers: StudentProfile
    target: UniversityTarget


class VersionListItem(BaseModel):
    version_id: int
    timestamp: str
    instruction: Optional[str] = None
    overall_score: Optional[int] = None
    generated_with_ai: bool = False
    word_count: int = 0


class VersionContent(BaseModel):
    version_id: int
    sop_text: str
    key_points: List[str] = Field(default_factory=list)
    word_count: int = 0
    timestamp: str


class HealthResponse(BaseModel):
    status: str
    ai_enabled: bool
    research_enabled: bool
    environment: str


# ── Error envelope ───────────────────────────────────────────────────────


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Optional[List[Dict[str, Any]]] = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
    request_id: Optional[str] = None
