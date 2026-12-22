"""
Semantic revision intelligence -- entity-aware, natural-language revision engine.

This module replaces rigid exact-string matching with a semantic understanding
layer. When a student says "Change my CGPA from 8 to 9", the engine:

  1. Extracts the intent (replace) and entities (CGPA, old=8, new=9)
  2. Searches the SOP semantically for the target (matches "CGPA of 8.0",
     "cumulative GPA of 8", "GPA: 8.0", etc.)
  3. Applies a minimal edit -- only the relevant value changes
  4. Verifies the edit was applied correctly

Design principles:
  - Never require exact wording from the student
  - Never require the student to quote the original sentence
  - Tolerate typos, informal language, and grammatical errors in instructions
  - Apply the smallest reasonable edit that satisfies the instruction
  - Preserve everything the student didn't ask to change
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ...utils.text import join_paragraphs, split_paragraphs, stem


# ---------------------------------------------------------------------------
# Entity definitions
# ---------------------------------------------------------------------------

_ENTITY_PATTERNS: Dict[str, List[re.Pattern]] = {
    "cgpa": [
        re.compile(r"(?:CGPA|GPA|grade\s*point\s*average|cumulative\s*GPA)[:\s]*(?:of\s+)?(\d+(?:\.\d+)?)", re.IGNORECASE),
        re.compile(r"(?:CGPA|GPA)\s*(?:of|:|is|was)\s*(\d+(?:\.\d+)?)", re.IGNORECASE),
        re.compile(r"(\d+(?:\.\d+)?)\s*(?:CGPA|GPA)", re.IGNORECASE),
        re.compile(r"(?:scored|achieved|obtained|maintained|earned)\s*(?:a\s*)?(?:CGPA|GPA)\s*(?:of\s+)?(\d+(?:\.\d+)?)", re.IGNORECASE),
    ],
    "percentage": [
        re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|percentage)", re.IGNORECASE),
        re.compile(r"(?:scored|achieved|obtained|secured)\s*(\d+(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE),
        re.compile(r"(?:percentage|marks?)\s*(?:of|:|is|was)\s*(\d+(?:\.\d+)?)", re.IGNORECASE),
    ],
    "year": [
        re.compile(r"\b(20[0-3]\d)\b"),
        re.compile(r"\b(19[5-9]\d)\b"),
        re.compile(r"(?:in|during|by|since|from|until|graduated|completed|enrolled)\s*(\d{4})\b", re.IGNORECASE),
    ],
    "score": [
        re.compile(r"(?:IELTS|TOEFL|GRE|GMAT|SAT|PTE)\s*(?:score)?[:\s]*(?:of\s+)?(\d+(?:\.\d+)?)", re.IGNORECASE),
        re.compile(r"(?:scored|achieved|obtained)\s*(\d+(?:\.\d+)?)\s*(?:in|on)\s*(?:the\s*)?(?:IELTS|TOEFL|GRE|GMAT|SAT|PTE)", re.IGNORECASE),
    ],
}

_ENTITY_KEYWORDS: Dict[str, List[str]] = {
    "cgpa": ["cgpa", "gpa", "grade point", "grade-point", "grade average", "cumulative gpa"],
    "percentage": ["percentage", "percent", "marks", "score in class", "class 12", "class 10", "12th", "10th"],
    "year": ["year", "graduated", "graduation", "enrolled", "completed in", "batch of"],
    "degree": ["degree", "btech", "b.tech", "bca", "bsc", "b.sc", "msc", "m.sc", "mba", "bachelor", "master", "undergraduate", "postgraduate", "diploma"],
    "university": ["university", "college", "institution", "school name", "uni"],
    "course": ["course", "program", "programme", "specialization", "major", "branch"],
    "location": ["location", "city", "country"],
    "company": ["company", "organization", "organisation", "firm", "employer", "internship at", "worked at"],
    "career_goal": ["career goal", "career objective", "want to become", "aspire to", "aim to become"],
}

_DEGREE_VARIANTS: Dict[str, List[str]] = {
    "btech": ["btech", "b.tech", "b tech", "bachelor of technology"],
    "bca": ["bca", "bachelor of computer applications", "bachelor of computer application"],
    "bsc": ["bsc", "b.sc", "b sc", "bachelor of science"],
    "msc": ["msc", "m.sc", "m sc", "master of science"],
    "mba": ["mba", "master of business administration"],
    "be": ["b.e", "b.e.", "bachelor of engineering"],
    "mtech": ["mtech", "m.tech", "m tech", "master of technology"],
    "mca": ["mca", "master of computer applications"],
}


# ---------------------------------------------------------------------------
# Instruction parsing
# ---------------------------------------------------------------------------

@dataclass
class ParsedInstruction:
    """Structured representation of a student's revision instruction."""

    intent: str  # replace, add, remove, rewrite, tone_change, length_change, generic
    entity_type: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    scope: str = "auto"  # auto, global, local
    raw_instruction: str = ""
    confidence: float = 0.0
    content: Optional[str] = None
    topic: Optional[str] = None


