"""
Field registry + missing-information detection.

This is the piece that lets the University Agent hand over whatever it already
knows about a student and be told, precisely, what still needs asking -- so the
student is never re-asked for their name or CGPA, and only sees the gaps.

The registry below is the single source of truth for:
  - `GET  /api/v1/sop/fields`        -> render a form dynamically
  - `POST /api/v1/sop/requirements`  -> "what's still missing for this student?"
  - the `completeness` block returned alongside every generated SOP

Three states per field:
  provided -> has usable content
  weak     -> present but too thin to produce specific prose (a one-word answer
              yields a generic paragraph, so it's worth flagging without
              blocking)
  missing  -> blank

Importance drives *what the frontend should bother asking*:
  REQUIRED    -> without it the SOP has a visible hole or a placeholder
  RECOMMENDED -> materially improves specificity and credibility
  OPTIONAL    -> nice to have, safe to skip
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

from ..domain.models import StudentAnswers, UniversityTarget


class Importance(str, Enum):
    REQUIRED = "required"
    RECOMMENDED = "recommended"
    OPTIONAL = "optional"


class FieldStatus(str, Enum):
    PROVIDED = "provided"
    WEAK = "weak"
    MISSING = "missing"


#: Weights used for the readiness score. A weak answer earns half credit.
_WEIGHTS: Dict[Importance, int] = {
    Importance.REQUIRED: 3,
    Importance.RECOMMENDED: 2,
    Importance.OPTIONAL: 1,
}

#: Minimum characters before a multiline answer stops counting as "weak".
#: Tuned low deliberately -- this is a nudge, not a gate.
_WEAK_THRESHOLD_CHARS = 25


@dataclass(frozen=True)
class FieldSpec:
    """Metadata for one questionnaire field. Drives both UI and detection."""

    key: str
    label: str
    question: str
    importance: Importance
    category: str
    help_text: str = ""
    example: str = ""
    multiline: bool = True

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "question": self.question,
            "importance": self.importance.value,
            "category": self.category,
            "help_text": self.help_text,
            "example": self.example,
            "multiline": self.multiline,
        }


#: Ordered so that walking the list produces a sensible interview flow.
FIELD_REGISTRY: List[FieldSpec] = [
    FieldSpec(
        key="full_name",
        label="Full name",
        question="What is your full name?",
        importance=Importance.RECOMMENDED,
        category="identity",
        help_text="Used to open the SOP. Left blank, the draft carries a [Your Name] placeholder.",
        example="Asha Rao",
        multiline=False,
    ),
    FieldSpec(
        key="current_education",
        label="Current or most recent education",
        question="What are you studying (or what did you most recently complete) — degree, institution, year, and grade?",
        importance=Importance.REQUIRED,
        category="academics",
        help_text="The factual spine of the SOP. Include the grade or CGPA if you're comfortable naming it.",
        example="B.Tech Computer Science, IIT Delhi, graduating 2026, CGPA 8.7/10",
    ),
    FieldSpec(
        key="why_this_field",
        label="Why this field",
        question="What exact problem or subfield do you want to study — and what specific moment, project, or failure made it real for you?",
        importance=Importance.REQUIRED,
        category="motivation",
        help_text="Drives the opening and the 'why this course' section. A specific moment beats a general statement.",
        example="I got interested in distributed systems after a class project kept failing under load.",
    ),
    FieldSpec(
        key="career_goals_short_term",
        label="Short-term career goal",
        question="Exact job title and sector you want right after graduating, and on what kind of problem?",
        importance=Importance.REQUIRED,
        category="goals",
        help_text="Admissions readers look for a concrete, plausible next step.",
        example="Join a backend infrastructure team at a product company.",
    ),
    FieldSpec(
        key="why_this_university",
        label="Why this university",
        question="Which 2-3 specific modules, labs, faculty, or program features at this university do you need, and what gap does each fill for you?",
        importance=Importance.RECOMMENDED,
        category="motivation",
        help_text="The single highest-impact answer. Naming something real is what separates a strong SOP from a generic one.",
        example="Professor Lee's work on consensus protocols, and the systems specialization track.",
    ),
    FieldSpec(
        key="research_or_projects",
        label="Research or projects",
        question="Your strongest project/research: what was the problem, what did YOU personally build or decide, what failed, and what measurable result followed?",
        importance=Importance.RECOMMENDED,
        category="experience",
        help_text="Concrete, hands-on work is among the strongest evidence of readiness.",
        example="Built a Raft implementation in Rust; co-authored a paper on load balancing.",
    ),
    FieldSpec(
        key="work_experience",
        label="Work experience",
        question="Relevant work/internship: your role, the problem you owned, tools/methods you chose, and the measurable outcome?",
        importance=Importance.RECOMMENDED,
        category="experience",
        help_text="Include your role and what you were actually responsible for.",
        example="Backend intern at Zoho, 6 months — built internal billing APIs.",
    ),
    FieldSpec(
        key="academic_achievements",
        label="Academic achievements",
        question="Any honours, publications, awards, scholarships, or certifications?",
        importance=Importance.RECOMMENDED,
        category="academics",
        help_text="Quantified achievements carry far more weight than adjectives.",
        example="Dean's list 2024; 2nd place, national hackathon (400+ teams).",
    ),
    FieldSpec(
        key="unique_strengths",
        label="What makes you stand out",
        question="What makes you stand out from other applicants with similar grades?",
        importance=Importance.RECOMMENDED,
        category="story",
        help_text="Answers the 'why you' question directly. Blank leaves a placeholder in the draft.",
        example="I'm the person who documents the thing nobody wants to document.",
    ),
    FieldSpec(
        key="career_goals_long_term",
        label="Long-term career vision",
        question="Where do you want your career to go longer term?",
        importance=Importance.RECOMMENDED,
        category="goals",
        help_text="Shows the program is a deliberate step, not a default choice.",
        example="Lead infrastructure at a company operating at real scale.",
    ),
    FieldSpec(
        key="knowledge_gap",
        label="Why a master's, why now",
        question="What can you not yet do with your current training that this program will teach you? Why now, not a job or self-study?",
        importance=Importance.RECOMMENDED,
        category="motivation",
        help_text="The 'why now' bridge between your experience and this program. Committees fund a gap, not a wish.",
        example="I can build models but cannot reason about statistical guarantees; I need formal ML theory before research roles.",
    ),
    FieldSpec(
        key="contribution",
        label="What you will contribute",
        question="What will you contribute to classes, labs, societies, or peer learning here?",
        importance=Importance.OPTIONAL,
        category="story",
        help_text="One concrete contribution beats generic 'diversity' claims.",
        example="I run a data-viz workshop for juniors and would bring that to the analytics society.",
    ),
    FieldSpec(
        key="gap_explanation",
        label="Gap / backlog / grade dip (only if visible)",
        question="Only if reviewers will see it: any backlog, grade dip, study gap, or field change? Give fact, cause in one clause, what changed, and evidence of improvement.",
        importance=Importance.OPTIONAL,
        category="academics",
        help_text="2-4 sentences maximum in the SOP. Skip entirely if nothing is visible on your transcript.",
        example="Failed DBMS in semester 4 while working part-time; cleared it with an A and averaged 8.9 in semesters 5-6.",
    ),
    FieldSpec(
        key="challenges_overcome",
        label="A challenge you overcame",
        question="Is there a meaningful challenge, setback, or turning point you'd like included?",
        importance=Importance.OPTIONAL,
        category="story",
        help_text="When provided, this becomes the SOP's opening hook instead of a generic introduction.",
        example="I failed my second-year algorithms paper and retook it while working part-time.",
    ),
    FieldSpec(
        key="extracurriculars",
        label="Extracurriculars and leadership",
        question="Any extracurriculars, leadership roles, or volunteering you'd like mentioned?",
        importance=Importance.OPTIONAL,
        category="story",
        help_text="Supports the 'distinctive candidate' section.",
        example="Ran the university coding club; taught weekend classes for 30 school students.",
    ),
    FieldSpec(
        key="anything_else",
        label="Anything else",
        question="Anything else you want the SOP to include?",
        importance=Importance.OPTIONAL,
        category="story",
        help_text="Free-form. Use for context that doesn't fit the other questions.",
        example="I need to stay near family, which is why I'm applying to this campus specifically.",
    ),
]

FIELDS_BY_KEY: Dict[str, FieldSpec] = {spec.key: spec for spec in FIELD_REGISTRY}


@dataclass
class FieldState:
    """A single field's evaluated state, with everything the UI needs to ask."""

    spec: FieldSpec
    status: FieldStatus

    def to_dict(self) -> dict:
        payload = self.spec.to_dict()
        payload["status"] = self.status.value
        return payload


