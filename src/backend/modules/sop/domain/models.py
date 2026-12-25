"""
Core domain objects for SOP generation.

Deliberately implemented with **stdlib dataclasses only** -- no Pydantic, no
FastAPI, no Streamlit. This is the same "framework-agnostic core" principle the
original project had, carried forward and enforced harder:

    domain/  + services/   -> plain Python, importable and testable anywhere
    api/                   -> Pydantic DTOs + FastAPI, the only web-aware layer

Why it matters for this repo specifically: the SOP business rules (template
generation, rule-based revision, completeness detection) are the valuable,
hard-won part. Keeping them free of framework types means they can be unit
tested with zero installed dependencies, embedded in a worker/CLI later, or
ported without dragging a web stack along.

Conversion between these objects and the wire format lives in
`api/schemas.py` + `api/adapters.py`, never here.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields as dataclass_fields
from typing import Any, Dict, List, Optional


@dataclass
class UniversityTarget:
    """Which university/course the SOP is being written for."""

    university_name: str
    course_name: str
    country: Optional[str] = None
    degree_level: Optional[str] = None
    target_word_count: Optional[int] = None
    specific_prompt: Optional[str] = None

    def __post_init__(self) -> None:
        self.university_name = (self.university_name or "").strip()
        self.course_name = (self.course_name or "").strip()
        self.country = _clean_optional(self.country)
        self.degree_level = _clean_optional(self.degree_level)
        self.specific_prompt = _clean_optional(self.specific_prompt)
        if self.target_word_count is not None and self.target_word_count <= 0:
            self.target_word_count = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "university_name": self.university_name,
            "course_name": self.course_name,
            "country": self.country,
            "degree_level": self.degree_level,
            "target_word_count": self.target_word_count,
            "specific_prompt": self.specific_prompt,
        }


@dataclass
class StudentAnswers:
    """
    The student's own background, as gathered by whichever frontend owns the
    questionnaire.

    Every field is optional by design. The SOP engine must never fabricate a
    fact the student didn't give, so a blank field becomes either a graceful
    omission or an explicit `[bracketed placeholder]` -- never an invention.
    `services/completeness.py` is what turns "these are blank" into "ask the
    student for these specific things".
    """

    # Identity
    full_name: Optional[str] = None

    # Academic background
    current_education: Optional[str] = None
    academic_achievements: Optional[str] = None

    # Motivation
    why_this_field: Optional[str] = None
    why_this_university: Optional[str] = None

    # Experience
    work_experience: Optional[str] = None
    research_or_projects: Optional[str] = None
    extracurriculars: Optional[str] = None

    # Why a master's, why now: the specific knowledge gap the program fills
    knowledge_gap: Optional[str] = None
    # Honest, brief explanation of a visible gap/backlog/grade dip (optional)
    gap_explanation: Optional[str] = None
    # What the student will contribute to the cohort/community
    contribution: Optional[str] = None

    # Narrative / growth
    challenges_overcome: Optional[str] = None
    unique_strengths: Optional[str] = None

    # Goals
    career_goals_short_term: Optional[str] = None
    career_goals_long_term: Optional[str] = None

    # Free-form
    anything_else: Optional[str] = None

    def __post_init__(self) -> None:
        for f in dataclass_fields(self):
            setattr(self, f.name, _clean_optional(getattr(self, f.name)))

    @classmethod
    def field_names(cls) -> List[str]:
        return [f.name for f in dataclass_fields(cls)]

    def get(self, key: str) -> Optional[str]:
        return getattr(self, key, None)

    def is_blank(self, key: str) -> bool:
        value = self.get(key)
        return value is None or not str(value).strip()

    def filled_keys(self) -> List[str]:
        return [k for k in self.field_names() if not self.is_blank(k)]

    def to_dict(self) -> Dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in dataclass_fields(self)}


@dataclass
class UniversityInsights:
    """What live research (if any) learned about how this university evaluates.

    `research_status` is the structured state the UI keys off -- students see a
    clean verification tag, never the raw failure reason (that stays in logs).
    `verified_entities` are proper-noun phrases observed on fetched official
    pages, used by fact-checking as an external allow-list so real labs,
    centers, and program names aren't flagged as inventions.
    """

    values_and_mission: List[str] = field(default_factory=list)
    admission_criteria: List[str] = field(default_factory=list)
    notable_programs_or_faculty: List[str] = field(default_factory=list)
    source_urls: List[str] = field(default_factory=list)
    research_notes: str = ""          # internal diagnostics only; never sent to students
    used_live_research: bool = False
    detected_word_limit: Optional[int] = None
    research_status: str = "not_run"  # verified|partial|unavailable|failed|timeout|no_results|disabled|skipped|not_run
    verified_entities: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "values_and_mission": list(self.values_and_mission),
            "admission_criteria": list(self.admission_criteria),
            "notable_programs_or_faculty": list(self.notable_programs_or_faculty),
            "source_urls": list(self.source_urls),
            "research_notes": self.research_notes,
            "used_live_research": self.used_live_research,
            "detected_word_limit": self.detected_word_limit,
            "research_status": self.research_status,
            "verified_entities": list(self.verified_entities),
        }


@dataclass
class SOPDraft:
    """
    The generated SOP itself, plus the metadata a caller needs to be honest
    with the student about how it was produced.

    `generated_with_ai=False` + `ai_error=None` means AI was never configured
    (template mode by design). `generated_with_ai=False` + `ai_error="..."`
    means AI was attempted and failed -- surface that, don't hide it.
    """

    sop_text: str
    key_points: List[str] = field(default_factory=list)
    generated_with_ai: bool = False
    provider: Optional[str] = None
    model: Optional[str] = None
    ai_error: Optional[str] = None
    change_note: Optional[str] = None

    @property
    def word_count(self) -> int:
        return len(self.sop_text.split())

    @property
    def paragraph_count(self) -> int:
        return len([p for p in self.sop_text.split("\n\n") if p.strip()])


def _clean_optional(value: Any) -> Optional[str]:
    """
    Normalizes any incoming scalar to a trimmed string, or None if empty.

    This is the single guard that replaces the original Streamlit-era `_s()`
    helper and the repeated `(x or "").strip() or None` pattern. Non-string
    scalars (e.g. a CGPA sent as a float by the University Agent) are coerced
    to string rather than rejected, since every SOP field is free-text prose.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    return value or None
