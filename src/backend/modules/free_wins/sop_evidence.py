"""SOP evidence checker: every claim -> profile fact, or flagged.

Extends ``modules/sop/services/reader_checks.py`` (which lists
unsupported claims) with the positive side of the ledger: each factual
sentence in the draft is mapped to the specific profile fact(s) that
support it, partially supported claims show what matched and what did
not, and unsupported claims come back with the fix (add it to the
profile, source it, or delete it). Aspirational sentences ("I aim to
...") are labelled opinion and never flagged -- they make no factual
claim. Contradictions from reader_checks/factcheck are merged in.

Deterministic and offline, like reader_checks. Token/number/entity
overlap is a heuristic, and the payload says so: "supported" means the
profile contains matching evidence, not that the claim is true.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from ..sop.domain.models import StudentAnswers, UniversityTarget
from ..sop.services.reader_checks import unsupported_claims as _reader_unsupported
from .profile import normalize_profile

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%?")
_ENTITY_RE = re.compile(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*\b")
_WORD_RE = re.compile(r"[a-z][a-z0-9+#-]{2,}")
_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "have", "has",
    "will", "would", "your", "their", "which", "about", "into", "over",
    "was", "were", "are", "been", "being", "also", "than", "then",
    "when", "where", "while", "through", "during", "after", "before",
    "university", "program", "programme", "course", "study", "studies",
    "student", "students", "degree", "master", "bachelor", "science",
}
_OPINION_RE = re.compile(
    r"\b(i (aim|hope|aspire|want|wish|believe|am passionate|look forward|"
    r"plan to|intend)|my (goal|dream|ambition) is|in the future|"
    r"i am (excited|eager|confident))\b", re.I)
_FACTUAL_RE = re.compile(
    r"\b(won|awarded|ranked|published|built|developed|led|founded|"
    r"worked|interned|employed|completed|graduated|scored|achieved|"
    r"served|taught|researched|presented|selected|received|earned|"
    r"managed|designed|created|improved|reduced|increased|grew|"
    r"years? of experience|cgpa|gpa|%|percent)\b", re.I)

# Profile fields that can act as evidence, with display labels.
_FACT_FIELDS = {
    "full_name": "Full name",
    "current_education": "Current education",
    "academic_achievements": "Academic achievements",
    "work_experience": "Work experience",
    "research_or_projects": "Research / projects",
    "extracurriculars": "Extracurriculars",
    "challenges_overcome": "Challenges overcome",
    "unique_strengths": "Unique strengths",
    "contribution": "Contribution",
    "knowledge_gap": "Knowledge gap",
    "why_this_field": "Why this field",
    "career_goals_short_term": "Short-term goals",
    "career_goals_long_term": "Long-term goals",
    "anything_else": "Anything else",
    "target_course": "Target course",
    "degree_level": "Degree level",
    "home_country": "Home country",
}


def _tokens(text: str) -> Set[str]:
    return {w for w in _WORD_RE.findall((text or "").lower())
            if w not in _STOP and len(w) >= 4}


def _numbers(text: str) -> Set[str]:
    return {n.rstrip("%") for n in _NUMBER_RE.findall(text or "")}


def profile_facts(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The evidence ledger: one fact per non-empty profile field."""
    facts = []
    for field, label in _FACT_FIELDS.items():
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            facts.append({"id": field, "label": label, "text": value.strip(),
                          "_tokens": _tokens(value),
                          "_numbers": _numbers(value),
                          "_low": value.lower()})
    # Grading + English scores are facts too (CGPA/IELTS claims map here).
    if profile.get("grading_value") is not None:
        text = (f"{profile.get('grading_system') or 'Score'} "
                f"{profile['grading_value']}")
        facts.append({"id": "grading", "label": "Academic score",
                      "text": text, "_tokens": _tokens(text),
                      "_numbers": _numbers(text), "_low": text.lower()})
    tests = profile.get("english_tests")
    if isinstance(tests, dict) and tests:
        text = ", ".join(f"{k} {v}" for k, v in tests.items())
        facts.append({"id": "english_tests", "label": "English tests",
                      "text": text, "_tokens": _tokens(text),
                      "_numbers": _numbers(text), "_low": text.lower()})
    return facts