@dataclass
class CompletenessReport:
    """
    The answer to "what do I still need from this student?"

    `can_generate` is the hard gate (target is valid). `is_ready` is the
    quality signal (nothing important is missing). They're separate on purpose:
    the service can *always* produce a draft using placeholders, but the
    frontend usually shouldn't ask it to until the required answers exist.
    """

    can_generate: bool
    is_ready: bool
    readiness_score: int
    readiness_label: str
    blocking_reasons: List[str] = field(default_factory=list)
    missing_required: List[str] = field(default_factory=list)
    missing_recommended: List[str] = field(default_factory=list)
    missing_optional: List[str] = field(default_factory=list)
    weak_fields: List[str] = field(default_factory=list)
    provided_fields: List[str] = field(default_factory=list)
    next_questions: List[FieldState] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "can_generate": self.can_generate,
            "is_ready": self.is_ready,
            "readiness_score": self.readiness_score,
            "readiness_label": self.readiness_label,
            "blocking_reasons": list(self.blocking_reasons),
            "missing_required": list(self.missing_required),
            "missing_recommended": list(self.missing_recommended),
            "missing_optional": list(self.missing_optional),
            "weak_fields": list(self.weak_fields),
            "provided_fields": list(self.provided_fields),
            "next_questions": [q.to_dict() for q in self.next_questions],
        }


