"""Blind-reader checks for SOP drafts (Claude SOP input, 22 Dec 2026).

Deterministic, offline, no LLM judge:
  - overlap_check: exact 6-8 word sequences shared with a reference
    corpus (real SOPs the agent learned patterns from). Any 6+ word
    verbatim run is copying, not style -- rewrite it.
  - unsupported_claims: claims in the draft with no support in the
    student's answers / target / verified entities (via factcheck).
  - blind_reader_score: specificity / truthfulness / fit scored from
    the text + supplied facts only -- no name, no identity, no
    admission probability. Theme-vs-date structure and whether named
    faculty/programme features connect back to the student's own
    background feed the fit score.

Style diagnostic only; never an AI-detector or admission verdict.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

from ..domain.models import StudentAnswers, UniversityTarget
from .factcheck import check_facts
from .humanlike import analyze as humanlike_analyze

_WORD_RE = re.compile(r"[a-z0-9']+")
# Chronology scaffolding: a draft organised by date, not by theme.
_DATE_MARKERS = re.compile(
    r"\b(in|during|since|from|by)\s+(19|20)\d{2}\b|"
    r"\b(first|second|third|fourth)\s+year\b|"
    r"\bthen i\b|\bafter that\b|\bafterwards\b|\bsubsequently\b", re.I)
# Theme linking: experiences tied to a question/gap, not a timeline.
_THEME_MARKERS = re.compile(
    r"\b(this (raised|left|posed)|the (question|problem|gap)|"
    r"what i (still|do not|don't) (know|understand)|"
    r"that (failure|result|bottleneck)|led me to ask|"
    r"the same (problem|question)|in both|across both)\b", re.I)
_FACULTY_RE = re.compile(
    r"\b(Prof\.?|Professor|Dr\.?)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?")
_STOP = {"the", "and", "for", "with", "that", "this", "from", "have",
         "will", "your", "their", "which", "about", "into", "over"}


def _words(text: str) -> List[str]:
    return _WORD_RE.findall((text or "").lower())


def overlap_check(text: str, corpus: Iterable[str],
                  min_n: int = 6, max_n: int = 8) -> Dict[str, Any]:
    """Exact shared word sequences (6-8 words) vs a reference corpus.

    Returns maximal matches only (an 8-word hit is not also reported
    as its 6/7-word sub-sequences). Empty corpus -> no hits, stated.
    """
    draft = _words(text)
    corpus = list(corpus or [])
    hits: List[Dict[str, Any]] = []
    if len(draft) >= min_n and corpus:
        index: Dict[tuple, int] = {}
        for src, doc in enumerate(corpus):
            words = _words(doc)
            for n in range(min_n, max_n + 1):
                for i in range(len(words) - n + 1):
                    index.setdefault(tuple(words[i:i + n]), src)
        i = 0
        while i <= len(draft) - min_n:
            matched = 0
            for n in range(min(max_n, len(draft) - i), min_n - 1, -1):
                if tuple(draft[i:i + n]) in index:
                    matched = n
                    break
            if matched:
                hits.append({
                    "phrase": " ".join(draft[i:i + matched]),
                    "words": matched,
                    "corpus_index": index[tuple(draft[i:i + matched])],
                })
                i += matched
            else:
                i += 1
    return {"hits": hits, "checked_against": len(corpus),
            "clean": not hits}


def unsupported_claims(
    text: str, answers: StudentAnswers, target: UniversityTarget,
    verified_entities: Optional[Set[str]] = None,
) -> List[Dict[str, str]]:
    """Every draft claim the supplied facts do not support, as a list
    the student must verify, source, or delete before submitting."""
    report = check_facts(text, answers, target,
                         verified_entities=verified_entities)
    return [i.to_dict() for i in report.issues
            if i.type in ("unverifiable", "contradiction")]


def _background_terms(answers: StudentAnswers) -> Set[str]:
    blob = " ".join(v for v in answers.to_dict().values() if v)
    return {w for w in _words(blob) if len(w) >= 5 and w not in _STOP}


def blind_reader_score(
    text: str, answers: StudentAnswers, target: UniversityTarget,
    verified_entities: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Specificity / truthfulness / fit, 0-100 each, text-only."""
    text = text or ""
    words = len(text.split()) or 1
    notes: List[str] = []

    # Specificity: concrete metrics/named entities + humanlike evidence.
    metrics = len(re.findall(r"\d", text))
    proper = len(re.findall(r"\b[A-Z][a-z]{2,}\b", text))
    density = (metrics + proper) / words
    specificity = 90 if density >= 0.12 else 70 if density >= 0.07 \
        else 50 if density >= 0.04 else 30
    hl = humanlike_analyze(text)
    specificity = round(0.6 * specificity + 0.4 * hl.score)
    if words < 120:
        specificity = min(specificity, 55)  # too thin to evidence much
    if specificity < 50:
        notes.append("Blind reader sees few concrete details to hold onto.")

    # Truthfulness: unsupported claims and contradictions cost most.
    claims = unsupported_claims(text, answers, target, verified_entities)
    contradictions = [c for c in claims if c["type"] == "contradiction"]
    truthfulness = max(0, 100 - 25 * len(contradictions)
                       - 10 * (len(claims) - len(contradictions)))
    if claims:
        notes.append(
            f"{len(claims)} unsupported claim(s) to verify or delete: "
            + ", ".join(c["claim"] for c in claims[:4]) + ".")

    # Fit: university engaged + faculty/features tied to background +
    # theme-linked structure rather than a date-by-date chronology.
    low = text.lower()
    fit = 20
    if target.university_name.lower() in low:
        fit += 25
    else:
        notes.append("University never named; fit cannot be judged.")
    if target.course_name.lower() in low:
        fit += 15
    faculty = _FACULTY_RE.findall(text)
    background = _background_terms(answers)
    if faculty:
        paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
        connected = any(
            _FACULTY_RE.search(p)
            and len(set(_words(p)) & background) >= 2
            for p in paras)
        if connected:
            fit += 20
        else:
            fit += 5
            notes.append(
                "Named faculty not connected to your own background/"
                "gap in the same paragraph -- name-dropping reads weak.")
    date_hits = len(_DATE_MARKERS.findall(text))
    theme_hits = len(_THEME_MARKERS.findall(text))
    if theme_hits >= 2:
        fit += 20
    elif theme_hits == 1:
        fit += 10
    if date_hits >= 4 and theme_hits == 0:
        fit -= 15
        notes.append(
            "Organised by date, not theme: link experiences to the "
            "question/gap they raised instead of a timeline.")
    fit = max(0, min(100, fit))

    overall = round((specificity + truthfulness + fit) / 3)
    return {
        "specificity": specificity,
        "truthfulness": truthfulness,
        "fit": fit,
        "overall": overall,
        "unsupported_claims": claims,
        "faculty_mentions": len(faculty),
        "date_markers": date_hits,
        "theme_markers": theme_hits,
        "notes": notes,
    }