#: Entity types whose "old value" is a name/phrase rather than a number.
_NAME_ENTITY_TYPES = {
    "degree", "university", "course", "location", "company", "career_goal",
}

#: Trailing words that describe scope, not the replacement value.
_SCOPE_WORDS = (
    "everywhere", "throughout", "wherever", "all mentions",
    "every occurrence", "all instances",
)


def _extract_number(text: str) -> Optional[str]:
    """Extract the first numeric value from text."""
    match = re.search(r"(\d+(?:\.\d+)?)", text)
    return match.group(1) if match else None


def _strip_scope_words(text: str) -> str:
    """Removes trailing scope language ('BCA everywhere' -> 'BCA')."""
    cleaned = text.strip()
    lowered = cleaned.lower()
    for word in _SCOPE_WORDS:
        if lowered.endswith(word):
            cleaned = cleaned[: len(cleaned) - len(word)].rstrip(" .,!-")
            lowered = cleaned.lower()
    return cleaned


def _detect_entity_type(instruction: str) -> Optional[str]:
    """Determine what entity type the instruction refers to."""
    instruction_lower = instruction.lower()
    for entity_type, keywords in _ENTITY_KEYWORDS.items():
        for keyword in keywords:
            if keyword in instruction_lower:
                return entity_type
    return None


def _detect_scope(instruction: str) -> str:
    """Infer whether the edit is global or local."""
    instruction_lower = instruction.lower()
    global_markers = ["everywhere", "throughout", "all mentions", "every occurrence",
                      "wherever", "all instances", "each time", "every time"]
    local_markers = ["only", "just", "don't change anything else", "nothing else",
                     "only change", "only this", "in this paragraph", "only the"]
    for marker in global_markers:
        if marker in instruction_lower:
            return "global"
    for marker in local_markers:
        if marker in instruction_lower:
            return "local"


