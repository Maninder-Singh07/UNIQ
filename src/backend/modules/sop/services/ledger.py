"""
Evidence Ledger (SOP research V2, P0).

Every sentence of a draft is traced to a source the student can defend:
one of their own answers, the university/course target they chose, or an
entity verified on an official programme page during research. A sentence
that makes a material factual claim (a number, a year, a named entity, an
achievement) with no matching source is flagged `unsupported` -- never
silently softened. Sentences with no material claim (motivation, goals,
transitions) are `judgement`: the student's own view, nothing to trace.

Deterministic and LLM-free, like factcheck: token overlap against each
source field, plus hard checks that every number/year and named entity in
the sentence exists in some source. The grounding gate passes only when
zero material sentences are unsupported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from typing import Dict, List, Optional, Set, Tuple

from ..domain.models import StudentAnswers, UniversityTarget
from ..utils.text import split_sentences

#: Answer field -> label shown to the student as the sentence's source.
FIELD_LABELS: Dict[str, str] = {
    "current_education": "Your education",
    "academic_achievements": "Your achievements",
    "why_this_field": "Why this field (your answer)",
    "why_this_university": "Why this university (your answer)",
    "work_experience": "Your work experience",
    "research_or_projects": "Your projects / research",
    "extracurriculars": "Your extracurriculars",
    "knowledge_gap": "Your knowledge gap (your answer)",
    "gap_explanation": "Your gap explanation",
    "contribution": "Your contribution (your answer)",
    "challenges_overcome": "Challenges you described",
    "unique_strengths": "Your strengths (your answer)",
    "career_goals_short_term": "Your short-term goal",
    "career_goals_long_term": "Your long-term goal",
    "anything_else": "Your extra notes",
}

_STOPWORDS = {
    "this", "that", "with", "from", "have", "were", "when", "during",
    "after", "before", "their", "them", "then", "also", "into", "over",
    "under", "about", "which", "while", "there", "would", "could",
    "should", "because", "through", "between", "within", "without",
    "being", "where", "these", "those", "other", "more", "most", "such",
    "than", "then", "will", "want", "hope", "plan", "aim", "seek",
    "university", "programme", "program", "course", "degree", "master",
    "bachelor", "student", "students", "study", "studies", "field",
}

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
# Spelled-out quantities ("forty percent", "three papers") are material
# claims too; digit-only checking was a ledger bypass. A number word only
# counts when paired with a unit/count noun or percent, so ordinary prose
# ("one clear limit") is not flagged.
_NUMBER_WORDS = (
    "two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    "thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
    "thousand|million")
_SPELLED_NUMBER_RE = re.compile(
    r"\b(?:" + _NUMBER_WORDS + r")(?:[- ](?:" + _NUMBER_WORDS + r"))?\s+"
    r"(?:percent|per cent|students|users|papers|publications|projects|"
    r"years|months|weeks|days|hours|members|teams|countries|"
    r"universities|companies|clients|records|requests|downloads)\b",
    re.IGNORECASE,
)
# First-person achievement claims need a source even without numbers or
# entities ("I published...", "my team won..."). Rhetorical transitions
# ("What I have built says more than any summary", "what that experience
# taught me") are not claims and must not false-flag: the verb has to be
# claimed directly by I/we/my team, not summarised in a what-clause.
_CLAIM_RE = re.compile(
    r"(?<!what )\b(?:i|we|my team)\s+(?:have\s+|had\s+|also\s+)?"
    r"(built|created|developed|designed|implemented|published|won|"
    r"ranked|led|launched|shipped|deployed|founded|presented|completed|"
    r"graduated|scored|achieved|interned|worked|researched|authored|"
    r"patented|raised|managed|taught|mentored|volunteered|organised|"
    r"organized|competed|participated|contributed|secured|received|"
    r"earned|improved|reduced|increased|automated|trained|tested|"
    r"measured|analysed|analyzed|collaborated|assisted|supported|"
    # Past/habit claims generic expansion used to assert un-supplied:
    # planned the move/cost, checked modules, read around the gap,
    # documented decisions, stayed to debug. Judgement/intention
    # ("I will prepare", "I intend to") stays non-material.
    r"planned|prepared|checked|documented|stayed|read)\b"
    r"|\b(?:was|were)\s+(awarded|selected|ranked|chosen)\b"
    r"|\bmy\s+(?:project|system|app|application|model|tool|work)\s+"
    r"(?:won|reduced|improved|increased|achieved|reached|served|"
    r"handled|processed|cut|saved)\b"
    r"|\b(?:a|my|the)\s+track record\b"
    r"|\bI\s+(?:always|usually|regularly|prepare|document|stay)\b"
    r"|\bI\s+(?:am|have been)\s+the\s+(?:student|person)\s+who\b",
    re.IGNORECASE,
)
# Mid-sentence capitalised phrases = named entities (same heuristic family
# as factcheck; sentence-initial words are not entities).
_ENTITY_RE = re.compile(
    r"(?<=[a-z,;] )\b([A-Z][a-z]{3,}(?:\s+[A-Z][A-Za-z]+){0,2})\b")
_GENERIC_ENTITIES = {
    "artificial intelligence", "machine learning", "deep learning",
    "data science", "computer science", "software engineering",
    "natural language processing", "computer vision",
    "information technology", "statement of purpose",
}
# Overlap at/above this fraction of the sentence's content tokens counts
# as traced to that source. Paraphrase drops exact tokens, so the bar is
# deliberately below half; numbers/entities are checked separately and
# hard, which is where invention actually hurts.
_OVERLAP_THRESHOLD = 0.30


@dataclass
class LedgerEntry:
    index: int
    sentence: str
    status: str  # supported | unsupported | judgement
    source_label: Optional[str] = None
    source_excerpt: Optional[str] = None
    flags: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "sentence": self.sentence,
            "status": self.status,
            "source_label": self.source_label,
            "source_excerpt": self.source_excerpt,
            "flags": list(self.flags),
        }


@dataclass
class EvidenceLedger:
    entries: List[LedgerEntry] = dc_field(default_factory=list)

    @property
    def supported(self) -> int:
        return sum(1 for e in self.entries if e.status == "supported")

    @property
    def unsupported(self) -> int:
        return sum(1 for e in self.entries if e.status == "unsupported")

    @property
    def judgement(self) -> int:
        return sum(1 for e in self.entries if e.status == "judgement")

    @property
    def passed(self) -> bool:
        """Grounding gate: no material claim without a source."""
        return self.unsupported == 0

    def to_dict(self) -> dict:
        return {
            "entries": [e.to_dict() for e in self.entries],
            "supported": self.supported,
            "unsupported": self.unsupported,
            "judgement": self.judgement,
            "total": len(self.entries),
            "passed": self.passed,
        }


def _tokens(text: str) -> Set[str]:
    return {
        w for w in re.findall(r"[a-z][a-z+#.\-]{3,}", (text or "").lower())
        if w not in _STOPWORDS
    }


def _sources(
    answers: StudentAnswers,
    target: Optional[UniversityTarget],
    verified_entities: Optional[Set[str]],
) -> List[Tuple[str, str]]:
    """(label, text) pairs a sentence may trace to, in priority order."""
    out: List[Tuple[str, str]] = []
    data = answers.to_dict()
    for key, label in FIELD_LABELS.items():
        value = data.get(key)
        if value and str(value).strip():
            out.append((label, str(value).strip()))
    if target is not None:
        target_text = " ".join(
            p for p in (target.university_name, target.course_name,
                        target.country or "", target.degree_level or "")
            if p)
        if target_text.strip():
            out.append(("University and course you chose", target_text))
    if verified_entities:
        out.append((
            "Official programme page (verified)",
            " ".join(sorted(verified_entities)),
        ))
    return out


def _best_excerpt(source_text: str, sentence_tokens: Set[str]) -> str:
    """The source sentence sharing most content tokens, for tap-to-source."""
    parts = split_sentences(source_text) or [source_text]
    best = max(parts, key=lambda p: len(_tokens(p) & sentence_tokens))
    best = best.strip()
    return best[:240] + ("..." if len(best) > 240 else "")


def build_ledger(
    sop_text: str,
    answers: StudentAnswers,
    target: Optional[UniversityTarget] = None,
    verified_entities: Optional[Set[str]] = None,
) -> EvidenceLedger:
    sources = _sources(answers, target, verified_entities)
    source_tokens = [(label, text, _tokens(text)) for label, text in sources]
    all_source_text = " ".join(text for _, text in sources).lower()
    source_numbers = {
        round(float(n), 4) for n in _NUMBER_RE.findall(all_source_text)
    }
    allowed_words = set(re.findall(r"[a-z0-9+#.\-]+", all_source_text))

    ledger = EvidenceLedger()
    sentences: List[str] = []
    for para in [p.strip() for p in (sop_text or "").split("\n\n") if p.strip()]:
        sentences.extend(split_sentences(para) or [para])

    for index, sentence in enumerate(sentences):
        tokens = _tokens(sentence)
        flags: List[str] = []

        # Hard checks: numbers and named entities must exist in a source.
        for raw in _NUMBER_RE.findall(sentence):
            if round(float(raw), 4) not in source_numbers:
                flags.append(f"Number {raw} is not in your answers.")
        for match in _ENTITY_RE.findall(sentence):
            entity = match.strip()
            low = entity.lower()
            if low in _GENERIC_ENTITIES:
                continue
            if all(w in allowed_words for w in low.split()):
                continue
            flags.append(f"'{entity}' is not in your answers or the "
                         f"verified programme page.")

        # Best-overlap source.
        best_label: Optional[str] = None
        best_text: Optional[str] = None
        best_ratio = 0.0
        if tokens:
            for label, text, src_tokens in source_tokens:
                ratio = len(tokens & src_tokens) / len(tokens)
                if ratio > best_ratio:
                    best_ratio, best_label, best_text = ratio, label, text

        for spelled in _SPELLED_NUMBER_RE.findall(sentence):
            if spelled.lower() not in all_source_text:
                flags.append(
                    f"Quantity '{spelled}' is not in your answers.")
        material = bool(flags) or bool(_CLAIM_RE.search(sentence)) \
            or bool(_NUMBER_RE.search(sentence)) \
            or bool(_SPELLED_NUMBER_RE.search(sentence))
        traced = best_ratio >= _OVERLAP_THRESHOLD

        if flags:
            status = "unsupported"
        elif traced:
            status = "supported"
        elif material:
            status = "unsupported"
            flags.append("This claim does not trace to any answer you gave.")
        else:
            status = "judgement"

        ledger.entries.append(LedgerEntry(
            index=index,
            sentence=sentence,
            status=status,
            source_label=best_label if status == "supported" else None,
            source_excerpt=(
                _best_excerpt(best_text, tokens)
                if status == "supported" and best_text else None
            ),
            flags=flags,
        ))
    return ledger


def strip_unsupported_sentences(
    sop_text: str,
    answers: StudentAnswers,
    target: Optional[UniversityTarget] = None,
    verified_entities: Optional[Set[str]] = None,
) -> Tuple[str, List[str]]:
    """Remove every unsupported sentence; return (clean_text, removed).

    This is the enforcement half of the ledger: a draft with invented
    numbers/projects must not ship with only a warning. Paragraph
    structure is preserved; paragraphs left empty are dropped.
    """
    ledger = build_ledger(sop_text, answers, target, verified_entities)
    removed = [e.sentence for e in ledger.entries
               if e.status == "unsupported"]
    if not removed:
        return sop_text, []
    bad = set(removed)
    kept_paras: List[str] = []
    for para in [p.strip() for p in (sop_text or "").split("\n\n")
                 if p.strip()]:
        kept = [sent for sent in (split_sentences(para) or [para])
                if sent not in bad]
        if kept:
            kept_paras.append(" ".join(kept))
    return "\n\n".join(kept_paras), removed
