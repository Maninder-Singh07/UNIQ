"""
Draft quality checks that run on any SOP text, AI-written or template-written.

Currently: cliché detection and length assessment. These are cheap,
deterministic, and genuinely useful to a student -- most people don't realize
they've written a phrase every admissions reader sees daily until it's pointed
out.

Exposed as its own service (and its own endpoint) so the University Agent can
re-check a draft the student has hand-edited, without regenerating anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from ..utils.text import split_paragraphs, word_count
from .rules import STANDARD_MAX_WORDS, STANDARD_MIN_WORDS, is_within_target

#: Phrases admissions readers see constantly. Reproduced verbatim.
COMMON_SOP_CLICHES: List[str] = [
    "ever since i was a child",
    "ever since i was young",
    "ever since childhood",
    "since the dawn of time",
    "little did i know",
    "the sky's the limit",
    "i have always been passionate about",
    "i have always been fascinated by",
    "i have always dreamed of",
    "i am a hard worker",
    "i am a quick learner",
    "i am a people person",
    "make a difference in the world",
    "thinking outside the box",
    "at the end of the day",
    "it goes without saying",
    "needless to say",
    "last but not least",
    "in today's fast-paced world",
    "in today's fast paced world",
    "in this day and age",
    "since time immemorial",
    "a perfect fit",
    "i am confident that i",
    "this experience taught me the value of hard work",
    "i learned the importance of teamwork",
    "opened my eyes to",
    "changed my life forever",
    # Pattern-library blacklist (25 Dec 2026): self-claims with no
    # evidence, origin cliches, programme flattery, field filler.
    # Replace the claim with the fact behind it, or delete it.
    "passionate about",
    "deeply interested",
    "keen interest",
    "fascinated by",
    "highly motivated",
    "self-driven",
    "detail-oriented",
    "goal-oriented",
    "result-oriented",
    "team player",
    "leadership qualities",
    "excellent communication skills",
    "out-of-the-box",
    "strong foundation",
    "since childhood",
    "dream university",
    "broaden my horizons",
    "unlock my potential",
    "propel my career",
    "valuable exposure",
    "great learning experience",
    "immense knowledge",
    "tremendous opportunity",
    "esteemed university",
    "world-class education",
    "renowned faculty",
    "globally recognised",
    "globally recognized",
    "state-of-the-art",
    "research-oriented environment",
    "dynamic environment",
    "holistic development",
    "perfectly aligns",
    "bridge the gap",
    "enhance my skills",
    "upskill myself",
    "ever-evolving field",
    "real-world applications",
    "innovative solutions",
    "impactful technology",
    "leverage technology",
    "make a difference",
    "contribute to society",
    "i firmly believe",
    "i strongly believe",
    "i am confident that",
]


@dataclass
class QualityReport:
    """Deterministic assessment of a draft, safe to show a student directly."""

    word_count: int
    paragraph_count: int
    cliches: List[str] = field(default_factory=list)
    placeholder_count: int = 0
    target_word_count: Optional[int] = None
    within_target: Optional[bool] = None
    delta_words: Optional[int] = None
    length_verdict: str = ""

    def to_dict(self) -> dict:
        return {
            "word_count": self.word_count,
            "paragraph_count": self.paragraph_count,
            "cliches": list(self.cliches),
            "cliche_count": len(self.cliches),
            "placeholder_count": self.placeholder_count,
            "target_word_count": self.target_word_count,
            "within_target": self.within_target,
            "delta_words": self.delta_words,
            "length_verdict": self.length_verdict,
        }


def detect_cliches(sop_text: str) -> List[str]:
    """
    Flags well-known overused SOP phrases so the student can rewrite them.
    Works on any SOP text, however it was produced.
    """
    text_lower = (sop_text or "").lower()
    return [phrase for phrase in COMMON_SOP_CLICHES if phrase in text_lower]


def count_placeholders(sop_text: str) -> int:
    """
    Counts remaining `[bracketed placeholders]`.

    Directly actionable: a draft with placeholders left is definitively not
    ready to submit, so the frontend can block or warn on a non-zero count.
    """
    import re

    return len(re.findall(r"\[[^\[\]]{3,}\]", sop_text or ""))


def assess(sop_text: str, target_word_count: Optional[int] = None) -> QualityReport:
    """Builds the full quality report for a draft."""
    words = word_count(sop_text)
    within = is_within_target(words, target_word_count)

    report = QualityReport(
        word_count=words,
        paragraph_count=len(split_paragraphs(sop_text)),
        cliches=detect_cliches(sop_text),
        placeholder_count=count_placeholders(sop_text),
        target_word_count=target_word_count,
        within_target=within,
        delta_words=(words - target_word_count) if target_word_count else None,
    )
    report.length_verdict = _length_verdict(words, target_word_count, within)
    return report


def _length_verdict(
    words: int, target: Optional[int], within: Optional[bool]
) -> str:
    """A short human-readable sentence the frontend can render as-is."""
    if target:
        if within:
            return f"Within your {target}-word target."
        delta = words - target
        if delta > 0:
            return f"{delta} words over your {target}-word target."
        return f"{abs(delta)} words under your {target}-word target."

    if words < STANDARD_MIN_WORDS:
        return (
            f"{words} words -- shorter than the {STANDARD_MIN_WORDS}-"
            f"{STANDARD_MAX_WORDS} range typical of a real admissions SOP."
        )
    if words > STANDARD_MAX_WORDS:
        return (
            f"{words} words -- longer than the {STANDARD_MIN_WORDS}-"
            f"{STANDARD_MAX_WORDS} range typical of a real admissions SOP."
        )
    return f"{words} words -- within the standard {STANDARD_MIN_WORDS}-{STANDARD_MAX_WORDS} range."


#: Phrases that read as AI-written rather than student-written. Used by the
#: two-stage language QA: the generation/revision prompts are stage one, this
#: deterministic scan is stage two -- the safety net that catches anything a
#: model reintroduces despite the prompt rules.
AI_FILLER_PHRASES: List[str] = [
    "delve", "delving", "foster", "fostering", "cutting-edge", "cutting edge",
    "transformative journey", "testament to", "unwavering", "tapestry",
    "embark on", "navigating the complexities", "harness the power",
    "a beacon of", "ever-evolving", "dynamic landscape",
    "at the intersection of", "firmly believe", "meaningful impact",
    "prestigious institution",
    # Pattern-library AI-style vocabulary (25 Dec 2026).
    "underscore", "showcase", "showcasing", "pivotal", "realm",
    "embark", "transformative", "holistic", "cutting-edge technology",
    "plays a vital role", "shaping the future", "experts say",
    "it is widely known",
]


def language_scan(sop_text: str) -> List[str]:
    """
    Stage-2 language QA: deterministic scan for grammar red flags and
    AI-sounding filler. Returns short, student-safe warning sentences
    (empty list = clean).

    Deliberately conservative: it only flags patterns that are almost always
    wrong in an admissions essay, and issues surface as warnings the student
    can review -- never blocking output.
    """
    import re as _re

    text = sop_text or ""
    issues: List[str] = []
    if not text.strip():
        return issues

    # Lowercase standalone pronoun "i" (word boundary on both sides; "i.e."
    # and words ending in -i are not matched because '.' is not a terminator).
    if _re.search(r"(^|\s)i(\s|[,!?;:])", text, _re.M):
        issues.append(
            'The pronoun "I" appears lowercase somewhere -- capitalize it before submitting.'
        )

    # Accidental repeated word ("the the").
    if _re.search(r"\b([A-Za-z]+)\s+\1\b", text, _re.IGNORECASE):
        issues.append(
            "A word appears twice in a row somewhere -- check for an accidental duplicate."
        )

    # Stray double spaces between visible characters.
    if _re.search(r"[^\s]  +[^\s]", text):
        issues.append(
            "There are extra spaces in the draft -- tidy them up before submitting."
        )

    # AI filler phrases that flatten the student's voice.
    low = text.lower()
    found = [p for p in AI_FILLER_PHRASES if p in low]
    if _re.search(r"\bnot only\b[^.!?]{0,120}\bbut also\b", low):
        found.append("not only ... but also")
    if found:
        issues.append(
            "A few phrases read as AI-written rather than your own voice ("
            + ", ".join(f'"{p}"' for p in found[:4])
            + ") -- consider rewriting them in your own words."
        )

    return issues