def parse_instruction(feedback: str) -> ParsedInstruction:
    """
    Parse a natural-language revision instruction into a structured form.

    Handles typos, informal language, and various phrasings without
    requiring exact command syntax.
    """
    feedback_clean = feedback.strip()

    entity_type = _detect_entity_type(feedback_clean)
    scope = _detect_scope(feedback_clean)

    # --- Pattern: "Change X from A to B" ---
    change_from_match = re.search(
        r"\bchange\s+(?:my\s+)?(.+?)\s+from\s+(.+?)\s+to\s+(.+?)(?:\.(?![A-Za-z0-9])|,|$)",
        feedback_clean, re.IGNORECASE,
    )
    if change_from_match:
        target_desc = change_from_match.group(1)
        old_val = change_from_match.group(2)
        new_val = change_from_match.group(3)
        if entity_type is None:
            entity_type = _detect_entity_type(target_desc)
        return ParsedInstruction(
            intent="replace",
            entity_type=entity_type or _detect_entity_type(target_desc),
            old_value=_extract_number(old_val) or old_val.strip(),
            new_value=_extract_number(new_val) or new_val.strip(),
            scope=scope,
            raw_instruction=feedback_clean,
            confidence=0.9,
            topic=target_desc.strip(),
        )

    # --- Pattern: "Change X to B" ---
    change_to_match = re.search(
        r"\bchange\s+(?:my\s+)?(.+?)\s+to\s+(.+?)(?:\.(?![A-Za-z0-9])|,|$)",
        feedback_clean, re.IGNORECASE,
    )
    if change_to_match:
        target_desc = change_to_match.group(1)
        new_val = _strip_scope_words(change_to_match.group(2))
        if entity_type is None:
            entity_type = _detect_entity_type(target_desc)
        resolved_type = entity_type or _detect_entity_type(target_desc)
        # "change it/that/this to X" is a contextual follow-up -- resolve it
        # against the numeric entities present in the draft.
        if target_desc.strip().lower() in ("it", "that", "this"):
            return ParsedInstruction(
                intent="replace_followup",
                entity_type=resolved_type,
                new_value=_extract_number(new_val) or new_val.strip(),
                scope=scope,
                raw_instruction=feedback_clean,
                confidence=0.7,
            )
        # For name-like entities ("change BTech to BCA") the target phrase is
        # the thing being replaced; for numeric entities it names the field.
        if resolved_type in _NAME_ENTITY_TYPES:
            old_value = target_desc.strip()
        else:
            old_value = None
        return ParsedInstruction(
            intent="replace",
            entity_type=resolved_type,
            old_value=old_value,
            new_value=_extract_number(new_val) or new_val.strip(),
            scope=scope,
            raw_instruction=feedback_clean,
            confidence=0.85,
            topic=target_desc.strip(),
        )

    # --- Pattern: "I studied X, not Y" / "I did X, not Y. Fix it." ---
    correction_match = re.search(
        r"\bi\s+(?:studied|did|have|completed)\s+(.+?),?\s+"
        r"(?:not|instead\s+of|rather\s+than)\s+(.+?)(?:\.(?![A-Za-z0-9])|,|$)",
        feedback_clean, re.IGNORECASE,
    )
    if correction_match:
        new_thing = correction_match.group(1).strip()
        old_thing = correction_match.group(2).strip()
        if entity_type is None:
            entity_type = (
                _detect_entity_type(new_thing)
                or _detect_entity_type(old_thing)
                or "degree"
            )
        return ParsedInstruction(
            intent="replace",
            entity_type=entity_type,
            old_value=old_thing,
            new_value=new_thing,
            scope=scope,
            raw_instruction=feedback_clean,
            confidence=0.85,
        )

    # --- Pattern: "My degree is X, not Y" / "degree is X not Y" ---
    degree_is_match = re.search(
        r"\b(?:my\s+)?(?:degree|qualification)\s+is\s+(.+?),?\s+"
        r"(?:not|instead\s+of|rather\s+than)\s+(.+?)(?:\.(?![A-Za-z0-9])|,|$)",
        feedback_clean, re.IGNORECASE,
    )
    if degree_is_match:
        return ParsedInstruction(
            intent="replace", entity_type="degree",
            old_value=degree_is_match.group(2).strip(),
            new_value=degree_is_match.group(1).strip(),
            scope=scope, raw_instruction=feedback_clean, confidence=0.85,
        )

    # --- Pattern: "I meant X, not Y" ---
    meant_match = re.search(
        r"\b(?:i\s+meant|it\s+should\s+be)\s+(.+?),?\s+not\s+(.+?)(?:\.(?![A-Za-z0-9])|,|$)",
        feedback_clean, re.IGNORECASE,
    )
    if meant_match:
        new_thing = meant_match.group(1).strip()
        old_thing = meant_match.group(2).strip()
        return ParsedInstruction(
            intent="replace",
            entity_type=entity_type or _detect_entity_type(new_thing),
            old_value=_extract_number(old_thing) or old_thing,
            new_value=_extract_number(new_thing) or new_thing,
            scope=scope,
            raw_instruction=feedback_clean,
            confidence=0.85,
        )

    # --- Pattern: "Actually make it X" (contextual follow-up) ---
    followup_match = re.search(
        r"\b(?:actually\s+)?make\s+it\s+(?:to\s+)?(.+?)(?:\.(?![A-Za-z0-9])|,|$)",
        feedback_clean, re.IGNORECASE,
    )
    if followup_match:
        candidate = followup_match.group(1).strip()
        # Word-count requests ("make it 700 words") belong to the length
        # handler, not entity replacement.
        if not re.search(r"\bwords?\b", candidate, re.IGNORECASE):
            num = _extract_number(candidate)
            return ParsedInstruction(
                intent="replace_followup",
                entity_type=entity_type,
                new_value=num or candidate,
                scope=scope,
                raw_instruction=feedback_clean,
                confidence=0.6 if num else 0.3,
            )

    # --- Pattern: "Make the X more Y" / "Rewrite the X" ---
    rewrite_match = re.search(
        r"\b(?:make|rewrite|reword|improve|strengthen)\s+(?:the\s+|my\s+)?"
        r"(.+?)(?:\s+(?:more|less|sound|stronger|better).*)?(?:\.|$)",
        feedback_clean, re.IGNORECASE,
    )
    if rewrite_match:
        target = rewrite_match.group(1).strip()
        if target.lower() in (
            "it", "this", "that", "the whole thing", "my sop", "the sop",
        ):
            return ParsedInstruction(
                intent="rewrite",
                topic=None,  # whole document
                scope="global",
                raw_instruction=feedback_clean,
                confidence=0.6,
            )
        if target:
            return ParsedInstruction(
                intent="rewrite",
                topic=target,
                scope=scope,
                raw_instruction=feedback_clean,
                confidence=0.6,
            )

    # --- Pattern: Remove/Delete/Don't mention (BEFORE add: "don't mention
    # X" contains "mention" and must never become an addition) ---
    remove_match = re.search(
        r"\b(?:remove|delete|take\s+out|don'?t\s+mention|do\s+not\s+mention|never\s+mention)\s+"
        r"(?:the\s+)?(?:paragraph\s+about\s+|part\s+about\s+)?(.+?)(?:\.|$)",
        feedback_clean, re.IGNORECASE,
    )
    if remove_match:
        topic = re.split(
            r"\s+but\s+(?:keep|retain|do\s+not\s+remove|don't\s+remove)\b",
            remove_match.group(1).strip(), flags=re.IGNORECASE,
        )[0].strip()
        return ParsedInstruction(
            intent="remove",
            entity_type=entity_type,
            topic=topic,
            scope=scope,
            raw_instruction=feedback_clean,
            confidence=0.8,
        )

    # --- Pattern: Add/Mention/Include ---
    add_match = re.search(
        r"\b(?:add|mention|include|insert)\s+(?:that\s+)?(.+?)(?:\.|$)",
        feedback_clean, re.IGNORECASE,
    )
    if add_match:
        return ParsedInstruction(
            intent="add",
            entity_type=entity_type,
            content=add_match.group(1).strip(),
            scope=scope,
            raw_instruction=feedback_clean,
            confidence=0.8,
        )

    # --- Fallback: generic instruction (low confidence) ---
    return ParsedInstruction(
        intent="generic",
        entity_type=entity_type,
        raw_instruction=feedback_clean,
        confidence=0.3,
    )


