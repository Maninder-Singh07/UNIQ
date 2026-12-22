"""Human-likeness analysis for SOP drafts.

Calibrated 22 Dec 2026 from real SOP/essay collections analysed in
aggregate only (no text copied into UniQ):
  - Samir001/SOP-summary (HuggingFace, license "other"): 40 SOPs.
    NOTE: heavily AI-flavoured (delve in 14/40, esteemed 20/40,
    "in conclusion" 21/40) -- used as a NEGATIVE signal source for
    phrases real committees now read as machine-written, not as gold.
  - Atharva1244/college_essays (HuggingFace, no license stated):
    49 usable essays, aggregate statistics only.
  - cs-sop.org (CC BY-NC-SA, author copyright): admitted CS PhD SOP
    database structure/opening patterns; not bulk-copied.
  - University guidance: Cornell, Berkeley, MIT EECS annotated
    examples, Purdue OWL (principles already in knowledge_data).

Observed real-writing statistics:
  sentence length mean ~16-22 words, burstiness (CV) median ~0.40-0.43,
  7-18% of sentences <=8 words, ~19% >=30 words (graduate SOPs),
  "I" starts ~30% of sentences, "however" is the common transition
  while "furthermore/moreover" are rare (1-9 of 40 docs).

This is a style diagnostic, never an AI-detector verdict and never
an admission probability.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field as dc_field
from typing import Dict, List

# Phrases that read as machine-written to admissions readers in 2026.
AI_PHRASES = (
    "delve", "tapestry", "realm of", "pivotal", "underscore", "showcase",
    "leverage", "utilize", "esteemed", "cutting-edge", "state-of-the-art",
    "in conclusion", "it is important to note", "plays a crucial role",
    "ever-evolving", "rapidly evolving", "in today's fast-paced",
    "in today's rapidly", "world-class", "dream university",
    "passionate about", "since childhood", "from a young age",
    "i have always been", "i am writing to express", "my name is",
    "furthermore", "moreover", "additionally", "testament to",
    "landscape of", "foster a", "holistic approach", "synergy",
    "revolutionize", "transformative journey", "academic journey",
    "embark on", "unique opportunity", "prestigious institution",
    "renowned faculty", "vibrant community", "make full use of it",
    "deliberate next step", "strongest evidence of my readiness",
    "bridge the gap", "bridging the gap", "ignite", "seamless",
    "at the intersection of", "firmly believe", "meaningful impact",
    "testament", "holistic", "in media res", "cutting edge",
)
OVERCONFIDENT_PHRASES = (
    "i am confident", "i'm confident", "undoubtedly", "without doubt",
    "perfect fit", "ideal candidate", "perfect candidate",
    "will certainly", "guaranteed", "best possible", "unmatched",
)
GENERIC_PHRASES = (
    "hardworking", "team player", "quick learner", "detail-oriented",
    "strong communication skills", "problem-solving skills",
    "valuable experience", "great opportunity", "excellent program",
    "best university", "bright future", "make a difference",
    "positive impact", "contribute to society",
)


@dataclass
class HumanlikeReport:
    score: int = 0  # 0-100 style diagnostic only
    burstiness: float = 0.0
    mean_sentence_words: float = 0.0
    short_sentence_share: float = 0.0
    i_start_share: float = 0.0
    ai_phrase_hits: List[str] = dc_field(default_factory=list)
    generic_hits: List[str] = dc_field(default_factory=list)
    overconfident_hits: List[str] = dc_field(default_factory=list)
    redundant_paragraphs: List[int] = dc_field(default_factory=list)
    notes: List[str] = dc_field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "score": self.score,
            "burstiness": round(self.burstiness, 3),
            "mean_sentence_words": round(self.mean_sentence_words, 1),
            "short_sentence_share": round(self.short_sentence_share, 3),
            "i_start_share": round(self.i_start_share, 3),
            "ai_phrase_hits": self.ai_phrase_hits,
            "generic_hits": self.generic_hits,
            "overconfident_hits": self.overconfident_hits,
            "redundant_paragraphs": self.redundant_paragraphs,
            "notes": self.notes,
        }


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "")
            if len(s.split()) > 2]


def analyze(text: str) -> HumanlikeReport:
    text = text or ""
    low = text.lower()
    sents = _sentences(text)
    report = HumanlikeReport()
    if len(sents) < 4:
        report.notes.append("Too short to judge voice; add real detail.")
        return report
    lens = [len(s.split()) for s in sents]
    mean = statistics.mean(lens)
    report.mean_sentence_words = mean
    report.burstiness = (statistics.pstdev(lens) / mean) if mean else 0.0
    report.short_sentence_share = sum(1 for l in lens if l <= 8) / len(lens)
    starts = []
    for s in sents:
        w = re.findall(r"[A-Za-z']+", s)
        if w:
            starts.append(w[0].lower())
    report.i_start_share = (starts.count("i") / len(starts)) if starts else 0.0
    report.ai_phrase_hits = [p for p in AI_PHRASES if p in low]
    if re.search(r"\bnot only\b[^.!?]{0,120}\bbut also\b", low):
        report.ai_phrase_hits.append("not only ... but also")
    report.overconfident_hits = [p for p in OVERCONFIDENT_PHRASES if p in low]
    report.generic_hits = [p for p in GENERIC_PHRASES if p in low]

    score = 100.0
    # Burstiness: real median CV ~0.40. Uniform rhythm = machine tell.
    if report.burstiness < 0.25:
        score -= 25
        report.notes.append(
            "Sentence lengths are too uniform; mix short plain sentences "
            "with longer evidence sentences.")
    elif report.burstiness < 0.32:
        score -= 12
        report.notes.append("Sentence rhythm is fairly uniform; vary it.")
    elif report.burstiness > 0.75:
        score -= 8
        report.notes.append("Sentence rhythm is erratic; tighten long ones.")
    if mean > 28:
        score -= 12
        report.notes.append("Sentences average very long; split some.")
    elif mean < 11:
        score -= 8
        report.notes.append("Sentences average very short; add depth.")
    if report.short_sentence_share == 0 and len(sents) >= 10:
        score -= 8
        report.notes.append(
            "No short sentences; real SOPs use plain short lines for emphasis.")
    if report.i_start_share > 0.5:
        score -= 10
        report.notes.append(
            "Over half the sentences start with 'I'; vary sentence openings.")
    elif report.i_start_share < 0.08:
        score -= 6
        report.notes.append(
            "Almost no first-person sentences; committees want your voice.")
    # Mechanical transitions at paragraph starts.
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    mech = sum(1 for p in paras
               if re.match(r"(furthermore|moreover|additionally|in conclusion)\b",
                           p.lower()))
    if mech:
        score -= 6 * mech
        report.notes.append(
            "Paragraphs open with mechanical transitions "
            "(Furthermore/Moreover/In conclusion).")
    score -= min(36, 9 * len(report.ai_phrase_hits))
    if report.ai_phrase_hits:
        report.notes.append(
            "AI-sounding phrases: " + ", ".join(report.ai_phrase_hits[:5]) + ".")
    score -= min(18, 6 * len(report.generic_hits))
    if report.generic_hits:
        report.notes.append(
            "Generic claims without evidence: "
            + ", ".join(report.generic_hits[:4]) + ".")
    # Swap test (basic): university-fit specificity is scored by critic;
    # here flag generic praise density.
    praise = len(re.findall(
        r"\b(excellent|outstanding|prestigious|renowned|esteemed|"
        r"world-class|top-ranked)\b", low))
    if praise >= 3:
        score -= 10
        report.notes.append(
            "Heavy generic praise; name specific modules/labs instead "
            "(swap test).")
    # Evidence density: real admitted SOPs carry roughly one concrete
    # metric/named entity per 40 words; far below reads as generic.
    metrics = len(re.findall(r"\d", text)) + len(
        re.findall(r"\b[A-Z][a-z]{2,}\b", text))
    words_all = len(text.split()) or 1
    if words_all >= 250 and metrics / words_all < 1 / 60:
        score -= 8
        report.notes.append(
            "Low evidence density; aim for a number or named project/tool "
            "roughly every 40 words.")
    long_paras = [p for p in paras if len(p.split()) >= 60]
    if long_paras and not any(
            len(sent.split()) < 9
            for p in long_paras for sent in _sentences(p)):
        score -= 6
        report.notes.append(
            "No short (<9 word) sentence in long paragraphs; real SOPs "
            "break rhythm with plain short lines.")
    if report.overconfident_hits:
        score -= min(15, 5 * len(report.overconfident_hits))
        report.notes.append(
            "Overstated confidence (" + ", ".join(report.overconfident_hits[:3])
            + "); admitted SOPs sound understated -- let evidence carry it.")
    # Every paragraph must add new information: flag paragraphs whose
    # content words mostly repeat earlier paragraphs.
    _stop = set("the and for with that this from have has had were was are "
                "will would could should into their there which when what "
                "about after before because through during between under "
                "over more most other some such than then them they been "
                "also very just like make made using used work".split())
    seen_words = set()
    for idx, para in enumerate(paras):
        content = {w for w in re.findall(r"[a-z]{4,}", para.lower())
                   if w not in _stop}
        if idx > 0 and len(para.split()) >= 30 and content:
            novel = len(content - seen_words) / len(content)
            if novel < 0.35:
                report.redundant_paragraphs.append(idx + 1)
        seen_words |= content
    if report.redundant_paragraphs:
        score -= min(18, 6 * len(report.redundant_paragraphs))
        report.notes.append(
            "Paragraph(s) " + ", ".join(map(str, report.redundant_paragraphs))
            + " add little new information; every paragraph must move "
              "the story forward or be cut.")
    words = len(text.split())
    if words < 120:
        score = min(score, 60)
        report.notes.append("Very short draft; voice cannot carry an SOP yet.")
    elif words < 250:
        score = min(score, 82)
    report.score = max(0, min(100, round(score)))
    return report
