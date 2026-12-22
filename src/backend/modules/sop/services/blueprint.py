"""
SOP Strategist / Blueprint (Phase 9).

An internal section plan built BEFORE generation, adapted to degree level,
field, document type, university prompt, and word budget. The generator
receives this as guidance; it is never a rigid template.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from typing import List, Optional

from ..domain.models import StudentAnswers, UniversityInsights, UniversityTarget
from ..utils.text import word_count

_DOCUMENT_KEYWORDS = {
    "personal_statement": ["personal statement"],
    "scholarship_statement": ["scholarship", "financial aid", "merit award"],
    "mba_essay": ["mba", "business school"],
}


@dataclass
class BlueprintSection:
    name: str
    purpose: str
    approx_words: int
    source_fields: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "purpose": self.purpose,
            "approx_words": self.approx_words,
            "source_fields": list(self.source_fields),
        }


#: Multiple narrative architectures -- real admitted SOPs do not share
#: one formula; the blueprint picks the arc this record supports.
NARRATIVE_ARCHITECTURES = {
    "inquiry_arc": "Problem encountered -> attempts -> pivot -> remaining gap -> programme fit.",
    "project_arc": "One build told deep; preparation woven in only as the story needs it.",
    "career_pivot_arc": "Current work -> limit hit -> why retrain now -> target role.",
    "research_question_arc": "Research question first -> readiness evidence -> faculty alignment.",
    "contribution_arc": "Community problem -> work already done -> what the programme adds -> return plan.",
}


def choose_architecture(doc_type: str, answers: StudentAnswers) -> str:
    if doc_type == "phd_research" or answers.knowledge_gap:
        return "research_question_arc" if doc_type == "phd_research" else "inquiry_arc"
    if answers.contribution and not answers.work_experience:
        return "contribution_arc"
    if answers.work_experience and answers.career_goals_short_term:
        return "career_pivot_arc"
    if answers.research_or_projects:
        return "project_arc"
    return "inquiry_arc"


@dataclass
class Blueprint:
    document_type: str
    architecture: str = "inquiry_arc"
    sections: List[BlueprintSection] = dc_field(default_factory=list)
    notes: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "document_type": self.document_type,
            "architecture": self.architecture,
            "sections": [s.to_dict() for s in self.sections],
            "notes": list(self.notes),
        }


def detect_document_type(target: UniversityTarget) -> str:
    blob = " ".join(
        filter(None, [target.specific_prompt or "", target.course_name or "",
                      target.degree_level or ""])
    ).lower()
    for doc_type, keywords in _DOCUMENT_KEYWORDS.items():
        if any(kw in blob for kw in keywords):
            return doc_type
    level = (target.degree_level or "").lower()
    if "phd" in level or "doctoral" in level or "phd" in blob:
        return "phd_research"
    return "masters_sop"


_FIELD_TAGS = {
    "computer": "cs", "software": "cs", "data scien": "cs",
    "machine learning": "cs", "information tech": "cs",
    "business": "business", "management": "business", "finance": "business",
    "market": "business", "mba": "business",
    "mechanical": "engineering", "civil": "engineering", "electrical": "engineering",
    "electronics": "engineering", "chemical": "engineering",
    "health": "health", "nurs": "health", "medicine": "health", "public health": "health",
    "law": "law", "education": "education", "psycholog": "social_science",
    "econom": "social_science", "sociolog": "social_science",
    "design": "arts", "architect": "arts", "film": "arts", "music": "arts",
}


def field_tag(course_name: str) -> Optional[str]:
    low = (course_name or "").lower()
    for needle, tag in _FIELD_TAGS.items():
        if needle.lower() in low:
            return tag
    return None


def build_blueprint(
    target: UniversityTarget,
    answers: StudentAnswers,
    insights: Optional[UniversityInsights],
    word_target: int,
) -> Blueprint:
    doc_type = detect_document_type(target)
    bp = Blueprint(document_type=doc_type, architecture=choose_architecture(doc_type, answers))

    # Base section weights (fractions of the word budget). Adapted below.
    plan: List[tuple] = [
        ("Opening motivation", "A specific moment/problem that started this path.", 0.12),
        ("Academic foundation", "Degree, key coursework, grades as credibility.", 0.15),
        ("Relevant experience", "Project/work evidence with problem->action->result.", 0.25),
        ("Why this program & university", "Specific, verifiable program features tied to the student's goals.", 0.18),
        ("Goals & closing", "Short-term goal, long-term direction, why this program bridges them.", 0.15),
    ]

    if doc_type == "phd_research":
        plan.insert(3, ("Research agenda", "Questions, methods, and faculty/groups alignment.", 0.20))
        bp.notes.append(
            "Research mode: name specific research questions and align with actual groups/faculty -- never invent either."
        )
    elif doc_type == "mba_essay":
        plan.insert(2, ("Leadership & impact", "Quantified leadership outcomes, team scale, decisions owned.", 0.18))
        bp.notes.append("MBA mode: impact and leadership must be quantified.")
    elif doc_type == "scholarship_statement":
        plan.append(("Contribution & return", "What the student gives back to community/home country.", 0.12))
    elif doc_type == "personal_statement":
        plan.insert(1, ("Personal development", "How experiences shaped character and direction.", 0.10))

    bp.notes.append(
        f"Narrative architecture: {bp.architecture} -- "
        + NARRATIVE_ARCHITECTURES[bp.architecture]
        + " Do not force a different student's formula onto this record."
    )
    bp.notes.append(
        "Every paragraph must add new information; a paragraph that "
        "restates an earlier point gets cut, not reworded."
    )
    bp.notes.append(
        "Understated confidence: no 'I am confident / perfect fit / "
        "ideal candidate'; evidence carries the claim."
    )
    bp.notes.append(
        "Theme-linked, not date-linked: order experiences by the question/gap "
        "each raised, never as a year-by-year timeline."
    )
    bp.notes.append(
        "Any named faculty/lab/module must connect in the same paragraph to "
        "the student's own background or gap; unconnected names get cut."
    )
    if target.specific_prompt:
        bp.notes.append(
            "The university's own prompt overrides generic structure: every required topic in it maps to a section."
        )
    if insights is not None and insights.used_live_research:
        bp.notes.append(
            "Weave detected admission signals into fit/goals sections: "
            + "; ".join(insights.admission_criteria[:4])
        )

    total_fraction = sum(f for _, _, f in plan)
    for name, purpose, fraction in plan:
        bp.sections.append(
            BlueprintSection(
                name=name,
                purpose=purpose,
                approx_words=max(40, int(word_target * fraction / total_fraction)),
                source_fields=_source_fields_for(name),
            )
        )

    # Thin-profile warning so the generator elaborates honestly instead of padding.
    filled = len(answers.filled_keys())
    if filled <= 4:
        bp.notes.append(
            f"Profile is thin ({filled} fields provided): write shorter and honest; add placeholders rather than facts or filler."
        )
    return bp


def _source_fields_for(section_name: str) -> List[str]:
    mapping = {
        "Opening motivation": ["why_this_field", "challenges_overcome"],
        "Academic foundation": ["current_education", "academic_achievements", "gap_explanation"],
        "Relevant experience": ["research_or_projects", "work_experience", "extracurriculars"],
        "Leadership & impact": ["work_experience", "extracurriculars"],
        "Why this program & university": ["why_this_university", "knowledge_gap"],
        "Goals & closing": ["career_goals_short_term", "career_goals_long_term", "contribution"],
    }
    return mapping.get(section_name, [])