# ---------------------------------------------------------------------------
# SOP entity search
# ---------------------------------------------------------------------------

@dataclass
class EntityMatch:
    """A location in the SOP where an entity was found."""

    paragraph_index: int
    start: int
    end: int
    matched_text: str
    value: str  # The extracted value (e.g., "8.0" for CGPA)


def find_entities_in_sop(sop_text: str, entity_type: str) -> List[EntityMatch]:
    """Find all occurrences of a numeric entity type in the SOP."""
    paragraphs = split_paragraphs(sop_text)
    matches: List[EntityMatch] = []
    patterns = _ENTITY_PATTERNS.get(entity_type, [])

    for para_idx, para in enumerate(paragraphs):
        for pattern in patterns:
            for m in pattern.finditer(para):
                value = m.group(1) if m.lastindex else m.group(0)
                matches.append(EntityMatch(
                    paragraph_index=para_idx,
                    start=m.start(),
                    end=m.end(),
                    matched_text=m.group(0),
                    value=value,
                ))
    return matches


# ---------------------------------------------------------------------------
# Revision application
# ---------------------------------------------------------------------------

@dataclass
class RevisionResult:
    """Result of applying a semantic revision."""

    success: bool
    sop_text: str
    change_note: str
    edits_applied: int = 0
    warnings: List[str] = field(default_factory=list)
    # (old, new) literal pairs actually applied, so callers can keep
    # key_points in sync instead of leaving stale facts behind.
    replacements: List[Tuple[str, str]] = field(default_factory=list)


def _normalize_number(value: str) -> str:
    """Normalize a numeric string: '8.0' -> '8', '9.20' -> '9.2'."""
    value = value.strip()
    try:
        num = float(value)
        if num == int(num):
            return str(int(num))
        return str(num)
    except ValueError:
        return value


#: Verbs that can begin a standalone editing instruction (used to split
#: multi-part requests).
_INSTRUCTION_VERB = re.compile(
    r"^\s*(?:please\s+)?(?:change|remove|delete|add|mention|include|rewrite|"
    r"reword|make|shorten|expand|take\s+out|replace|correct|fix|improve|"
    r"strengthen|don't)\b",
    re.IGNORECASE,
)


def _split_multi_instructions(feedback: str) -> List[str]:
    """Splits compound requests ('do A, do B, and do C') into parts."""
    segments = re.split(
        r"\s*,\s*|\s+and\s+then\s+|\s+and\s+(?=(?:please\s+)?(?:change|remove|delete|add|mention|include|rewrite|reword|make|shorten|expand|take\s+out|replace|correct|fix|improve|strengthen|don't)\b)",
        feedback, flags=re.IGNORECASE,
    )
    if len(segments) <= 1:
        return [feedback]
    merged: List[str] = []
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        # Strip leading conjunction ("and make..." -> "make...")
        seg = re.sub(r"^(?:and|then|also|also,?)\s+", "", seg, flags=re.IGNORECASE).strip()
        if not seg:
            continue
        if _INSTRUCTION_VERB.match(seg):
            merged.append(seg)
        elif merged:
            merged[-1] = merged[-1] + " " + seg
        else:
            merged.append(seg)
    return [m.strip(" .") for m in merged if m.strip(" .")]


def apply_semantic_revision(
    sop_text: str,
    feedback: str,
) -> Optional[RevisionResult]:
    """
    Attempt to apply a revision using semantic understanding.

    Returns None if the instruction cannot be handled by this engine
    (caller falls through to the legacy rule-based handlers or the LLM).

    Returns RevisionResult if the instruction was understood and applied.
    Multi-part instructions ('change A, remove B, and rewrite C') are
    applied sequentially; any part that cannot be applied deterministically
    is reported in the change note rather than silently dropped.
    """
    instructions = _split_multi_instructions(feedback)
    if len(instructions) > 1:
        return _apply_multiple_instructions(sop_text, instructions)
    return _apply_single_instruction(sop_text, feedback)


def _apply_multiple_instructions(
    sop_text: str, instructions: List[str]
) -> Optional[RevisionResult]:
    """Applies each sub-instruction in order, accumulating results."""
    current = sop_text
    applied: List[str] = []
    missed: List[str] = []
    total_edits = 0
    replacements: List[Tuple[str, str]] = []
    for instruction in instructions:
        result = _apply_single_instruction(current, instruction)
        if result is not None and result.success:
            current = result.sop_text
            applied.append(result.change_note)
            total_edits += result.edits_applied
            replacements.extend(result.replacements)
        elif result is not None and result.warnings:
            missed.append(f"{instruction} ({result.change_note})")
        else:
            missed.append(instruction)

    if not applied:
        return None

    note = "Applied: " + " | ".join(applied)
    if missed:
        note += " | Could not apply deterministically: " + "; ".join(missed)
    return RevisionResult(
        success=True,
        sop_text=current,
        change_note=note,
        edits_applied=total_edits,
        replacements=replacements,
    )


