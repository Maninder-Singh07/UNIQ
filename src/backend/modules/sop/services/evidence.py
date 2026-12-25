"""
Evidence Extraction Engine (Phase 8).

Converts free-text student answers into structured evidence entries:
experience -> problem -> action -> result -> learning. The SOP generator writes
from these structures instead of copying raw questionnaire prose.

Deterministic sentence-cue classification, so it works with no LLM configured.
The classifier is a heuristic, not an NLP system; its job is to make sure every
experience the student gave is *represented* and *checkable* in the final draft,
which is what the critic's evidence-coverage score needs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..domain.models import StudentAnswers

#: Answer fields that carry experiences worth extracting from.
EXPERIENCE_FIELDS = [
    ("research_or_projects", "Project / Research"),
    ("work_experience", "Internship / Work"),
    ("academic_achievements", "Academic Achievement"),
    ("extracurriculars", "Extracurricular"),
    ("challenges_overcome", "Challenge Overcome"),
]

_PROBLEM_CUES = [
    "problem", "issue", "challenge", "struggle", "difficult", "failed",
    "broke", "bug", "limitation", "couldn't", "could not", "hard to",
]
_ACTION_CUES = [
    "built", "created", "developed", "designed", "implemented", "wrote",
    "led", "organized", "started", "launched", "improved", "refactored",
    "i decided", "we built", "trained", "automated", "migrated",
]
_RESULT_CUES = [
    "result", "improved", "increased", "decreased", "reduced", "won",
    "%", "achieved", "shipped", "deployed", "published", "awarded",
    "selected", "ranked", "scored",
]
_LEARNING_CUES = [
    "learned", "realized", "taught me", "understood", "came to appreciate",
    "changed how i", "insight",
]

_NUMBER_RE = re.compile(r"\d")


@dataclass
class EvidenceEntry:
    source_field: str
    theme: str
    experience: str
    problem: Optional[str] = None
    action: Optional[str] = None
    result: Optional[str] = None
    learning: Optional[str] = None
    quantified: bool = False

    def to_dict(self) -> dict:
        return {
            "source_field": self.source_field,
            "theme": self.theme,
            "experience": self.experience,
            "problem": self.problem,
            "action": self.action,
            "result": self.result,
            "learning": self.learning,
            "quantified": self.quantified,
        }


@dataclass
class EvidenceProfile:
    """All extracted evidence plus aggregate signals used by the critic."""

    entries: List[EvidenceEntry] = field(default_factory=list)
    themes: List[str] = field(default_factory=list)

    @property
    def completeness(self) -> float:
        """Fraction of entries that have at least action or result filled."""
        if not self.entries:
            return 0.0
        filled = sum(1 for e in self.entries if e.action or e.result)
        return filled / len(self.entries)

    def to_dict(self) -> dict:
        return {
            "entries": [e.to_dict() for e in self.entries],
            "themes": list(self.themes),
            "completeness": round(self.completeness, 2),
        }


def _split_sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _first_match(sentence: str, cues: List[str]) -> bool:
    low = sentence.lower()
    return any(cue in low for cue in cues)


_STOPWORDS = {
    "this", "that", "with", "from", "have", "were", "when",
    "during", "after", "before", "their", "them", "then",
    "also", "into", "over", "under", "about", "project",
    "which", "while", "there", "where",
}


def extract_evidence(answers: StudentAnswers) -> EvidenceProfile:
    profile = EvidenceProfile()
    for field_key, theme_label in EXPERIENCE_FIELDS:
        raw = answers.get(field_key)
        if not raw:
            continue
        sentences = _split_sentences(raw)
        if not sentences:
            continue
        entry = EvidenceEntry(
            source_field=field_key,
            theme=theme_label,
            experience=sentences[0],
            quantified=bool(_NUMBER_RE.search(" ".join(sentences))),
        )
        for sentence in sentences[1:]:
            if entry.problem is None and _first_match(sentence, _PROBLEM_CUES):
                entry.problem = sentence
            elif entry.result is None and _first_match(sentence, _RESULT_CUES):
                entry.result = sentence
            elif entry.learning is None and _first_match(sentence, _LEARNING_CUES):
                entry.learning = sentence
            elif entry.action is None and _first_match(sentence, _ACTION_CUES):
                entry.action = sentence
        # If the opening sentence itself carries an action verb, count it.
        if entry.action is None and _first_match(sentences[0], _ACTION_CUES):
            entry.action = sentences[0]
        profile.entries.append(entry)
        # Theme keywords: technical/content words from the experience.
        words = re.findall(r"[A-Za-z][A-Za-z+#.\-]{3,}", sentences[0])
        profile.themes.extend(
            w for w in words if w.islower() and w not in _STOPWORDS
        )

    # Motivation/goals as themes when present.
    if answers.why_this_field:
        profile.themes.append("Motivation")
    if answers.knowledge_gap:
        profile.themes.append("Knowledge Gap")
    if answers.contribution:
        profile.themes.append("Contribution")
    if answers.career_goals_short_term or answers.career_goals_long_term:
        profile.themes.append("Career Goals")
    profile.themes = list(dict.fromkeys(profile.themes))[:10]
    return profile


def evidence_coverage(evidence: EvidenceProfile, sop_text: str) -> float:
    """
    Fraction of evidence entries whose key words appear in the draft.
    Used by the critic to detect experiences the generator dropped.
    """
    if not evidence.entries:
        return 1.0
    sop_low = sop_text.lower()
    covered = 0
    for entry in evidence.entries:
        tokens = [
            w.lower() for w in re.findall(r"[A-Za-z]{5,}", entry.experience)
            if w.lower() not in {"about", "which", "there", "would", "could"}
        ][:6]
        hits = sum(1 for t in tokens if t in sop_low)
        if tokens and hits >= max(1, len(tokens) // 3):
            covered += 1
    return covered / len(evidence.entries)

