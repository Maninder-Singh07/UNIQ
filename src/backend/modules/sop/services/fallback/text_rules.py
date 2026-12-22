"""
Static rule tables for the offline (no-API-key) revision engine.

All tables are reproduced verbatim from the original implementation. They are
data, not logic, so they live apart from the reviser that applies them --
making both easier to read and letting tests assert against the tables
directly.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from ...utils.text import stem

FORMAL_SUBSTITUTIONS: List[Tuple[str, str]] = [
    (r"\bI'm\b", "I am"),
    (r"\bI've\b", "I have"),
    (r"\bI'd\b", "I would"),
    (r"\bI'll\b", "I will"),
    (r"\bdon't\b", "do not"),
    (r"\bcan't\b", "cannot"),
    (r"\bwon't\b", "will not"),
    (r"\bit's\b", "it is"),
    (r"\bthat's\b", "that is"),
    (r"!+", "."),
]

CASUAL_SUBSTITUTIONS: List[Tuple[str, str]] = [
    (r"\bI am\b", "I'm"),
    (r"\bI have\b", "I've"),
    (r"\bI would\b", "I'd"),
    (r"\bI will\b", "I'll"),
    (r"\bdo not\b", "don't"),
    (r"\bcannot\b", "can't"),
    (r"\bwill not\b", "won't"),
]

#: Modest, meaning-preserving tightenings. Used as the "visible but safe" edit
#: when an instruction can't be confidently matched to a specific action.
POLISH_SYNONYMS: List[Tuple[str, str]] = [
    (r"\bvery important\b", "essential"),
    (r"\bvery interested\b", "genuinely drawn"),
    (r"\ba lot of\b", "considerable"),
    (r"\bin order to\b", "to"),
    (r"\bdue to the fact that\b", "because"),
    (r"\bat this point in time\b", "now"),
    (r"\bin my opinion\b", "I believe"),
    (r"\bvery excited\b", "genuinely excited"),
    (r"\ba really good\b", "a strong"),
]

#: Maps a topic the student names ("extracurriculars") to words likely to
#: appear in the paragraph that covers it, so the right paragraph can be found.
TOPIC_SYNONYMS: Dict[str, List[str]] = {
    "extracurricular": [
        "beyond academics", "extracurricular", "leadership", "volunteer",
        "hackathon", "club", "community",
    ],
    "challenge": ["challenge", "setback", "turning point", "difficult"],
    "goal": ["short term", "long term", "goal", "career", "vision"],
    "work": ["intern", "experience", "worked", "role", "job"],
    "research": ["research", "project", "thesis", "publication"],
    "university": ["university", "values", "affiliation"],
    "strength": ["believe i bring", "distinctive", "candidate"],
}

_FILLER_PREFIX = re.compile(
    r"^(the|a|an|about|on|my|regarding|paragraph|section|part|sentence|line|bit|piece)\s+"
)

#: Common function words that must never be used as paragraph-match keywords on
#: their own. Without this filter, a topic like "volunteering in kenya" expands
#: to candidate "in", which is a substring of "applying", "interest", "intern",
#: "infrastructure" -- and the matcher grabs the wrong paragraph (or a totally
#: unrelated one) instead of honestly reporting "not found". Bug fix vs. the
#: original, which matched on every word in the topic indiscriminately.
_STOPWORD_MATCHERS = {
    "the", "a", "an", "my", "your", "our", "about", "on", "in", "of", "at",
    "to", "for", "with", "and", "or", "but", "is", "are", "was", "were",
    "it", "this", "that", "as", "by", "into", "paragraph", "section",
    "part", "sentence", "line", "bit", "piece", "more", "please", "also",
}


def _is_meaningful_keyword(word: str) -> bool:
    """A keyword worth matching paragraphs against: not a stopword, >= 3 chars."""
    w = word.lower().strip(" .!?\"'")
    return len(w) >= 3 and w not in _STOPWORD_MATCHERS

_COMMAND_VERB_PREFIX = re.compile(
    r"^(please\s+)?(can you\s+)?(also\s+)?"
    r"(add|include|mention|talk about|write about|note|say)\s+"
    r"(a\s+(sentence|paragraph|line|bit)\s+(about|on)\s+)?"
    r"(that\s+)?",
    re.IGNORECASE,
)


def apply_substitutions(text: str, rules: List[Tuple[str, str]]) -> str:
    for pattern, replacement in rules:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def keywords_for_topic(topic: str) -> List[str]:
    """Expands a topic into the set of words worth searching paragraphs for."""
    words = topic.split()
    candidates: set = set()
    # Only individual words that carry meaning. Without this filter, a topic
    # like "volunteering in kenya" would add the stopword "in" as a candidate,
    # and "in" is a substring of "applying"/"interest"/"intern"/... -- causing
    # the matcher to grab an unrelated paragraph instead of honestly reporting
    # "not found". (Bug fix vs. the original, which matched on every word.)
    for w in words:
        if _is_meaningful_keyword(w):
            candidates.add(w)
    candidates.add(topic)  # the full phrase is specific enough to keep
    for key, synonyms in TOPIC_SYNONYMS.items():
        if key in topic or any(key in w or w in key for w in words):
            candidates.update(synonyms)
    return list(candidates)


def find_paragraph_matching(paragraphs: List[str], keyword: str) -> Optional[int]:
    """
    Locates the paragraph a topic refers to.

    Two passes: exact substring first (precise), then a stemmed word match
    (catches "volunteering" vs "volunteered"). Returns None when nothing
    matches, which callers must treat as "tell the student we couldn't find
    it" rather than silently editing the wrong paragraph.
    """
    candidates = keywords_for_topic(keyword)

    for candidate in candidates:
        candidate_lower = candidate.lower()
        for i, para in enumerate(paragraphs):
            if candidate_lower in para.lower():
                return i

    for candidate in candidates:
        candidate_stem = stem(candidate.lower())
        if len(candidate_stem) < 4:
            continue
        for i, para in enumerate(paragraphs):
            para_words = re.findall(r"[a-z']+", para.lower())
            if any(stem(w) == candidate_stem for w in para_words):
                return i

    return None


def extract_topic_after(feedback_lower: str, triggers: List[str]) -> Optional[str]:
    """
    Pulls out whatever follows a trigger phrase, e.g. 'the paragraph about
    extracurriculars' -> 'extracurriculars', to use as a paragraph search key.
    """
    for trigger in triggers:
        idx = feedback_lower.find(trigger)
        if idx == -1:
            continue
        tail = feedback_lower[idx + len(trigger):].strip()
        while True:
            new_tail = _FILLER_PREFIX.sub("", tail)
            if new_tail == tail:
                break
            tail = new_tail
        tail = tail.split(" and ")[0].split(",")[0].strip(" .!?")
        if tail:
            return tail
    return None


def strip_leading_command_verb(feedback: str) -> str:
    """
    Turns an instruction like 'add mention of my internship at Google' into
    just 'my internship at Google' -- the actual content to weave in, with the
    imperative verb stripped, so it reads as prose instead of a pasted command.
    """
    text = (feedback or "").strip()
    stripped = _COMMAND_VERB_PREFIX.sub("", text).strip(" .!?")
    return stripped or text


def apply_find_replace(
    paragraphs: List[str], old: str, new: str
) -> Tuple[List[str], int]:
    """
    Literal, case-insensitive find/replace -- used for the clearest instruction
    type ('change X to Y'), where heuristics would only add risk.
    """
    old = (old or "").strip(" .!?\"'")
    new = (new or "").strip(" .!?\"'")
    if not old:
        return paragraphs, 0

    pattern = re.compile(re.escape(old), re.IGNORECASE)
    count = 0
    result: List[str] = []
    for para in paragraphs:
        replaced, n = pattern.subn(lambda m: new, para)
        count += n
        result.append(replaced)
    return result, count
