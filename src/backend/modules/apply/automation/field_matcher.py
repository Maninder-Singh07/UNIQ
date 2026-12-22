"""Field Matching Engine.

Maps canonical application fields to student-profile values, and (in live
mode) to concrete DOM selectors. The matcher is university-agnostic: it never
hardcodes a specific portal, it matches by field-name synonyms so a new
university only contributes a field list, not custom logic.
"""

from __future__ import annotations

from typing import Any, Optional

from ..core.schemas import FieldMapping, StudentProfile

# How a portal might label a canonical field -> attribute synonyms we try when
# resolving a live DOM selector. Extend freely; no university-specific keys.
FIELD_SYNONYMS: dict[str, list[str]] = {
    "full_name": ["name", "full_name", "fullname", "applicant_name"],
    "first_name": ["first_name", "firstname", "given_name"],
    "last_name": ["last_name", "lastname", "surname", "family_name"],
    "email": ["email", "email_address", "e_mail"],
    "phone": ["phone", "telephone", "mobile", "contact_number"],
    "date_of_birth": ["dob", "date_of_birth", "birth_date", "birthdate"],
    "nationality": ["nationality", "citizenship", "country_of_citizenship"],
    "address": ["address", "street_address", "mailing_address"],
    "highest_qualification": ["qualification", "highest_qualification", "degree"],
    "gpa": ["gpa", "grade_point_average", "cgpa"],
    "sop": ["sop", "statement_of_purpose", "personal_statement", "essay"],
    "test_ielts": ["ielts", "ielts_score", "english_test_score"],
}


class FieldMatchingEngine:
    def map_profile(self, profile: StudentProfile, canonical_fields: list[str]) -> list[FieldMapping]:
        """Resolve each canonical field to a profile value with a confidence score.

        Confidence is tiered by how directly the value was sourced:
          * 1.0 — the field is a first-class, explicitly-set profile attribute
          * 0.85 — the field was resolved via a recognised synonym/derived key
          * 0.6 — the field came from free-form `extras` (lowest trust)
        """
        lookup = profile.as_field_lookup()
        direct_keys = {
            "full_name", "first_name", "last_name", "email", "phone",
            "date_of_birth", "nationality", "address", "highest_qualification",
            "gpa", "sop",
        }
        for k in profile.test_scores:
            direct_keys.add(f"test_{k.lower()}")

        mappings: list[FieldMapping] = []
        for field in canonical_fields:
            value: Optional[Any] = lookup.get(field)
            if value is None:
                # fall back to derived keys (e.g. full_name -> first/last handled
                # upstream; here we simply record the miss)
                continue
            if field in direct_keys:
                confidence = 1.0
            elif field in profile.extras:
                confidence = 0.6
            else:
                confidence = 0.85
            mappings.append(
                FieldMapping(canonical_field=field, value=value, confidence=confidence)
            )
        return mappings

    def resolve_field(self, field: str, candidates: list[str]) -> Optional[tuple[str, float]]:
        """Pick the best DOM selector from the live candidates for a field.

        Each candidate is a portal-provided field name/id. Returns
        (best_candidate, confidence) or None if nothing scored at all.
        """
        best: Optional[tuple[str, float]] = None
        synonyms = FIELD_SYNONYMS.get(field, [field])
        for cand in candidates:
            norm = cand.strip().lower()
            for rank, syn in enumerate(synonyms):
                if norm == syn:
                    score = 1.0 - (rank * 0.05)
                elif syn in norm or norm in syn:
                    score = 0.7 - (rank * 0.05)
                else:
                    continue
                if best is None or score > best[1]:
                    best = (cand, round(max(score, 0.0), 3))
        return best

    def guess_selectors(self, field: str) -> list[str]:
        """Candidate CSS selectors for a canonical field, most-likely first."""
        synonyms = FIELD_SYNONYMS.get(field, [field])
        selectors: list[str] = []
        for name in synonyms:
            selectors.extend(
                [
                    f"input[name='{name}']",
                    f"textarea[name='{name}']",
                    f"select[name='{name}']",
                    f"#{name}",
                    f"[data-field='{name}']",
                ]
            )
        return selectors
