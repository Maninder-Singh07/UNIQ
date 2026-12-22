"""
Adaptive SOP Interview (Phases 6-7).

Builds a *dynamic* interview from what the student already knows (gap analysis
from `completeness.py`), attaches the right UI component to every question
(dropdowns / multi-select / short text -- not one giant textbox), and generates
deterministic follow-up questions that respond to what an answer actually said
(Problem -> Action -> Result probing).

Question count is emergent: a rich Agent-1 profile yields 3-4 questions; a
blank profile yields more. Non-essential questions are always skippable.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from ..domain.models import StudentAnswers, UniversityTarget
from . import completeness as completeness_service

#: UI component per questionnaire field. Anything not listed is a multiline
#: text area (the current default). `options` feed select/multi-select UIs.
QUESTION_UIS: Dict[str, dict] = {
    "full_name": {"ui": "short_text"},
    "current_education": {
        "ui": "short_text",
        "why": "Your degree and grades anchor every credibility claim in the SOP.",
    },
    "academic_achievements": {
        "ui": "long_text",
        "why": "Named awards/rankings make 'strong student' concrete.",
    },
    "why_this_field": {
        "ui": "single_select",
        "options": [
            "I enjoy solving technical problems",
            "I became interested through a project I built",
            "I became interested through research",
            "A professional/internship experience influenced me",
            "A personal experience influenced me",
            "Career opportunities attracted me",
            "Something else",
        ],
        "follow_up_hint": "Want to describe what specifically happened? (optional)",
        "why": "The opening of your SOP depends on a real trigger, not a generic passion claim.",
    },
    "work_experience": {
        "ui": "multi_select",
        "options": ["Full-time job", "Internship", "Freelance", "Research assistantship", "None"],
        "detail_key": "work_experience_detail",
        "why": "Work evidence needs problem -> action -> result to be convincing.",
    },
    "research_or_projects": {
        "ui": "long_text",
        "why": "Projects are usually the strongest differentiator in the essay.",
    },
    "knowledge_gap": {
        "ui": "long_text",
        "why": "Committees fund a specific gap this program fills, not a general wish to study more.",
    },
    "contribution": {"ui": "optional_long_text"},
    "gap_explanation": {
        "ui": "optional_long_text",
        "why": "Only if visible on your transcript. Brief, factual, evidence-led — never an apology essay.",
    },
    "challenges_overcome": {
        "ui": "optional_long_text",
        "why": "Optional -- only include if genuine. No story is better than an invented one.",
    },
    "unique_strengths": {"ui": "long_text"},
    "career_goals_short_term": {
        "ui": "single_select",
        "options": [
            "Software engineering role in industry",
            "Data science / ML role in industry",
            "Continue to a PhD",
            "Join or found a startup",
            "Return to my current employer in a stronger role",
            "Other",
        ],
        "why": "Admissions readers want a plausible first step after graduation.",
    },
    "career_goals_long_term": {
        "ui": "long_text",
        "multiline": True,
        "why": "Gives the short-term goal direction and closes the narrative.",
    },
    "extracurriculars": {"ui": "optional_long_text"},
    "anything_else": {"ui": "optional_long_text"},
}

_MAX_QUESTIONS = 16  # registry size; optional must not be cut off


def _question_dict(spec) -> dict:
    ui = QUESTION_UIS.get(spec.key, {})
    return {
        **spec.to_dict(),
        "ui": ui.get("ui", "long_text" if spec.multiline else "short_text"),
        "options": ui.get("options", []),
        "why": ui.get("why", ""),
        "skippable": spec.importance != "required",
    }



def plan_interview(
    answers: StudentAnswers,
    target: Optional[UniversityTarget] = None,
    include_optional: bool = False,
) -> dict:
    """
    Personalized question plan: known fields (with status) + the specific
    unknowns worth asking, ordered REQUIRED -> RECOMMENDED -> OPTIONAL.
    Deterministic; no LLM needed.
    """
    report = completeness_service.analyze(
        answers, target, include_optional_questions=include_optional
    )

    known = []
    weak = []
    for spec in completeness_service.FIELD_REGISTRY:
        status = completeness_service.evaluate_field(answers, spec)
        if status is completeness_service.FieldStatus.MISSING:
            continue
        known.append({"key": spec.key, "label": spec.label, "status": status.value})
        if status is completeness_service.FieldStatus.WEAK:
            value = answers.get(spec.key) or ""
            weak.append({
                "key": spec.key,
                "hint": f"Only ~{len(value.split())} words -- add specifics (names, numbers, outcomes).",
            })

    questions: List[dict] = []
    for state in report.next_questions:
        if not include_optional and state.spec.importance is completeness_service.Importance.OPTIONAL:
            continue
        if len(questions) >= _MAX_QUESTIONS:
            break
        questions.append(_question_dict(state.spec))

    return {
        "known": known,
        "questions": questions,
        "weak_fields": weak,
        "readiness_score": report.readiness_score,
        "readiness_label": report.readiness_label,
        "can_generate": report.can_generate,
        "blocking_reasons": report.blocking_reasons,
    }


def suggest_followup(key: str, answer: str, answers: StudentAnswers) -> Optional[dict]:
    """
    One level of adaptive follow-up based on what the answer contains.
    Returns None when nothing useful can be probed. Never chains deeper than
    one hop -- bounded effort, deterministic.
    """
    text = (answer or "").strip()
    if len(text.split()) < 4:
        # Too thin to probe meaningfully; ask for substance directly.
        return {
            "key": f"{key}__detail",
            "question": "Could you give a specific example or a bit more detail?",
            "ui": "long_text",
            "skippable": True,
            "why": "Short answers produce generic paragraphs.",
        }

    low = text.lower()
    # Word boundaries: "systematic"/"appreciate"/"made a decision" are not
    # project mentions and must not trigger the project probe.
    mentions_project = bool(re.search(
        r"\b(?:project|built|building|created|creating|developed|developing|"
        r"coded|coding|app|system|model|chatbot|website|prototype)\b", low))
    if key == "why_this_field" and mentions_project:
        return {
            "key": "why_this_field__project_probe",
            "question": (
                "What problem were you trying to solve with that project, "
                "and what did you personally change to improve it?"
            ),
            "ui": "long_text",
            "skippable": True,
            "why": "Trigger -> Problem -> Action -> Learning turns a claim into a story.",
        }
    if key in ("work_experience", "research_or_projects"):
        has_result = any(w in low for w in ("result", "%", "improved", "increased", "reduced"))
        if not has_result:
            return {
                "key": f"{key}__outcome",
                "question": (
                    "What measurable outcome did your work produce "
                    "(users, accuracy, revenue, adoption)? If none, skip."
                ),
                "ui": "optional_long_text",
                "skippable": True,
                "why": "Quantified outcomes are what committees remember.",
            }
    if key == "why_this_university" and not any(
        w in low for w in ("module", "course", "lab", "professor", "faculty",
                           "capstone", "thesis", "track", "research group", "centre", "center")
    ):
        return {
            "key": "why_this_university__specifics",
            "question": "Name one specific module, lab, or faculty member there and what you would do with it. If you don't know yet, skip and check the program page first.",
            "ui": "optional_long_text",
            "skippable": True,
            "why": "Swap test: if this paragraph fits any university, committees reject it as generic.",
        }
    if key == "career_goals_short_term" and answers.is_blank("career_goals_long_term"):
        return {
            "key": "career_goals_long_term",
            "question": "And where do you want that first step to eventually lead?",
            "ui": "long_text",
            "skippable": True,
            "why": "Long-term goals give short-term goals direction.",
        }
    return None
