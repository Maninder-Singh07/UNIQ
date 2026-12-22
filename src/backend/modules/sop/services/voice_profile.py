"""Voice-sample style profile: match the student's rhythm, not their words.

Research basis (checked 22 Dec 2026):
  - Instruction-tuned LLMs struggle to reproduce author-specific style from
    a few hundred words in-context; contrastively-trained stylometric
    representations do better (Khan et al., "Learning to Generate Text in
    Arbitrary Writing Styles", arXiv:2312.17242). UniQ cannot run STYLEMC
    on free providers, but the cheap approximation is: extract the
    stylometric features deterministically, hand the model numeric targets,
    then *score the draft against the profile* and surface the gap.
  - Few-shot style imitation beats zero-shot by a wide margin, and
    prompting strategy matters more than model size (Jemama & Kumar,
    arXiv:2509.24930); everyday-author imitation is still imperfect
    (Wang et al., EMNLP 2025 Findings). So: profile targets + a match
    diagnostic, never a promise of "sounds exactly like you".

Privacy/copying guardrails:
  - The raw sample is never stored, returned, or sent to the LLM. Only
    aggregate statistics and single-word sentence openers leave this module.
  - No phrases are extracted, so there is nothing to copy verbatim; the
    prompt block also forbids reusing sample content/facts.
  - The sample must be the student's own writing (enforced by UI copy, not
    code -- a profile of someone else's writing would misrepresent voice,
    which several universities' AI policies explicitly prohibit).

This is a style diagnostic only -- never an AI-detector verdict and never
an admission probability (same stance as ``humanlike.py``).
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field as dc_field
from typing import Dict, List, Optional

_TRANSITIONS = ("however", "but", "so", "because", "for example",
                "in particular", "as a result", "although", "while",
                "instead", "then", "after that")
_CONTRACTION_RE = re.compile(r"\b\w+'(?:t|s|re|ve|ll|d|m)\b", re.I)
_FIRST_PERSON_RE = re.compile(r"\b(i|me|my|mine|we|our|us)\b", re.I)


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "")
            if len(s.split()) > 2]


@dataclass
class VoiceProfile:
    word_count: int = 0
    confidence: str = "insufficient"  # insufficient|low|medium|high
    mean_sentence_words: float = 0.0
    burstiness: float = 0.0
    short_sentence_share: float = 0.0   # <=8 words
    long_sentence_share: float = 0.0    # >=30 words
    i_start_share: float = 0.0
    first_person_per_100: float = 0.0
    contractions_per_100: float = 0.0
    avg_word_length: float = 0.0
    type_token_ratio: float = 0.0
    semicolons_per_100: float = 0.0
    dashes_per_100: float = 0.0
    questions_share: float = 0.0
    mean_paragraph_words: float = 0.0
    register: str = ""                  # plain|conversational|formal
    common_openers: List[str] = dc_field(default_factory=list)
    transitions_used: List[str] = dc_field(default_factory=list)
    directives: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "word_count": self.word_count,
            "confidence": self.confidence,
            "mean_sentence_words": round(self.mean_sentence_words, 1),
            "burstiness": round(self.burstiness, 3),
            "short_sentence_share": round(self.short_sentence_share, 3),
            "long_sentence_share": round(self.long_sentence_share, 3),
            "i_start_share": round(self.i_start_share, 3),
            "first_person_per_100": round(self.first_person_per_100, 1),
            "contractions_per_100": round(self.contractions_per_100, 2),
            "avg_word_length": round(self.avg_word_length, 2),
            "type_token_ratio": round(self.type_token_ratio, 3),
            "semicolons_per_100": round(self.semicolons_per_100, 2),
            "dashes_per_100": round(self.dashes_per_100, 2),
            "questions_share": round(self.questions_share, 3),
            "mean_paragraph_words": round(self.mean_paragraph_words, 1),
            "register": self.register,
            "common_openers": self.common_openers,
            "transitions_used": self.transitions_used,
            "directives": self.directives,
        }


def extract_voice_profile(sample: Optional[str]) -> VoiceProfile:
    """Aggregate stylometrics from the student's own writing sample.

    Thresholds: <100 words cannot support a profile (a few sentences give
    noise, and over-fitting to noise makes the SOP sound *less* like the
    student); 100-199 low, 200-399 medium, 400+ high confidence.
    """
    text = (sample or "").strip()
    profile = VoiceProfile(word_count=len(text.split()))
    if profile.word_count < 100:
        return profile
    profile.confidence = ("low" if profile.word_count < 200 else
                          "medium" if profile.word_count < 400 else "high")

    sents = _sentences(text)
    words = re.findall(r"[A-Za-z']+", text)
    low = text.lower()
    if sents:
        lens = [len(s.split()) for s in sents]
        mean = statistics.mean(lens)
        profile.mean_sentence_words = mean
        profile.burstiness = (statistics.pstdev(lens) / mean) if mean else 0.0
        profile.short_sentence_share = sum(1 for l in lens if l <= 8) / len(lens)
        profile.long_sentence_share = sum(1 for l in lens if l >= 30) / len(lens)
        profile.questions_share = sum(
            1 for s in sents if s.rstrip().endswith("?")) / len(sents)
        openers: Dict[str, int] = {}
        for s in sents:
            w = re.findall(r"[A-Za-z']+", s)
            if w:
                openers[w[0].lower()] = openers.get(w[0].lower(), 0) + 1
        starts = sum(openers.values()) or 1
        profile.i_start_share = openers.get("i", 0) / starts
        profile.common_openers = [
            w for w, _ in sorted(openers.items(), key=lambda kv: -kv[1])
            if w not in {"the", "a", "an", "this", "it"}][:4]
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if paras:
        profile.mean_paragraph_words = statistics.mean(
            len(p.split()) for p in paras)
    n = max(1, profile.word_count)
    profile.first_person_per_100 = 100 * len(_FIRST_PERSON_RE.findall(text)) / n
    profile.contractions_per_100 = 100 * len(_CONTRACTION_RE.findall(text)) / n
    profile.semicolons_per_100 = 100 * text.count(";") / n
    profile.dashes_per_100 = 100 * (text.count("—") + text.count(" -- ")) / n
    if words:
        profile.avg_word_length = statistics.mean(len(w) for w in words)
        profile.type_token_ratio = len({w.lower() for w in words}) / len(words)
    profile.transitions_used = [t for t in _TRANSITIONS if t in low][:5]

    # Register: contractions + first person pull conversational; long words
    # and zero contractions pull formal. Deliberately coarse -- it only
    # selects a directive, it is not a personality label.
    if profile.contractions_per_100 >= 0.8 or profile.first_person_per_100 >= 4:
        profile.register = "conversational"
    elif profile.contractions_per_100 == 0 and profile.avg_word_length >= 5.2:
        profile.register = "formal"
    else:
        profile.register = "plain"

    d: List[str] = []
    d.append(f"Target sentence length around {profile.mean_sentence_words:.0f} "
             f"words on average, with real variation (burstiness "
             f"~{profile.burstiness:.2f}): mix short plain sentences with "
             "longer evidence sentences, never uniform length.")
    if profile.short_sentence_share >= 0.08:
        d.append("This student uses short sentences (<=8 words) for "
                 "emphasis -- include a few, plainly worded.")
    if profile.long_sentence_share >= 0.15:
        d.append("This student also writes some long, layered sentences "
                 "(30+ words) -- allow a few where the evidence needs it, "
                 "but keep them readable.")
    if profile.i_start_share >= 0.25:
        d.append("About a third of their sentences start with 'I' -- that "
                 "directness is their voice; do not edit it away, but vary "
                 "the rest.")
    elif profile.i_start_share <= 0.1 and profile.first_person_per_100 > 0:
        d.append("They rarely start sentences with 'I' -- prefer subject-"
                 "first openings while keeping first person in the body.")
    if profile.register == "conversational":
        d.append("Register is conversational: occasional contractions are "
                 "natural for this student; do not formalise them away.")
    elif profile.register == "formal":
        d.append("Register is formal: no contractions, measured tone.")
    else:
        d.append("Register is plain and direct: simple verbs, no flourish.")
    if profile.semicolons_per_100 >= 0.3:
        d.append("They use semicolons; one or two are in-voice, not more.")
    if profile.transitions_used:
        d.append("Transitions they actually use: "
                 + ", ".join(profile.transitions_used)
                 + " -- prefer these over Furthermore/Moreover/Additionally.")
    profile.directives = d
    return profile


def format_voice_context(profile: VoiceProfile) -> str:
    """Prompt-ready block; empty when the sample was too thin to trust."""
    if profile.confidence == "insufficient" or not profile.directives:
        return ""
    lines = [
        f"STUDENT VOICE PROFILE (measured from {profile.word_count} words "
        f"of the student's own writing, {profile.confidence} confidence; "
        "match the rhythm and register, never copy wording, facts, or "
        "topics from the sample -- it is not provided to you):",
    ]
    lines += [f"- {d}" for d in profile.directives]
    lines.append(
        "- If a directive conflicts with the anti-cliche/banned-phrase "
        "rules, the banned-phrase rules win.")
    return "\n".join(lines)


def style_match(profile: VoiceProfile, draft_text: str) -> Dict[str, object]:
    """Contrastive diagnostic: how close is the draft's rhythm to the sample?

    Weighted distance over the same features the prompt targeted. This is
    the cheap stand-in for contrastive style scoring -- usable today as a
    student-facing note and later as a DPO/revision-loop reward signal.
    """
    draft = extract_voice_profile(draft_text)
    if profile.confidence == "insufficient":
        return {"score": None, "notes": ["No usable voice sample."]}
    if draft.word_count < 100:
        return {"score": None,
                "notes": ["Draft too short to compare voice."]}

    # (label, sample value, draft value, tolerance, weight)
    features = [
        ("sentence length", profile.mean_sentence_words,
         draft.mean_sentence_words, 6.0, 0.25),
        ("sentence-length variation", profile.burstiness,
         draft.burstiness, 0.25, 0.25),
        ("short-sentence share", profile.short_sentence_share,
         draft.short_sentence_share, 0.15, 0.15),
        ("contraction rate", profile.contractions_per_100,
         draft.contractions_per_100, 1.0, 0.15),
        ("first-person rate", profile.first_person_per_100,
         draft.first_person_per_100, 3.0, 0.20),
    ]
    penalty, notes = 0.0, []
    for label, want, got, tol, weight in features:
        dist = min(1.0, abs(want - got) / tol) if tol else 0.0
        penalty += weight * dist
        if dist >= 0.6:
            notes.append(
                f"Draft {label} ({got:.2f}) differs from your sample "
                f"({want:.2f}) -- edit toward your own rhythm.")
    score = round(100 * (1 - penalty))
    if not notes:
        notes.append("Draft rhythm is close to your writing sample.")
    return {"score": score, "notes": notes,
            "draft": {"mean_sentence_words": round(draft.mean_sentence_words, 1),
                      "burstiness": round(draft.burstiness, 3)}}