def _apply_single_instruction(
    sop_text: str, feedback: str
) -> Optional[RevisionResult]:
    """Applies one instruction via the semantic pipeline."""
    parsed = parse_instruction(feedback)

    if parsed.confidence < 0.5:
        return None  # Not confident enough -- let other handlers try

    paragraphs = split_paragraphs(sop_text)

    # --- Entity value replacement (CGPA, percentage, year, score) ---
    if parsed.intent == "replace" and parsed.entity_type in _ENTITY_PATTERNS:
        return _apply_entity_value_replacement(paragraphs, parsed)

    # --- Entity name replacement (degree, university, course, etc.) ---
    if parsed.intent == "replace" and parsed.entity_type in _NAME_ENTITY_TYPES:
        return _apply_entity_name_replacement(paragraphs, parsed)

    # --- Generic numeric replacement with old value specified ---
    if parsed.intent == "replace" and parsed.old_value and parsed.new_value:
        return _apply_value_replacement_generic(paragraphs, parsed)

    # --- Contextual follow-up ("actually make it 9.2") ---
    if parsed.intent == "replace_followup":
        return _apply_followup_replacement(paragraphs, parsed)

    # --- Rewrite / tone pass over a located section ---
    if parsed.intent == "rewrite":
        return _apply_rewrite_polish(paragraphs, parsed)

    # --- Removal ---
    if parsed.intent == "remove":
        return _apply_semantic_removal(paragraphs, parsed)

    # --- Addition ---
    if parsed.intent == "add":
        return _apply_semantic_addition(paragraphs, parsed)

    return None


