"""
SOP Critic / Evaluator (Phase 11).

Scores a draft across eight dimensions and returns targeted weaknesses.
Deterministic heuristics only, so critique works with no LLM configured --
the same offline-first contract as the rest of this module.

The overall score is an internal *quality indicator* for the draft text.
It is never an admission probability and must never be shown as one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from typing import Dict, List, Optional

from ..domain.models import StudentAnswers, UniversityTarget
from ..utils.text import split_paragraphs, word_count
from .knowledge import mistake_phrases

#: Dimension weights -- sum to 1.0. Overall = weighted mean * 10 -> /100.
_WEIGHTS: Dict[str, float] = {
    "specificity": 0.12,
    "evidence": 0.18,
    "program_fit": 0.13,
    "genericness": 0.08,
    "motivation_goals": 0.08,
    "coherence": 0.08,
    "requirement_compliance": 0.10,
    "completeness_honesty": 0.08,
    "human_likeness": 0.15,
}


@dataclass
class DimensionScore:
    name: str
    score: int          # 0-10
    note: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "score": self.score, "note": self.note}


@dataclass
class CriticReport:
    dimensions: List[DimensionScore] = dc_field(default_factory=list)
    overall: int = 0            # 0-100, internal quality indicator only
    verdict: str = ""
    weaknesses: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "dimensions": [d.to_dict() for d in self.dimensions],
            "overall": self.overall,
            "verdict": self.verdict,
            "weaknesses": list(self.weaknesses),
        }


def _specificity(text: str) -> tuple:
    words = word_count(text) or 1
    numbers = len(re.findall(r"\d", text))
    proper = len(re.findall(r"\b[A-Z][a-z]{2,}\b", text))
    density = (numbers + proper) / max(words, 1)
    if density >= 0.12:
        return 9, "Rich in concrete names/numbers."
    if density >= 0.07:
        return 7, "Decent specificity."
    if density >= 0.04:
        return 5, "Could use more named projects, tools, or quantified outcomes."
    return 3, "Very abstract -- few concrete details for a reader to hold onto."


def _genericness(text: str) -> tuple:
    low = text.lower()
    hits = [p for p in mistake_phrases()["cliches"] + mistake_phrases()["ai_like_phrases"]
            if p in low]
    if not hits:
        return 9, []
    if len(hits) <= 2:
        return 6, hits
    return 3, hits


def _program_fit(text: str, target: UniversityTarget) -> tuple:
    uni_tokens = [
        t.lower() for t in re.findall(r"[A-Za-z]{4,}", target.university_name)
        if t.lower() not in {"university", "college", "institute", "of", "the", "school"}
    ]
    course_tokens = [
        t.lower() for t in re.findall(r"[A-Za-z]{4,}", target.course_name)
        if t.lower() not in {"science", "engineering", "studies", "technology"}
    ]
    low = text.lower()
    uni_hits = sum(1 for t in uni_tokens if t in low)
    course_hits = sum(1 for t in course_tokens if t in low)
    mentions = len(re.findall(re.escape(target.university_name.lower()), low))
    score = min(10, 2 + uni_hits * 2 + course_hits + max(0, mentions - 1))
    if mentions == 0:
        score = min(score, 3)
        note = "University is barely engaged with; fit reads generic."
    elif mentions == 1:
        note = "Named once but fit could tie student goals to specific program features."
    else:
        note = "Program engagement present."
    return score, note



def _motivation_goals(text: str) -> tuple:
    low = text.lower()
    goal_cues = ["goal", "aspire", "plan to", "intend", "career", "after graduation",
                 "long term", "long-term", "short term", "short-term"]
    hits = sum(1 for c in goal_cues if c in low)
    paragraphs = split_paragraphs(text)
    goals_in_latter_half = any(
        c in " ".join(paragraphs[len(paragraphs) // 2:]).lower()
        for c in goal_cues
    )
    score = min(10, 3 + hits * 2 + (2 if goals_in_latter_half else 0))
    note = "" if goals_in_latter_half else "Goals should appear in the latter half as the narrative close."
    return min(score, 10), note


def _coherence(text: str) -> tuple:
    paragraphs = [p for p in split_paragraphs(text) if p.strip()]
    n = len(paragraphs)
    words = word_count(text) or 1
    largest = max((word_count(p) for p in paragraphs), default=0)
    score = 8
    notes = []
    if not (3 <= n <= 9):
        score -= 3
        notes.append(f"{n} paragraphs is outside the usual 4-8 structure.")
    if largest > words * 0.4:
        score -= 3
        notes.append("One paragraph dominates the essay; rebalance.")
    return max(1, score), "; ".join(notes)


def _requirement_compliance(text: str, target: UniversityTarget) -> tuple:
    prompt = target.specific_prompt
    if not prompt:
        from .rules import effective_word_target

        # Country default applies even without an explicit limit: a 299-word
        # draft against a ~900-word US target is not "compliant".
        limit = effective_word_target(target)
        words = word_count(text)
        ratio = words / limit if limit else 1.0
        if 0.85 <= ratio <= 1.15:
            return 9, f"Word count within tolerance of the ~{limit}-word target."
        if 0.6 <= ratio <= 1.3:
            return 6, f"{words} words against a ~{limit}-word target -- {'add specific detail' if ratio < 1 else 'trim'} to land closer."
        return 3, f"{words} words against a ~{limit}-word target -- far {'under' if ratio < 1 else 'over'}; add real specifics from your answers rather than padding." 
    # Content-word coverage of the official prompt.
    stop = {"the", "and", "for", "with", "your", "you", "how", "what", "why",
            "describe", "explain", "please", "statement", "purpose"}
    keywords = [
        w.lower() for w in re.findall(r"[A-Za-z]{5,}", prompt) if w.lower() not in stop
    ][:10]
    low = text.lower()
    covered = sum(1 for k in keywords if k in low)
    ratio = covered / len(keywords) if keywords else 1.0
    score = 10 if ratio >= 0.8 else 7 if ratio >= 0.5 else 4
    missing = [k for k in keywords if k not in low][:5]
    note = "" if not missing else f"Prompt topics possibly unaddressed: {', '.join(missing)}."
    return score, note


def assess(
    sop_text: str,
    target: UniversityTarget,
    answers: Optional[StudentAnswers] = None,
    evidence_coverage_ratio: Optional[float] = None,
    placeholder_count: int = 0,
) -> CriticReport:
    """
    Full critique. `evidence_coverage_ratio` comes from services.evidence;
    pass it when the caller has already extracted evidence.
    """
    scores: List[DimensionScore] = []

    spec_score, spec_note = _specificity(sop_text)
    scores.append(DimensionScore("specificity", spec_score, spec_note))

    gen_score, gen_hits = _genericness(sop_text)
    scores.append(DimensionScore(
        "genericness", gen_score,
        "" if not gen_hits else f"Cliche/AI-sounding phrases found: {', '.join(gen_hits[:4])}.",
    ))

    fit_score, fit_note = _program_fit(sop_text, target)
    scores.append(DimensionScore("program_fit", fit_score, fit_note))

    mg_score, mg_note = _motivation_goals(sop_text)
    scores.append(DimensionScore("motivation_goals", mg_score, mg_note))

    coh_score, coh_note = _coherence(sop_text)
    scores.append(DimensionScore("coherence", coh_score, coh_note))

    req_score, req_note = _requirement_compliance(sop_text, target)
    scores.append(DimensionScore("requirement_compliance", req_score, req_note))

    if evidence_coverage_ratio is None:
        evidence_coverage_ratio = 0.5  # unknown is neutral, not perfect
    ev_score = max(1, min(10, round(evidence_coverage_ratio * 10)))
    ev_note = (
        f"{round(evidence_coverage_ratio * 100)}% of extracted experiences are represented."
        if answers is not None else ""
    )
    scores.append(DimensionScore("evidence", ev_score, ev_note))

    from .humanlike import analyze as _humanlike

    hl = _humanlike(sop_text)
    scores.append(DimensionScore(
        "human_likeness", max(1, round(hl.score / 10)),
        "; ".join(hl.notes[:2])))

    hon_score = max(1, 10 - placeholder_count * 2)
    scores.append(DimensionScore(
        "completeness_honesty", hon_score,
        "" if placeholder_count == 0 else f"{placeholder_count} bracketed placeholders remain -- fill or ask for the real facts.",
    ))

    overall = round(sum(_WEIGHTS[d.name] * d.score for d in scores) * 10)
    # Length floor: empty/near-empty text previously scored 62 from
    # default-positive dimensions. Scale by substance present.
    words = word_count(sop_text)
    if words < 300:
        overall = round(overall * words / 300)
    # Repetition/keyword-stuffing cap: repeating the university+goal cues
    # 80x previously scored 68 "Good". Low lexical diversity at length is
    # spam, not quality.
    # Length cap: a draft at a third of its target cannot be "Strong"
    # however clean the prose (299 vs ~900 previously scored 82).
    from .rules import effective_word_target as _ewt

    _limit = _ewt(target)
    if _limit and words:
        _ratio = words / _limit
        if _ratio < 0.5:
            overall = min(overall, 64)
        elif _ratio < 0.75:
            overall = min(overall, 79)
    tokens = re.findall(r"[a-z']+", sop_text.lower())
    if len(tokens) >= 100 and len(set(tokens)) / len(tokens) < 0.35:
        overall = min(overall, 40)
        scores.append(DimensionScore(
            "repetition", 2,
            "Heavy repetition / keyword stuffing -- rewrite in your own varied words."))
        # keep the documented 8-dimension shape: fold into genericness note
        scores.pop()
        for d in scores:
            if d.name == "genericness":
                d.score = min(d.score, 3)
                d.note = (d.note + " Heavy repetition / keyword stuffing detected.").strip()
    weaknesses = [
        d.note for d in sorted(scores, key=lambda x: x.score) if d.score < 7 and d.note
    ]
    verdict = (
        "Strong" if overall >= 80 else
        "Good" if overall >= 65 else
        "Needs work" if overall >= 45 else
        "Weak draft -- regenerate with more student input"
    )
    return CriticReport(dimensions=scores, overall=overall,
                        verdict=verdict, weaknesses=weaknesses)


def revision_instruction(report: CriticReport) -> str:
    """Builds one targeted revision instruction from the weakest dimensions."""
    if not report.weaknesses:
        return ""
    return ("Improve only these specific problems, changing nothing else: "
            + "; ".join(report.weaknesses[:4]) + ".")
