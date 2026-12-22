"""
Cross-cutting SOP business rules.

Small module on purpose: these two rules are referenced by generation,
revision, and the API response, so they need one authoritative home rather
than being duplicated per call site (which is how the original picked up a
divergence between the prompt's "800-1200" and the fallback's target).
"""

from __future__ import annotations

from typing import Optional

from ..domain.models import UniversityInsights, UniversityTarget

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