def _apply_entity_value_replacement(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """Replace a numeric entity value (CGPA, percentage, year, score)."""
    # Validate before touching text: "change CGPA to 11/abc" must never
    # silently write an impossible grade into the draft.
    _ranges = {"cgpa": (0.0, 10.0), "percentage": (0.0, 100.0),
               "year": (1950.0, 2035.0), "score": (0.0, 1600.0)}
    new_raw = (parsed.new_value or "").strip()
    try:
        new_num = float(new_raw)
    except ValueError:
        new_num = None
    lo, hi = _ranges.get(parsed.entity_type or "", (None, None))
    if new_num is None or (lo is not None and not lo <= new_num <= hi):
        return RevisionResult(
            success=False, sop_text=join_paragraphs(paragraphs),
            change_note=(
                f"I didn't apply that: '{new_raw}' is not a valid "
                f"{(parsed.entity_type or 'value').upper()}"
                + (f" (expected {lo:g}-{hi:g})." if lo is not None else ".")
                + " The draft is unchanged -- tell me the correct value."
            ),
            warnings=["invalid_entity_value"],
        )
    if parsed.old_value and _normalize_number(parsed.old_value) == _normalize_number(new_raw):
        return RevisionResult(
            success=False, sop_text=join_paragraphs(paragraphs),
            change_note=f"Your {(parsed.entity_type or 'value').upper()} already says {new_raw} -- no change needed.",
            warnings=["already_that_value"],
        )
    sop_text = join_paragraphs(paragraphs)
    entity_matches = find_entities_in_sop(sop_text, parsed.entity_type)

    if not entity_matches:
        return None

    # If old_value is specified, filter to matches with that value
    if parsed.old_value:
        old_norm = _normalize_number(parsed.old_value)
        matching = [
            m for m in entity_matches
            if _normalize_number(m.value) == old_norm
        ]
        if matching:
            entity_matches = matching
        # If no exact match, still try (student may be approximate)

    if not entity_matches:
        return None

    new_value = parsed.new_value or ""
    edits = 0
    result_paragraphs = list(paragraphs)

    # Deduplicate overlapping matches (multiple patterns can hit the same
    # span); keep the earliest, longest match per paragraph region. Then
    # process in reverse order within each paragraph so earlier offsets stay
    # valid while we splice.
    ordered = sorted(
        entity_matches, key=lambda m: (m.paragraph_index, m.start, -(m.end - m.start))
    )
    unique: List[EntityMatch] = []
    last_end_by_para: Dict[int, int] = {}
    for match in ordered:
        prev_end = last_end_by_para.get(match.paragraph_index, -1)
        if match.start < prev_end:
            continue  # overlaps an already-accepted match -- skip
        unique.append(match)
        last_end_by_para[match.paragraph_index] = match.end

    for match in sorted(unique, key=lambda m: (m.paragraph_index, -m.start)):
        para = result_paragraphs[match.paragraph_index]
        old_text = match.matched_text
        # Replace the numeric value within the matched text
        new_text = re.sub(
            re.escape(match.value),
            new_value,
            old_text,
            count=1,
        )
        if new_text != old_text:
            result_paragraphs[match.paragraph_index] = (
                para[:match.start] + new_text + para[match.end:]
            )
            edits += 1

    if edits == 0:
        return None

    new_sop = join_paragraphs(result_paragraphs)
    return RevisionResult(
        success=True,
        sop_text=new_sop,
        change_note=(
            f"Updated your {parsed.entity_type.upper()} from "
            f"{parsed.old_value or 'the existing value'} to {new_value} "
            f"({edits} occurrence{'s' if edits != 1 else ''} updated)."
        ),
        edits_applied=edits,
        replacements=[(m.value, new_value) for m in unique],
    )


def _match_case(matched: str, replacement: str) -> str:
    """'iit bombay' typed by student, 'IIT Delhi' in draft -> 'IIT Bombay'."""
    if replacement != replacement.lower():
        return replacement
    old_words, new_words = matched.split(), replacement.split()
    if len(old_words) != len(new_words):
        return replacement.title() if matched[:1].isupper() else replacement
    out = []
    for ow, nw in zip(old_words, new_words):
        if len(ow) > 1 and ow.isupper():
            out.append(nw.upper())
        elif ow[:1].isupper():
            out.append(nw.capitalize())
        else:
            out.append(nw)
    return " ".join(out)


_GENERIC_OLD = {"university", "college", "institution", "degree", "course",
                "program", "programme", "company", "school"}


def _apply_entity_name_replacement(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """Replace entity names (degree, university, course, etc.)."""
    if not parsed.old_value or not parsed.new_value:
        return None

    old_name = parsed.old_value.strip()
    new_name = parsed.new_value.strip()
    if old_name.lower() == new_name.lower():
        return RevisionResult(
            success=False, sop_text=join_paragraphs(paragraphs),
            change_note=f"The draft already says '{new_name}' -- no change needed.",
            warnings=["already_that_value"],
        )
    edits = 0
    result_paragraphs = list(paragraphs)
    applied_pairs: List[Tuple[str, str]] = []

    # Generic old value ("change university to Stanford University",
    # "change my degree to BCA"): replacing the bare noun corrupts the
    # proper name around it ("Northgate State Stanford University").
    # Replace the whole proper phrase / known degree token instead.
    if old_name.lower().removeprefix("my ").strip() in _GENERIC_OLD:
        generic = old_name.lower().removeprefix("my ").strip()
        if generic in {"university", "college", "institution", "school"}:
            phrase = re.compile(
                r"\b(?:[A-Z][\w&'\-]+\s+){1,4}(?:University|College|Institute)\b")
            for para_idx, para in enumerate(paragraphs):
                new_para, n = phrase.subn(lambda m: new_name, para)
                if n:
                    applied_pairs.append((phrase.search(para).group(0), new_name))
                    result_paragraphs[para_idx] = new_para
                    edits += n
        elif generic == "degree":
            degree_tokens = sorted(
                {v for vs in _DEGREE_VARIANTS.values() for v in vs},
                key=len, reverse=True)
            for token in degree_tokens:
                flags = 0 if (len(token) <= 3 and token.isupper()) else re.IGNORECASE
                pattern = re.compile(r"\b" + re.escape(token) + r"\b", flags)
                hit = False
                for para_idx, para in enumerate(result_paragraphs):
                    new_para, n = pattern.subn(
                        lambda m: _match_case(m.group(0), new_name), para)
                    if n:
                        applied_pairs.append((token, new_name))
                        result_paragraphs[para_idx] = new_para
                        edits += n
                        hit = True
                if hit:
                    break
        if edits == 0:
            return None  # honest no-op beats corrupting a generic noun
    else:
        search_variants = _build_name_variants(old_name, parsed.entity_type)
        for para_idx, para in enumerate(paragraphs):
            for variant in search_variants:
                # Word boundaries always; short acronyms (BE, ME, MS) are
                # case-sensitive so the verb "be" is never rewritten.
                flags = 0 if (len(variant) <= 3 and variant.isupper()) else re.IGNORECASE
                pattern = re.compile(r"\b" + re.escape(variant) + r"\b", flags)
                new_para, n = pattern.subn(
                    lambda m: _match_case(m.group(0), new_name), para)
                if n:
                    result_paragraphs[para_idx] = new_para
                    para = new_para
                    edits += n
                    applied_pairs.append((variant, new_name))
                    break

    if edits == 0:
        return None

    new_sop = join_paragraphs(result_paragraphs)
    return RevisionResult(
        success=True,
        sop_text=new_sop,
        change_note=(
            f"Changed '{old_name}' to '{new_name}' "
            f"({edits} occurrence{'s' if edits != 1 else ''} updated)."
        ),
        edits_applied=edits,
        replacements=applied_pairs,
    )


def _build_name_variants(name: str, entity_type: Optional[str]) -> List[str]:
    """Build search variants for a name (handles abbreviations)."""
    variants = [name]
    name_lower = name.lower().strip()

    if entity_type == "degree":
        for canonical, variant_list in _DEGREE_VARIANTS.items():
            if name_lower in variant_list or canonical in name_lower:
                variants.extend(variant_list)
                break

    return variants


def _apply_value_replacement_generic(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """Generic numeric/string replacement when entity type isn't in patterns."""
    old_val = parsed.old_value.strip()
    new_val = parsed.new_value.strip()
    edits = 0
    result_paragraphs = list(paragraphs)

    for para_idx, para in enumerate(paragraphs):
        if old_val in para:
            new_para = para.replace(old_val, new_val, 1)
            if new_para != para:
                result_paragraphs[para_idx] = new_para
                edits += 1
        else:
            # Try numeric matching (8 matches 8.0)
            old_norm = _normalize_number(old_val)
            pattern = re.compile(r"\b" + re.escape(old_norm) + r"(?:\.0+)?\b")
            if pattern.search(para):
                new_para = pattern.sub(new_val, para, count=1)
                if new_para != para:
                    result_paragraphs[para_idx] = new_para
                    edits += 1

    if edits == 0:
        return None

    new_sop = join_paragraphs(result_paragraphs)
    return RevisionResult(
        success=True,
        sop_text=new_sop,
        change_note=(
            f"Changed '{old_val}' to '{new_val}' "
            f"({edits} occurrence{'s' if edits != 1 else ''} updated)."
        ),
        edits_applied=edits,
    )


def _words_related(a: str, b: str) -> bool:
    """
    Approximate morphological relatedness between two words: stem equality or
    a long shared prefix (handles 'internship' ~ 'interned' even when the
    stemmer keeps suffixes).
    """
    if a == b:
        return True
    sa, sb = stem(a), stem(b)
    if len(sa) >= 4 and sa == sb:
        return True
    prefix_len = min(len(a), len(b), 6)
    if prefix_len >= 5 and a[:prefix_len] == b[:prefix_len]:
        return True
    return False


def _apply_followup_replacement(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """
    Resolves 'it/that' against the most prominent numeric entity in the draft.

    Without conversation history the reference is inferred: CGPA is tried
    first (the most common follow-up target), then other numeric entities.
    """
    if not parsed.new_value:
        return None

    sop_text = join_paragraphs(paragraphs)
    for entity_type in ("cgpa", "percentage", "score", "year"):
        matches = find_entities_in_sop(sop_text, entity_type)
        if not matches:
            continue
        match = matches[0]
        para = paragraphs[match.paragraph_index]
        new_text = re.sub(
            re.escape(match.value), parsed.new_value, match.matched_text, count=1
        )
        if new_text == match.matched_text:
            continue
        result = list(paragraphs)
        result[match.paragraph_index] = (
            para[: match.start] + new_text + para[match.end:]
        )
        return RevisionResult(
            success=True,
            sop_text=join_paragraphs(result),
            change_note=f"Updated your {entity_type.upper()} to {parsed.new_value}.",
            edits_applied=1,
        )
    return None


#: Section words a student can point at by name.
_SECTION_INDEX = {
    "introduction": 0,
    "intro": 0,
    "opening": 0,
    "first paragraph": 0,
    "conclusion": -1,
    "ending": -1,
    "last paragraph": -1,
    "final paragraph": -1,
}

_ORDINAL_INDEX = {
    "first": 0, "opening": 0, "second": 1, "third": 2, "fourth": 3,
    "fifth": 4, "last": -1, "final": -1, "concluding": -1,
}


def _apply_rewrite_polish(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """
    Best-effort offline rewrite: locates the section the student pointed at
    and tightens its wording with meaning-preserving substitutions. Broader
    stylistic rewrites are handled by the LLM path when available.
    """
    from .text_rules import POLISH_SYNONYMS, apply_substitutions

    topic = (parsed.topic or "").lower().strip()
    target_idx: Optional[int] = None

    for word, position in _SECTION_INDEX.items():
        if word in topic:
            target_idx = position
            break

    if target_idx is None:
        ordinal = re.search(
            r"\b(first|second|third|fourth|fifth|last|final|opening|concluding)"
            r"\s+paragraph\b",
            topic,
        )
        if ordinal:
            target_idx = _ORDINAL_INDEX[ordinal.group(1)]

    if target_idx is None and topic:
        topic_words = [w for w in re.findall(r"\w+", topic) if len(w) >= 4]
        best_score = 0.0
        for i, para in enumerate(paragraphs):
            para_words = re.findall(r"[a-z']+", para.lower())
            score = 0.0
            for w in topic_words:
                if w in para.lower():
                    score += 1.0
                elif any(_words_related(w, pw) for pw in para_words):
                    score += 0.75
            if score > best_score:
                best_score = score
                target_idx = i

    original_sop = join_paragraphs(paragraphs)
    result = list(paragraphs)
    if target_idx is None:
        # Global rewrite request ("make it sound less robotic")
        result = [apply_substitutions(p, POLISH_SYNONYMS) for p in result]
        label = "the whole draft"
    else:
        if target_idx < 0:
            target_idx = len(result) + target_idx
        target_idx = max(0, min(target_idx, len(result) - 1))
        result[target_idx] = apply_substitutions(
            result[target_idx], POLISH_SYNONYMS
        )
        label = f"the section about '{topic}'" if topic else "the target section"

    new_sop = join_paragraphs(result)
    if new_sop.strip() == original_sop.strip():
        return None  # Nothing to tighten -- let another layer handle it

    return RevisionResult(
        success=True,
        sop_text=new_sop,
        change_note=(
            f"Rewrote {label}, tightening the wording while keeping your "
            f"facts intact."
        ),
        edits_applied=1,
    )


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\[\(])")
_REMOVE_STOP = {"the", "my", "your", "about", "paragraph", "part", "mention",
                "please", "also", "and", "with", "that", "this"}


def _topic_words(topic: str) -> List[str]:
    return [w for w in re.findall(r"[a-z']+", topic.lower())
            if len(w) >= 3 and w not in _REMOVE_STOP]


def _sentence_matches(sentence: str, topic_words: List[str]) -> bool:
    low = sentence.lower()
    words = re.findall(r"[a-z']+", low)
    return any(w in low or any(_words_related(w, pw) for pw in words)
               for w in topic_words)


def remove_topic_sentences(paragraphs: List[str], topic: str):
    """Sentence-level removal. Returns (paragraphs, sentences_removed).

    "Don't mention Zoho" must delete the Zoho sentence, not the whole
    paragraph (which also carried the career goal). A paragraph is dropped
    only when every sentence in it matches the topic. Special case: a
    grade topic ("my CGPA") strips just the grade clause when the sentence
    also carries other facts (degree/institution), instead of deleting the
    student's education history and the university name with it.
    """
    topic_words = _topic_words(topic)
    if not topic_words:
        return paragraphs, 0
    grade_topic = any(w in {"cgpa", "gpa", "grade", "grades", "marks"}
                      for w in topic_words)
    result: List[str] = []
    removed = 0
    for para in paragraphs:
        sentences = _SENTENCE_SPLIT.split(para.strip())
        kept: List[str] = []
        for sentence in sentences:
            if not _sentence_matches(sentence, topic_words):
                kept.append(sentence)
                continue
            if grade_topic:
                stripped = re.sub(
                    r"\s*(?:with|and|,)?\s*(?:a\s+)?(?:CGPA|GPA|grade)"
                    r"(?:\s+of)?\s*\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?",
                    "", sentence, flags=re.IGNORECASE)
                stripped = re.sub(r"\s+([.,])", r"\1", stripped).strip()
                if stripped and stripped != sentence and len(stripped.split()) >= 4:
                    kept.append(stripped)
                    removed += 1
                    continue
            removed += 1
        if kept:
            result.append(" ".join(kept))
    return result, removed


def _apply_semantic_removal(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """Remove sentences matching a topic; never nuke unrelated sentences."""
    if not parsed.topic:
        return None
    result_paragraphs, removed = remove_topic_sentences(paragraphs, parsed.topic)
    if removed == 0:
        return None
    if not result_paragraphs or len(join_paragraphs(result_paragraphs).split()) < 20:
        return RevisionResult(
            success=False,
            sop_text=join_paragraphs(paragraphs),
            change_note="Cannot remove that -- the SOP would become too short.",
            warnings=["Removal skipped to preserve minimum document length."],
        )
    return RevisionResult(
        success=True,
        sop_text=join_paragraphs(result_paragraphs),
        change_note=(
            f"Removed the mention of '{parsed.topic}' "
            f"({removed} sentence{'s' if removed != 1 else ''} removed; "
            "the rest of the paragraph was kept)."
        ),
        edits_applied=removed,
    )


def _apply_semantic_addition(
    paragraphs: List[str], parsed: ParsedInstruction
) -> Optional[RevisionResult]:
    """Add new content at the most logical position."""
    if not parsed.content:
        return None

    content = parsed.content.strip()
    # Ensure it reads as a proper sentence
    if content and content[0].islower():
        content = content[0].upper() + content[1:]
    if content and not content.endswith((".", "!", "?")):
        content += "."

    # Determine best insertion point based on content type
    content_lower = content.lower()
    insert_idx = len(paragraphs)  # Default: end

    if any(w in content_lower for w in ["career", "goal", "aspire", "future"]):
        insert_idx = max(0, len(paragraphs) - 1)
    elif any(w in content_lower for w in ["internship", "work", "experience", "job"]):
        insert_idx = len(paragraphs) // 2
    elif any(w in content_lower for w in ["university", "program", "course", "why"]):
        insert_idx = max(0, len(paragraphs) - 2)
    elif any(w in content_lower for w in ["academic", "grade", "score", "class"]):
        insert_idx = min(1, len(paragraphs))

    result_paragraphs = list(paragraphs)
    if insert_idx < len(result_paragraphs):
        result_paragraphs[insert_idx] = (
            result_paragraphs[insert_idx].rstrip() + " " + content
        )
    else:
        result_paragraphs.append(content)

    new_sop = join_paragraphs(result_paragraphs)
    return RevisionResult(
        success=True,
        sop_text=new_sop,
        change_note=f"Added information about '{parsed.content[:60]}' to the relevant section.",
        edits_applied=1,
    )
    return "auto"