"""
Pure text helpers shared by the generation and revision engines.

These were previously private helpers scattered inside the monolithic
`llm_engine.py`. Extracting them here means they're independently testable and
reusable, and it keeps the generator/reviser modules focused on SOP structure
rather than string mechanics.

Nothing here knows about SOPs specifically -- it's all generic prose handling.
"""

from __future__ import annotations

import re
from typing import List, Optional

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_TERMINATORS = (".", "!", "?")


def first_nonempty(*values: Optional[str], default: str = "") -> str:
    """Returns the first value that has real content, else `default`."""
    for value in values:
        if value and value.strip():
            return value.strip()
    return default


def ensure_period(text: str) -> str:
    """Guarantees terminal punctuation so fragments can be concatenated safely."""
    text = (text or "").strip()
    if text and not text.endswith(_TERMINATORS):
        text += "."
    return text


def join_sentences(*parts: Optional[str]) -> str:
    """Joins non-empty fragments into clean, period-separated sentences."""
    cleaned: List[str] = []
    for part in parts:
        if not part:
            continue
        part = part.strip()
        if not part:
            continue
        if not part.endswith(_TERMINATORS):
            part += "."
        cleaned.append(part)
    return " ".join(cleaned)


def word_count(text: str) -> int:
    return len((text or "").split())


def split_paragraphs(text: str) -> List[str]:
    """Splits on blank lines, dropping empties. The canonical paragraph model."""
    return [p for p in (text or "").split("\n\n") if p.strip()]


def join_paragraphs(paragraphs: List[str]) -> str:
    return "\n\n".join(p for p in paragraphs if p and p.strip())


def split_sentences(text: str) -> List[str]:
    """
    Naive sentence splitter (punctuation + whitespace).

    Good enough for trimming prose at a clean boundary; it will split on
    abbreviations like "Ph.D." too, which is acceptable here because the only
    consumer is length trimming, where an early cut is harmless.
    """
    return [s for s in _SENTENCE_END.split((text or "").strip()) if s.strip()]


def truncate_at_sentence(text: str, max_words: int) -> str:
    """
    Trims `text` to at most `max_words`, cutting at a sentence boundary.

    Falls back to a hard word cut (with punctuation added) only when even the
    first sentence exceeds the budget -- so the result never dangles
    mid-sentence, which was a real defect in the original implementation.
    """
    if max_words <= 0:
        return ""
    words = (text or "").split()
    if len(words) <= max_words:
        return (text or "").strip()

    kept: List[str] = []
    used = 0
    for sentence in split_sentences(text):
        n = len(sentence.split())
        if used + n > max_words:
            break
        kept.append(sentence)
        used += n

    if kept:
        return " ".join(kept).strip()

    # Even one sentence is too long: hard-cut but leave it readable.
    return ensure_period(" ".join(words[:max_words]))


def lowercase_first_preserving_pronoun_i(text: str) -> str:
    """
    Lowercases the first letter for mid-sentence insertion, except when it's
    the standalone pronoun "I" (as in "I won a hackathon"), which must never
    be lowercased.
    """
    if not text:
        return text
    if text[0] == "I" and (len(text) == 1 or text[1] in " '"):
        return text
    return text[0].lower() + text[1:] if len(text) > 1 else text.lower()


def stem(word: str) -> str:
    """
    Very small heuristic stemmer -- just enough to match 'volunteering'
    against 'volunteered', 'projects' against 'project', etc. Not
    linguistically rigorous, but good enough for matching a topic word to a
    paragraph.
    """
    for suffix in ("ing", "edly", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word