def evaluate_field(answers: StudentAnswers, spec: FieldSpec) -> FieldStatus:
    """Classifies one field as provided / weak / missing."""
    if answers.is_blank(spec.key):
        return FieldStatus.MISSING

    value = (answers.get(spec.key) or "").strip()
    if spec.multiline and len(value) < _WEAK_THRESHOLD_CHARS:
        return FieldStatus.WEAK
    return FieldStatus.PROVIDED


def analyze(
    answers: StudentAnswers,
    target: Optional[UniversityTarget] = None,
    include_optional_questions: bool = False,
) -> CompletenessReport:
    """
    Evaluates every registered field and builds the report.

    `include_optional_questions=True` adds OPTIONAL fields to `next_questions`
    -- useful for a "want to add more?" step after the essentials are in.
    """
    states = [FieldState(spec=spec, status=evaluate_field(answers, spec)) for spec in FIELD_REGISTRY]

    missing_required: List[str] = []
    missing_recommended: List[str] = []
    missing_optional: List[str] = []
    weak_fields: List[str] = []
    provided_fields: List[str] = []

    earned = 0
    possible = 0

    for state in states:
        weight = _WEIGHTS[state.spec.importance]
        possible += weight

        if state.status is FieldStatus.PROVIDED:
            earned += weight
            provided_fields.append(state.spec.key)
        elif state.status is FieldStatus.WEAK:
            earned += weight / 2
            weak_fields.append(state.spec.key)
            provided_fields.append(state.spec.key)
        else:
            if state.spec.importance is Importance.REQUIRED:
                missing_required.append(state.spec.key)
            elif state.spec.importance is Importance.RECOMMENDED:
                missing_recommended.append(state.spec.key)
            else:
                missing_optional.append(state.spec.key)

    readiness_score = int(round((earned / possible) * 100)) if possible else 0

    can_generate, blocking_reasons = _check_hard_gate(target)
    weak_important = [
        st.spec.key for st in states
        if st.status is FieldStatus.WEAK
        and st.spec.importance in (Importance.REQUIRED, Importance.RECOMMENDED)
    ]
    is_ready = (
        can_generate and not missing_required and not missing_recommended
        and not weak_important
    )

    next_questions = [
        s for s in states
        if s.status is FieldStatus.MISSING
        and (
            s.spec.importance in (Importance.REQUIRED, Importance.RECOMMENDED)
            or include_optional_questions
        )
    ]
    # REQUIRED first, then RECOMMENDED, then OPTIONAL; registry order within each.
    _order = {Importance.REQUIRED: 0, Importance.RECOMMENDED: 1, Importance.OPTIONAL: 2}
    next_questions.sort(key=lambda s: _order[s.spec.importance])

    return CompletenessReport(
        can_generate=can_generate,
        is_ready=is_ready,
        readiness_score=readiness_score,
        readiness_label=_readiness_label(readiness_score, missing_required),
        blocking_reasons=blocking_reasons,
        missing_required=missing_required,
        missing_recommended=missing_recommended,
        missing_optional=missing_optional,
        weak_fields=weak_fields,
        provided_fields=provided_fields,
        next_questions=next_questions,
    )


def _check_hard_gate(target: Optional[UniversityTarget]) -> tuple:
    """
    The only true blockers: we cannot write a targeted SOP without knowing the
    university and the course. Everything about the student can degrade to a
    placeholder; the target cannot.
    """
    reasons: List[str] = []
    if target is None:
        reasons.append("No university target supplied.")
        return False, reasons

    if not target.university_name:
        reasons.append("university_name is required.")
    if not target.course_name:
        reasons.append("course_name is required.")
    return (not reasons), reasons


def _readiness_label(score: int, missing_required: List[str]) -> str:
    """Short human-readable verdict the frontend can show without logic."""
    if missing_required:
        return "Missing essential answers -- the draft will contain placeholders."
    if score >= 85:
        return "Strong. Enough detail for a specific, personal SOP."
    if score >= 60:
        return "Good. A few more specifics would sharpen the draft."
    if score >= 35:
        return "Thin. The draft will lean on generic reflection rather than your specifics."
    return "Very thin. Expect a largely generic draft until more detail is added."


def list_fields() -> List[dict]:
    """Serializable registry, for a frontend that renders the form dynamically."""
    return [spec.to_dict() for spec in FIELD_REGISTRY]
