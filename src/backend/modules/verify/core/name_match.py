"""Tiered person-name matching -- the ONE name policy for the pipeline.

Every name comparison in the verify module delegates here: the v2 field
cross-check (``compare_field``), cross-document identity (``names_match``)
and the v1 form cross-check (``llm_crosscheck.py``), so a name verdict is
explained the same way everywhere.

Tiers -- first hit wins:

  T0  exact            equal after base normalization              match, 100
  T1  OCR-confusable   equal only after folding OCR look-alikes
                       (rn->m, 0->o, 1->l)                        match, the honest
                       raw similarity (>= 85, always < 100)
  T2  token variant    token_set_ratio == 100 with at least two
                       tokens on the shorter side: middle
                       initials, token order, honorifics, label
                       words riding along on an OCR line          match, 100
  T3  typo tolerance   ratio >= 85 on the base normalization      match, that ratio
  T4  fuzzy remainder  max(ratio, token_sort_ratio):              60..85 partial,
                       anything below 60 is a mismatch

Deliberately NOT a match: the swapped surname -- "Ananya Sharma" vs
"Ananya Verma" lands around 80 (partial). The same given name with a
different family name is an identity question, never OCR noise; and a
surname-only extraction ("Sharma") never confirms a full name either.

Deterministic-first: rapidfuzz is imported lazily per call; without it
the matcher degrades to exact-only -- a capability gap, never a guessed
verdict.
"""

from __future__ import annotations

from typing import Tuple

# Verdict bands, shared with the field cross-check thresholds.
MATCH_THRESHOLD = 85.0
PARTIAL_THRESHOLD = 60.0

# OCR glyph confusions that legitimately appear in extracted names:
# 'm' mis-segmented as 'rn' (Sharrna -> Sharma), 'o' read as '0', 'l'
# read as '1'.
_OCR_FOLDINGS = (
    ("rn", "m"),
    ("0", "o"),
    ("1", "l"),
)

# Float safety for the token-set equality check.
_TSET_EPSILON = 1e-9


def normalize_name(value: object) -> str:
    """Base normalization: lowercase, name punctuation to spaces, collapse."""
    text = str(value or "").lower()
    for ch in ".,-'\"":
        text = text.replace(ch, " ")
    return " ".join(text.split())


def ocr_normalize_name(value: object) -> str:
    """Base normalization + the OCR-confusable foldings (rn->m, 0->o, 1->l)."""
    text = normalize_name(value)
    for source, folded in _OCR_FOLDINGS:
        text = text.replace(source, folded)
    return " ".join(text.split())


def is_name_like(value: object) -> bool:
    """Coarse person-name shape: two or more letter-only tokens.

    Values that are not name-shaped -- single tokens (boards,
    nationalities, mononyms) or anything containing digits (roll
    numbers, percentages, passport numbers) -- keep their dedicated
    comparators instead of the tiered name policy.
    """
    tokens = normalize_name(value).split()
    if len(tokens) < 2:
        return False
    return all(token.isalpha() for token in tokens)


def match_name(expected: object, extracted: object) -> Tuple[str, float, str]:
    """Compare two name strings through the tiered policy.

    Returns ``(verdict, score, tier)``: verdict in {"match", "partial",
    "mismatch"}, score 0..100, and the tier names the rule that decided
    (for evidence payloads and debugging).
    """
    base_a = normalize_name(expected)
    base_b = normalize_name(extracted)
    if not base_a or not base_b:
        return "mismatch", 0.0, "empty"

    # T0 -- exact after base normalization.
    if base_a == base_b:
        return "match", 100.0, "exact"

    try:
        from rapidfuzz import fuzz  # lazy, optional dependency
    except ImportError:
        # Capability gap, never a guessed verdict.
        return "mismatch", 0.0, "unresolved"

    # T1 -- OCR-confusable equality: the same name once look-alike
    # glyphs are folded (Sharrna -> Sharma). Still a match, but scored
    # at the HONEST raw similarity so downstream confidence reflects
    # the imperfect extraction (always below 100).
    if ocr_normalize_name(expected) == ocr_normalize_name(extracted):
        residual = float(fuzz.ratio(base_a, base_b))
        return "match", max(residual, MATCH_THRESHOLD), "ocr_confusable"

    token_set = float(fuzz.token_set_ratio(base_a, base_b))

    # T2 -- token-set equality with a substantial shorter side: middle
    # initials ("Ananya S Sharma"), token order ("Sharma Ananya"),
    # honorifics ("Dr Meera Nair"), or label words riding along on a
    # scanned line ("Name: Ananya Sharma"). The >=2-token guard keeps a
    # surname-only extraction ("Sharma") from confirming a full name.
    if (
        token_set >= 100.0 - _TSET_EPSILON
        and min(len(base_a.split()), len(base_b.split())) >= 2
    ):
        return "match", 100.0, "token_variant"

    # T3 -- close-typo tolerance on the base normalization.
    ratio = float(fuzz.ratio(base_a, base_b))
    if ratio >= MATCH_THRESHOLD:
        return "match", ratio, "typo_tolerance"

    # T4 -- remainder: the better of the length-sensitive views decides
    # the band (token_sort is order-insensitive but, unlike token_set,
    # is never inflated by containment).
    score = max(ratio, float(fuzz.token_sort_ratio(base_a, base_b)))
    if score >= MATCH_THRESHOLD:
        return "match", score, "fuzzy"
    if score >= PARTIAL_THRESHOLD:
        return "partial", score, "fuzzy"
    return "mismatch", score, "fuzzy"


def names_match(a: object, b: object) -> bool:
    """Boolean convenience over :func:`match_name` for identity questions."""
    return match_name(a, b)[0] == "match"
