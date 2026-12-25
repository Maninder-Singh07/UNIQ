"""
Rule-based SOP revision -- the no-API-key path for "change this about my draft".

Design principle carried over from the original: **never silently do nothing.**
Every request produces either a real edit or an explicit explanation of why it
couldn't be applied, reported back through `change_note`. What it must never do
is paste the student's raw instruction into the essay body -- that reads as the
agent copying the command rather than acting on it.

Recognized instruction families:
  - find/replace   "change X to Y", "replace X with Y", "instead of X, say Y"
  - tone           "more formal" / "more casual"
  - reword         "reword the paragraph about X"
  - remove         "remove the paragraph about X"
  - emphasize      "add emphasis on X"
  - add content    "add that I won a hackathon"
  - length         "shorten to 400 words" / "expand to 1000 words"

Anything else falls through to a light wording polish plus an honest note
telling the student how to phrase it.

Note (production hardening): student-facing text here must never mention API
keys, environment variables, "basic/fallback mode", or any developer detail.
That information lives in server logs only.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from ...domain.models import UniversityTarget
from ...utils.text import (
    join_paragraphs,
    lowercase_first_preserving_pronoun_i,
    split_paragraphs,
    word_count,
)
from .expansion import expand_paragraphs, trim_to_word_budget
from .text_rules import (
    CASUAL_SUBSTITUTIONS,
    FORMAL_SUBSTITUTIONS,
    POLISH_SYNONYMS,
    apply_find_replace,
    apply_substitutions,
    extract_topic_after,
    find_paragraph_matching,
    strip_leading_command_verb,
)

_SHORTER_TRIGGERS = ["shorter", "concise", "trim", "cut down", "shorten"]
_LONGER_TRIGGERS = [
    "longer", "expand", "more detail", "add more detail", "more long",
    "make it long", "make my sop long", "lengthen", "more words", "bigger",
    "increase", "grow", "add length", "extend", "richer", "fuller", "deeper",
]
_FORMAL_TRIGGERS = ["formal", "professional", "serious"]
_CASUAL_TRIGGERS = ["casual", "friendly", "relaxed", "conversational"]
_REWORD_TRIGGERS = ["reword", "rewrite", "rephrase", "improve the wording"]
_EMPHASIS_TRIGGERS = ["emphasis", "emphasize", "highlight", "focus more on", "stress"]


def revise_sop_fallback(
    current_sop_text: str,
    current_key_points: List[str],
    feedback: str,
    target: Optional[UniversityTarget] = None,
) -> Dict[str, object]:
    """
    Applies `feedback` to an existing draft using text transformations.

    `target` (university/course names only) is optional; when supplied, any new
    content added during expansion is personalized consistently with what
    initial generation would have produced.

    Architecture (v2.0 -- semantic revision engine):
    1. First, the semantic intelligence layer attempts to understand and apply
       the instruction using entity-aware matching. This handles natural language
       like "Change my CGPA from 8 to 9" without requiring exact wording.
    2. If the semantic layer succeeds, its result is used directly.
    3. If the semantic layer cannot handle it, the legacy rule-based handlers
       run as a secondary pass.
    4. The rigid "check the exact wording" error is never shown -- the system
       always attempts intelligent recovery first.

    Returns {"sop_text", "key_points", "change_note"}.
    """
    key_points = list(current_key_points)

    # ── Stage 1: Semantic intelligence layer ──────────────────────────────
    # Attempts to understand the instruction as an intent + entity transformation.
    from .revision_intelligence import apply_semantic_revision

    semantic_result = apply_semantic_revision(current_sop_text, feedback)
    if semantic_result is not None and semantic_result.success:
        # Keep key_points fact-consistent with the edited draft (a CGPA /
        # degree change must not leave the old value in key_points).
        for old, new in semantic_result.replacements:
            key_points = [
                re.sub(r"\b" + re.escape(old) + r"\b", new, kp, flags=re.IGNORECASE)
                if old.lower() in kp.lower() else kp
                for kp in key_points
            ]
        return {
            "sop_text": semantic_result.sop_text,
            "key_points": key_points,
            "change_note": semantic_result.change_note,
        }
    if semantic_result is not None and semantic_result.warnings:
        # Explicit refusal (invalid value, already-that-value, removal too
        # destructive): legacy handlers must not second-guess it into a
        # corruption. Draft stands, note explains.
        return {
            "sop_text": current_sop_text,
            "key_points": key_points,
            "change_note": semantic_result.change_note,
        }

    # ── Stage 2: Legacy rule-based handlers ───────────────────────────────
    # These handle tone, length, emphasis, and structured commands that the
    # semantic layer doesn't cover (or where it had low confidence).
    feedback_lower = feedback.lower()
    paragraphs = split_paragraphs(current_sop_text)
    actions: List[str] = []

    paragraphs = _apply_replacements(paragraphs, feedback, actions)
    paragraphs = _apply_tone(paragraphs, feedback_lower, actions)
    paragraphs = _apply_reword(paragraphs, feedback_lower, actions)
    paragraphs = _apply_removal(paragraphs, feedback_lower, actions)
    paragraphs = _apply_emphasis(paragraphs, feedback_lower, actions)
    paragraphs = _apply_addition(paragraphs, feedback, feedback_lower, actions)
    paragraphs = _apply_length(paragraphs, feedback_lower, actions, target)

    sop_text = join_paragraphs(paragraphs)

    # Safety net: guarantee a visible, safe edit rather than a no-op -- but
    # never by injecting the raw instruction into the essay.
    if sop_text.strip() == current_sop_text.strip():
        polished = join_paragraphs(_light_polish(paragraphs))
        if polished.strip() != current_sop_text.strip():
            sop_text = polished
            actions.append(
                "applied a light wording polish while interpreting your request"
            )
        else:
            # Instead of showing a rigid format list, provide a helpful note
            # that doesn't make the student feel like they're programming the editor.
            actions.append(
                "I interpreted your request but couldn't identify a specific passage "
                "to modify -- the draft remains unchanged. Try being more specific "
                "about what you'd like different."
            )

    change_note = f'Your last requested change: "{feedback}" -- ' + "; ".join(actions) + "."

    return {
        "sop_text": sop_text,
        "key_points": key_points,
        "change_note": change_note,
    }


# ---------------------------------------------------------------------------
# Individual instruction handlers
# ---------------------------------------------------------------------------

def _apply_replacements(
    paragraphs: List[str], feedback: str, actions: List[str]
) -> List[str]:
    """Literal find/replace -- used as a secondary pass after the semantic layer."""
    match = (
        re.search(r"\bchange\s+(.+?)\s+to\s+(.+)", feedback, re.IGNORECASE)
        or re.search(r"\breplace\s+(.+?)\s+with\s+(.+)", feedback, re.IGNORECASE)
        or re.search(
            r"\binstead of\s+(.+?),?\s*(?:say|write|use|put)\s+(.+)", feedback, re.IGNORECASE
        )
    )
    if not match:
        return paragraphs

    old_text, new_text = match.group(1), match.group(2)
    paragraphs, n = apply_find_replace(paragraphs, old_text, new_text)
    if n:
        actions.append(
            f'replaced "{old_text.strip()}" with "{new_text.strip()}" '
            f'({n} occurrence{"s" if n != 1 else ""})'
        )
    else:
        # Don't show rigid "exact wording" error -- the semantic layer already
        # tried. If we reach here, the literal text genuinely doesn't exist.
        # Log a softer note instead.
        actions.append(
            f'looked for "{old_text.strip()}" but found no exact match in the draft'
        )
    return paragraphs


def _apply_tone(
    paragraphs: List[str], feedback_lower: str, actions: List[str]
) -> List[str]:
    if any(w in feedback_lower for w in _FORMAL_TRIGGERS):
        paragraphs = [apply_substitutions(p, FORMAL_SUBSTITUTIONS) for p in paragraphs]
        actions.append(
            "made the language more formal (contractions expanded, exclamation marks removed)"
        )
    if any(w in feedback_lower for w in _CASUAL_TRIGGERS):
        paragraphs = [apply_substitutions(p, CASUAL_SUBSTITUTIONS) for p in paragraphs]
        actions.append("made the language a bit more conversational")
    return paragraphs


def _apply_reword(
    paragraphs: List[str], feedback_lower: str, actions: List[str]
) -> List[str]:
    if not any(w in feedback_lower for w in _REWORD_TRIGGERS):
        return paragraphs

    topic = extract_topic_after(
        feedback_lower, ["reword", "rewrite", "rephrase", "improve the wording of"]
    )
    idx = find_paragraph_matching(paragraphs, topic) if topic else (0 if paragraphs else None)
    if idx is not None:
        paragraphs[idx] = _light_polish([paragraphs[idx]])[0]
        label = f'the paragraph about "{topic}"' if topic else "the opening paragraph"
        actions.append(f"reworded {label} (tightened a few weaker phrases)")
    else:
        actions.append(
            f'couldn\'t find a paragraph clearly about "{topic}" to reword -- please point '
            f"to the exact line if this is still needed"
        )
    return paragraphs


def _apply_removal(
    paragraphs: List[str], feedback_lower: str, actions: List[str]
) -> List[str]:
    if not any(w in feedback_lower for w in ["remove", "delete", "take out"]):
        return paragraphs

    topic = extract_topic_after(feedback_lower, ["remove", "delete", "take out"])
    if not topic:
        return paragraphs

    from .revision_intelligence import remove_topic_sentences

    kept, removed = remove_topic_sentences(paragraphs, topic)
    if removed and len(" ".join(kept).split()) >= 20:
        paragraphs = kept
        actions.append(f'removed the mention of "{topic}" ({removed} sentence(s))')
    else:
        actions.append(
            f'couldn\'t find a paragraph clearly about "{topic}" to remove -- please point '
            f"to the exact line if this is still needed"
        )
    return paragraphs


def _apply_emphasis(
    paragraphs: List[str], feedback_lower: str, actions: List[str]
) -> List[str]:
    if not any(w in feedback_lower for w in _EMPHASIS_TRIGGERS):
        return paragraphs

    topic = extract_topic_after(
        feedback_lower,
        ["emphasis on", "emphasize", "highlight", "focus more on", "stress"],
    )
    if not topic:
        return paragraphs

    idx = find_paragraph_matching(paragraphs, topic)
    if idx is not None:
        paragraphs[idx] = (
            paragraphs[idx]
            + f" This is something I want to stress in particular, as {topic} has genuinely "
            f"shaped my readiness for this program."
        )
        actions.append(f'added extra emphasis to the paragraph about "{topic}"')
    else:
        paragraphs.append(
            f"[Add a specific, detailed example here about {topic} -- you asked for more "
            f"emphasis on this, but the current draft doesn't mention it yet, so there's "
            f"nothing existing to expand. Fill in real details.]"
        )
        actions.append(
            f'added a placeholder paragraph for "{topic}" since it wasn\'t in the draft yet'
        )
    return paragraphs


def _apply_addition(
    paragraphs: List[str], feedback: str, feedback_lower: str, actions: List[str]
) -> List[str]:
    """Weaves requested content in as natural prose, not as a pasted command."""
    is_addition = (
        feedback_lower.startswith("add")
        or " add " in feedback_lower
        or "include" in feedback_lower
    )
    if not is_addition:
        return paragraphs

    # Skip when a more specific handler already covered this instruction.
    if any(
        "emphasis" in a or "placeholder paragraph for" in a or 'replaced "' in a
        for a in actions
    ):
        return paragraphs

    content = strip_leading_command_verb(feedback)
    if not content:
        return paragraphs

    content_lower_first = lowercase_first_preserving_pronoun_i(content)
    idx = find_paragraph_matching(paragraphs, content)
    if idx is not None:
        paragraphs[idx] = (
            paragraphs[idx]
            + f" I also want to highlight that {content_lower_first}, since it speaks "
            f"directly to why I'm a strong fit for this program."
        )
        actions.append(
            f'wove your requested addition into the most relevant existing paragraph ("{content}")'
        )
    else:
        paragraphs.append(
            f"Beyond what I've already described, I want to highlight that "
            f"{content_lower_first}, since it speaks directly to why I'm a strong fit "
            f"for this program."
        )
        actions.append(f'added a new paragraph weaving in "{content}"')
    return paragraphs


def _apply_length(
    paragraphs: List[str],
    feedback_lower: str,
    actions: List[str],
    target: Optional[UniversityTarget],
) -> List[str]:
    """
    Handles shorten/expand, including an explicit "N words" figure or a bare
    range like "800-1200" (how people usually phrase an SOP length target).
    """
    word_match = re.search(r"(\d{2,5})\s*words?", feedback_lower)
    range_match = re.search(r"\b(\d{2,5})\s*(?:-|to)\s*(\d{2,5})\b", feedback_lower)
    if word_match:
        target_words: Optional[int] = int(word_match.group(1))
    elif range_match:
        target_words = int(range_match.group(2))  # aim for the top of the range
    else:
        target_words = None

    current = word_count(" ".join(paragraphs))
    wants_shorter = any(w in feedback_lower for w in _SHORTER_TRIGGERS)
    wants_longer = any(w in feedback_lower for w in _LONGER_TRIGGERS)

    # An explicit number settles direction regardless of adjectives used.
    if target_words is not None:
        if target_words > current:
            wants_longer, wants_shorter = True, False
        elif target_words < current:
            wants_shorter, wants_longer = True, False

    if wants_shorter:
        if target_words and current > target_words:
            paragraphs = trim_to_word_budget(paragraphs, target_words)
            actions.append(
                f"trimmed the draft down to about {word_count(' '.join(paragraphs))} words, "
                f"cutting at sentence and paragraph boundaries so it still reads cleanly"
            )
        elif not target_words and len(paragraphs) > 3:
            # Cut a middle paragraph, never the closing career-goals one.
            paragraphs = paragraphs[:-2] + paragraphs[-1:]
            actions.append("trimmed the least essential paragraph to shorten the draft")
        return paragraphs

    if wants_longer:
        paragraphs, hit_target = expand_paragraphs(paragraphs, target_words, target=target)
        new_count = word_count(" ".join(paragraphs))
        if target_words and hit_target:
            actions.append(
                f"expanded the draft to about {new_count} words using reflective "
                f"elaboration on what you already shared -- for genuinely new specifics, "
                f"add more detail in 'Edit my answers'"
            )
        elif target_words:
            actions.append(
                f"expanded the draft to about {new_count} words, but couldn't "
                f"responsibly reach {target_words} words without inventing facts -- to "
                f"get there, go back to 'Edit my answers' and add more real detail "
                f"(specific projects, numbers, names)"
            )
        else:
            actions.append(
                f"expanded the draft to about {new_count} words with reflective elaboration "
                f"on what's already there -- for richer new content, add more detail in "
                f"your answers"
            )

    return paragraphs


def _light_polish(paragraphs: List[str]) -> List[str]:
    """
    Modest, meaning-preserving tightening of common wordy phrases. Used when we
    can't confidently target a specific instruction, so the text visibly
    changes without altering meaning or inventing facts.
    """
    return [apply_substitutions(p, POLISH_SYNONYMS) for p in paragraphs]
