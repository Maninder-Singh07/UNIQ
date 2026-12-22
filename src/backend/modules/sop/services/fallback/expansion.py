"""
Length adjustment for the offline engine: growing a thin draft toward a word
target, and trimming an over-long one.

The governing constraint is the project's core promise: **never fabricate a
fact about the student.** So "make it longer" cannot invent a new internship.
What it can honestly do is elaborate reflectively on what the student already
said, and -- if that isn't enough -- add whole paragraphs of honest, generic
reflection that make no specific factual claim at all.

All sentence/paragraph content below is reproduced verbatim from the original
implementation, since it is user-visible prose that was deliberately written.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from ...domain.models import UniversityTarget
from ...utils.text import truncate_at_sentence, word_count

#: Tier-1 growth: at most one appended per existing paragraph, never repeating
#: a sentence already present in the draft.
ELABORATION_SENTENCES: List[str] = [
    "I want to elaborate on this further, because the reasoning behind it says as much about me as the outcome itself.",
    "This is a point I return to often, since it continues to shape how I approach new challenges.",
    "I mention this because I believe it reflects substance rather than a surface-level claim, and that distinction matters to me.",
    "It is one of the clearest examples I can offer of how I think and work.",
    "I see this as directly relevant to the kind of contribution I hope to make as a graduate student.",
    "This is not something I take lightly, and I have thought carefully about how it connects to my larger goals.",
    "Looking back, this is a moment I keep returning to when I explain to myself why this path makes sense.",
    "I raise this deliberately, because I want the reader to see not just what I did, but why it mattered to me.",
    "This experience continues to inform the questions I find myself asking in this field.",
    "I have come to see this as one of the more defining parts of my academic story so far.",
    "This is something I would welcome the chance to discuss further, given the opportunity.",
    "It is a small example, but it captures something true about how I approach my work.",
    "This has stayed with me precisely because it forced me to think differently about my own capabilities.",
    "I bring this up because it is the kind of experience that doesn't show up on a transcript, but shaped me all the same.",
    "I think it is worth being specific here, because vague enthusiasm is easy to write and hard to trust.",
    "This is part of why I am not applying broadly, but deliberately, to programs where I believe this kind of experience will actually be put to use.",
    "I hold onto this because it reminds me that growth rarely looks the way I expect it to going in.",
]

#: Tier-2 growth when the university/course names aren't available.
GENERIC_REFLECTION_PARAGRAPHS: List[str] = [
    (
        "I want to be upfront that a Statement of Purpose is meant to do more than list "
        "achievements -- it is meant to show how those achievements connect into something "
        "coherent. For me, that throughline has been a consistent pull toward problems that "
        "reward patience, rigor, and genuine curiosity in roughly equal measure. I do not "
        "think that pull is something I can fully capture in a résumé, which is part of why "
        "I am glad to have the space here to explain it directly."
    ),
    (
        "I also want to be transparent about where I am in this journey. I do not consider "
        "myself a finished product, and I do not think anyone applying to a program like this "
        "one should. What I can offer with confidence is genuine curiosity, a track record of "
        "following through on hard things even when they were not easy, and a clear, "
        "considered sense of why this particular next step matters to me right now -- not as "
        "an abstract idea, but as a decision I have thought through carefully."
    ),
    (
        "The more I reflect on this decision, the more convinced I become that it is the "
        "right next step. It is not simply about earning a further qualification -- it is "
        "about developing the depth of thinking, and the practical fluency, that a program "
        "like this is specifically built to provide. I say this having thought honestly about "
        "what will be expected of me, and having asked myself candidly whether I am ready to "
        "meet that expectation. I believe I am, and I would welcome the chance to prove it."
    ),
]

#: Below this many words, a trailing partial paragraph isn't worth keeping when
#: trimming -- we stop at the previous paragraph boundary instead.
_MIN_TAIL_WORDS = 25


def reflection_paragraphs(target: Optional[UniversityTarget]) -> List[str]:
    """
    Tier-2 growth, personalized with the real university/course names when
    known. These never claim a new specific fact, achievement, or experience --
    they add honest reflection, which is what can legitimately close a large
    word-count gap.
    """
    if target is None:
        return list(GENERIC_REFLECTION_PARAGRAPHS)

    uni = target.university_name
    course = target.course_name
    return [
        (
            f"I want to be upfront that a Statement of Purpose is meant to do more than list "
            f"achievements -- it is meant to show how those achievements connect into something "
            f"coherent. For me, that throughline has been a consistent pull toward the kind of "
            f"problems {course} is built around: ones that reward patience, rigor, and genuine "
            f"curiosity in roughly equal measure. I do not think that pull is something I can "
            f"fully capture in a résumé, which is part of why I am glad to have the space here "
            f"to explain it directly."
        ),
        (
            f"I also want to be transparent about where I am in this journey. I do not consider "
            f"myself a finished product, and I do not think anyone applying to a program like "
            f"{course} at {uni} should. What I can offer with confidence is genuine curiosity, "
            f"a track record of following through on hard things even when they were not easy, "
            f"and a clear, considered sense of why this particular next step matters to me right "
            f"now -- not as an abstract idea, but as a decision I have thought through carefully."
        ),
        (
            f"The more I think about this program, the more convinced I become that it is the "
            f"right next step. It is not simply about earning a further qualification -- it is "
            f"about developing the depth of thinking, and the practical fluency, that a program "
            f"like this is specifically built to provide. I say this having looked closely at "
            f"what {uni} expects of its students, and having asked myself honestly whether I am "
            f"ready to meet that expectation. I believe I am, and I would welcome the chance to "
            f"prove it."
        ),
    ]


def expand_paragraphs(
    paragraphs: List[str],
    target_words: Optional[int] = None,
    target: Optional[UniversityTarget] = None,
) -> Tuple[List[str], bool]:
    """
    Grows the draft toward `target_words` in two tiers, stopping as soon as the
    target is reached:

      1. At most one elaboration sentence appended per existing paragraph
         (never repeating a sentence already in the document).
      2. If that isn't enough, whole additional reflective paragraphs.

    Returns (paragraphs, hit_target). `hit_target=False` is not a bug -- it's
    the honest signal that the requested length can't be reached without
    inventing facts, and callers surface that to the student.
    """
    paragraphs = list(paragraphs)
    combined_text = " ".join(paragraphs)

    def current() -> int:
        return word_count(" ".join(paragraphs))

    # Tier 1: sentence-level elaboration on the student's own paragraphs.
    pool = [s for s in ELABORATION_SENTENCES if s not in combined_text]
    for i in range(len(paragraphs)):
        if not pool:
            break
        if target_words and current() >= target_words:
            return paragraphs, True
        paragraphs[i] = paragraphs[i] + " " + pool.pop(0)

    if not target_words:
        return paragraphs, True
    if current() >= target_words:
        return paragraphs, True

    # Tier 2: whole reflective paragraphs -- what makes a large jump (e.g.
    # ~150 words to 800+) achievable without fabricating anything.
    combined_text = " ".join(paragraphs)
    for extra in reflection_paragraphs(target):
        if current() >= target_words:
            return paragraphs, True
        if extra not in combined_text:
            paragraphs.append(extra)
            combined_text += " " + extra

    return paragraphs, current() >= target_words


def trim_to_word_budget(paragraphs: List[str], budget: int) -> List[str]:
    """
    Shortens the draft to at most `budget` words while preserving structure.

    Keeps whole paragraphs while they fit; for the paragraph that would
    overflow, keeps as many complete sentences as fit (only if a worthwhile
    amount remains), then stops.

    This replaces the original behaviour, which flattened the entire SOP into a
    single paragraph and cut mid-sentence -- so "shorten to 400 words" returned
    one wall of text ending on a broken clause.
    """
    if budget <= 0 or not paragraphs:
        return list(paragraphs)

    kept: List[str] = []
    used = 0

    for para in paragraphs:
        n = word_count(para)
        if used + n <= budget:
            kept.append(para)
            used += n
            continue

        remaining = budget - used
        if remaining >= _MIN_TAIL_WORDS:
            partial = truncate_at_sentence(para, remaining)
            if partial:
                kept.append(partial)
        break

    if not kept:
        # Budget smaller than the first paragraph: keep a clean prefix of it.
        return [truncate_at_sentence(paragraphs[0], budget) or paragraphs[0]]

    return kept