def extract_claims(text: str) -> List[str]:
    """Sentence-level claims; short fragments are not claims."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return []
    return [s.strip() for s in _SENTENCE_RE.split(cleaned)
            if len(s.split()) >= 4]


def _classify(sentence: str) -> str:
    if _OPINION_RE.search(sentence) and not _NUMBER_RE.search(sentence):
        return "opinion"
    if _FACTUAL_RE.search(sentence) or _NUMBER_RE.search(sentence) \
            or len(_ENTITY_RE.findall(sentence)) >= 2:
        return "factual"
    return "statement"


def check_sop_evidence(sop_text: str,
                       profile_raw: Optional[Dict[str, Any]],
                       target: Optional[Dict[str, Any]] = None,
                       verified_entities: Optional[Set[str]] = None,
                       ) -> Dict[str, Any]:
    """Map every SOP claim to profile evidence or flag it unsupported."""
    profile = normalize_profile(profile_raw)
    facts = profile_facts(profile)
    target = target or {}
    target_text = " ".join(str(target.get(k) or "") for k in
                           ("university_name", "university", "course_name",
                            "course", "country")).lower()
    verified_low = {e.strip().lower() for e in (verified_entities or set())}

    # Cross-check with reader_checks (contradictions + unverifiable
    # entities/years) so both checkers agree on the hard flags.
    answers = StudentAnswers(**{k: profile.get(k) for k in
                                StudentAnswers.field_names()
                                if isinstance(profile.get(k), str)})
    uni_target = UniversityTarget(
        str(target.get("university_name") or target.get("university") or ""),
        str(target.get("course_name") or target.get("course")
            or profile.get("target_course") or ""))
    reader_flags = _reader_unsupported(sop_text or "", answers, uni_target,
                                       verified_entities)
    contradictions = [f for f in reader_flags
                      if f["type"] == "contradiction"]

    claims: List[Dict[str, Any]] = []
    counts = {"supported": 0, "partially_supported": 0,
              "unsupported": 0, "opinion": 0, "statement": 0}
    for sentence in extract_claims(sop_text):
        kind = _classify(sentence)
        if kind != "factual":
            counts[kind] += 1
            claims.append({"claim": sentence, "kind": kind,
                           "status": kind, "evidence": [],
                           "note": "No factual claim to evidence."
                           if kind == "opinion" else
                           "General statement; no specific fact asserted."})
            continue
        claim_tokens = _tokens(sentence)
        claim_numbers = _numbers(sentence)
        evidence = []
        for fact in facts:
            shared = claim_tokens & fact["_tokens"]
            shared_numbers = claim_numbers & fact["_numbers"]
            if shared_numbers or len(shared) >= 2:
                evidence.append({
                    "fact_id": fact["id"], "label": fact["label"],
                    "fact_text": fact["text"][:240],
                    "matched_terms": sorted(shared)[:8],
                    "matched_numbers": sorted(shared_numbers),
                    "_strength": len(shared) + 3 * len(shared_numbers),
                })
        evidence.sort(key=lambda e: -e["_strength"])
        for e in evidence:
            e.pop("_strength")
        evidence = evidence[:3]

        # Entities/numbers in the claim that no fact (or the target, or
        # a verified external entity) accounts for.
        fact_blob = " ".join(f["_low"] for f in facts)
        unaccounted_numbers = sorted(
            n for n in claim_numbers if n not in fact_blob
            and n not in target_text)
        unaccounted_entities = sorted({
            e for e in _ENTITY_RE.findall(sentence)
            if e.lower() not in fact_blob
            and e.lower() not in target_text
            and e.lower() not in verified_low
            and e.lower() not in {"i"}})

        if evidence and not unaccounted_numbers \
                and len(unaccounted_entities) <= 1:
            status, note = "supported", "Profile evidence found."
        elif evidence:
            status = "partially_supported"
            note = ("Partly evidenced; check: "
                    + ", ".join(unaccounted_numbers
                                + unaccounted_entities[:3]) + ".")
        else:
            status = "unsupported"
            note = ("No matching profile fact. Add it to your profile, "
                    "source it, or delete the claim.")
        counts[status] += 1
        claims.append({
            "claim": sentence, "kind": kind, "status": status,
            "evidence": evidence,
            "unaccounted_numbers": unaccounted_numbers,
            "unaccounted_entities": unaccounted_entities[:5],
            "note": note,
        })

    factual = counts["supported"] + counts["partially_supported"] \
        + counts["unsupported"]
    coverage = round(100 * (counts["supported"]
                            + 0.5 * counts["partially_supported"])
                     / factual) if factual else 100
    return {
        "claims": claims,
        "summary": {**counts, "factual_claims": factual,
                    "evidence_coverage_percent": coverage,
                    "contradictions": contradictions,
                    "reader_check_flags": reader_flags},
        "unsupported_claims": [c["claim"] for c in claims
                               if c["status"] == "unsupported"],
        "profile_facts_used": [{"id": f["id"], "label": f["label"]}
                               for f in facts],
        "note": "Heuristic evidence mapping: 'supported' means matching "
                "evidence exists in the profile, not that the claim was "
                "independently verified. Unsupported means no profile "
                "evidence was found -- add, source, or delete.",
    }
