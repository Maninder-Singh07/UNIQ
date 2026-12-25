"""
Cross-cutting SOP business rules.

Small module on purpose: these two rules are referenced by generation,
revision, and the API response, so they need one authoritative home rather
than being duplicated per call site (which is how the original picked up a
divergence between the prompt's "800-1200" and the fallback's target).
"""

from __future__ import annotations

from typing import List, Optional

from ..domain.models import StudentAnswers, UniversityInsights, UniversityTarget

#: Standard real-admissions SOP range, used when nothing more specific applies.
STANDARD_MIN_WORDS = 800
STANDARD_MAX_WORDS = 1200
DEFAULT_WORD_TARGET = 1000  # midpoint of the standard range

#: Shown with every generated SOP. The service must never present a draft as
#: submission-ready: it is a starting point built from unverified inputs.
DISCLAIMER = (
    "This is an AI-generated SAMPLE Statement of Purpose based only on the details you "
    "provided and publicly available information about the selected university. It is a "
    "starting draft, not a finished document -- please personalize it further, fact-check "
    "every claim about yourself, and confirm the university's actual SOP guidelines "
    "(word limit, required prompts, formatting) before submitting anything."
)


def effective_word_target(
    target: UniversityTarget,
    insights: Optional[UniversityInsights] = None,
    default: int = DEFAULT_WORD_TARGET,
) -> int:
    """
    Resolves the word count the SOP should aim for.

    Precedence, highest first:
      1. An explicit target the student/frontend supplied (a real program limit).
      2. A limit detected on the university's own pages during research.
      3. The standard default.
    """
    if target.target_word_count:
        return target.target_word_count
    if insights is not None and insights.detected_word_limit:
        return insights.detected_word_limit
    # Country defaults (programme limit always wins above): UK/Australia
    # postgraduate statements run shorter, Germany motivation letters
    # shortest, US/Canada longest.
    country = (target.country or "").strip().lower()
    if country in {"germany", "deutschland"}:
        return 550
    if country in {"united kingdom", "uk", "england", "scotland", "wales",
                   "australia"}:
        return 700
    if country in {"united states", "usa", "us", "canada"}:
        return 900
    return default


#: Anonymised-demo word target bounds. The demo always aims at a full
#: taught-masters statement (pattern library: 700-900, default ~850),
#: whatever the caller asked for, so a demo draft is never a stub and
#: never an unbounded generation.
DEMO_MIN_WORDS = 700
DEMO_MAX_WORDS = 1000
DEMO_DEFAULT_WORDS = 850

#: Minimum substance for demo generation: each core answer must carry
#: real material, not a label. 40 chars is roughly one concrete clause.
MIN_SUBSTANCE_CHARS = 40


def clamp_demo_word_target(target_word_count: Optional[int]) -> int:
    """Demo flow: default 850, clamped into 700-1000."""
    if not target_word_count:
        return DEMO_DEFAULT_WORDS
    return max(DEMO_MIN_WORDS, min(DEMO_MAX_WORDS, int(target_word_count)))


def missing_substance_fields(answers: StudentAnswers) -> List[str]:
    """
    Core answers too thin to generate from, by field name.

    Required at >= MIN_SUBSTANCE_CHARS each: why_this_field,
    why_this_university, career_goals_short_term, and at least one of
    research_or_projects / work_experience (named as the pair when
    neither carries substance). Fictional-but-specific profiles pass;
    one-line labels do not.
    """
    def _len(key: str) -> int:
        return len((answers.get(key) or "").strip())

    missing: List[str] = []
    for key in ("why_this_field", "why_this_university",
                "career_goals_short_term"):
        if _len(key) < MIN_SUBSTANCE_CHARS:
            missing.append(key)
    if (_len("research_or_projects") < MIN_SUBSTANCE_CHARS
            and _len("work_experience") < MIN_SUBSTANCE_CHARS):
        missing.append("research_or_projects/work_experience")
    return missing


def is_within_target(actual: int, target: Optional[int]) -> Optional[bool]:
    """
    Whether `actual` is close enough to `target` to count as "on length".

    Tolerance is the larger of 30 words or 5% -- matching the original UI's
    check, so the API reports the same verdict the Streamlit app did. Returns
    None when there's no target to compare against.
    """
    if not target:
        return None
    tolerance = max(30, target * 0.05)
    return abs(actual - target) <= tolerance
