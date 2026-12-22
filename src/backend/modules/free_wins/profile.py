"""One canonical student profile, reused for every application.

The rest of UniQ already collects a profile in the wizard (camelCase JSON,
persisted in the browser) and SOP answers separately (snake_case). This
module is the single normalisation point for the free-wins features
(readiness, scholarships, SOP evidence, verified badge): whatever shape
arrives, one canonical dict comes out, completeness is scored once, and a
stable fingerprint lets callers prove every application was evaluated
against *the same* profile (and detect drift if it changes mid-cycle).

Pure stdlib, no framework types -- same rule as the SOP domain layer.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Optional

# camelCase (frontend wizard) / alias -> canonical snake_case key.
_ALIASES = {
    "fullName": "full_name", "name": "full_name",
    "targetCourse": "target_course", "course": "target_course",
    "degreeLevel": "degree_level", "degree": "degree_level",
    "preferredCountries": "preferred_countries",
    "targetCountry": "target_country", "country": "target_country",
    "preferredCity": "preferred_city",
    "budgetText": "budget_text", "budget": "budget_text",
    "budgetPerYearUsd": "budget_per_year_usd",
    "homeCountry": "home_country", "nationality": "home_country",
    "gradingSystem": "grading_system", "gradingValue": "grading_value",
    "gpaPercent": "gpa_percent", "cgpaPercent": "gpa_percent",
    "intakeSession": "intake_session", "intake": "intake_session",
    "wantsScholarship": "wants_scholarship",
    "financialNeed": "financial_need", "needBased": "financial_need",
    "workExperienceYears": "work_experience_years",
    "englishTests": "english_tests", "aptitudeTests": "aptitude_tests",
    "currentEducation": "current_education",
    "academicAchievements": "academic_achievements",
    "workExperience": "work_experience",
    "researchOrProjects": "research_or_projects",
    "careerGoalsShortTerm": "career_goals_short_term",
    "careerGoalsLongTerm": "career_goals_long_term",
    "whyThisField": "why_this_field",
    "whyThisUniversity": "why_this_university",
    "knowledgeGap": "knowledge_gap",
    "fieldOfStudy": "field_of_study",
}

# field -> (label, weight). Weights sum to 100; identity/course/academics
# matter most because every downstream check keys off them.
PROFILE_FIELDS: Dict[str, Any] = {
    "full_name": ("Full name", 8),
    "target_course": ("Target course", 12),
    "degree_level": ("Degree level", 10),
    "preferred_countries": ("Preferred countries", 10),
    "home_country": ("Home country", 6),
    "grading": ("Academic score (system + value)", 14),
    "english_tests": ("English test score", 12),
    "budget": ("Budget", 8),
    "intake_session": ("Intake session", 6),
    "work_experience_years": ("Work experience (years)", 4),
    "sop_answers": ("SOP background answers", 10),
}

_SOP_ANSWER_KEYS = (
    "current_education", "academic_achievements", "why_this_field",
    "work_experience", "research_or_projects", "extracurriculars",
    "knowledge_gap", "career_goals_short_term", "career_goals_long_term",
    "challenges_overcome", "unique_strengths", "contribution",
    "anything_else",
)


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return True  # numbers incl. 0 are an answer ("0 years experience")


def normalize_profile(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Accept wizard camelCase, SOP snake_case, or a mix; return canonical.

    Unknown keys are kept (they may be profile facts for SOP evidence),
    known aliases are folded onto their canonical key, and a nested
    ``sop_answers``/``answers`` dict is flattened in.
    """
    raw = raw if isinstance(raw, dict) else {}
    out: Dict[str, Any] = {}
    nested = {}
    for key in ("sop_answers", "answers", "sopAnswers"):
        if isinstance(raw.get(key), dict):
            nested.update(raw[key])
    for source in (nested, raw):
        for key, value in source.items():
            if key in ("sop_answers", "answers", "sopAnswers"):
                continue
            canon = _ALIASES.get(key, key)
            if _present(value) or canon not in out:
                out[canon] = value
    # A lone target_country also counts as the preferred-country list.
    if not _present(out.get("preferred_countries")) and _present(
            out.get("target_country")):
        out["preferred_countries"] = [out["target_country"]]
    if isinstance(out.get("preferred_countries"), str):
        out["preferred_countries"] = [out["preferred_countries"]]
    return out


def gpa_percent(profile: Dict[str, Any]) -> Optional[float]:
    """Academic score as a percent equivalent, or None if unusable.

    Mirrors core.models.normalize_academic conversions (CGPA x9.5,
    GPA/4 x100) without importing the domain layer. Out-of-range values
    return None rather than a silently wrong percent.
    """
    direct = profile.get("gpa_percent")
    if isinstance(direct, (int, float)) and not isinstance(direct, bool) \
            and 0 < direct <= 100:
        return round(float(direct), 1)
    system = str(profile.get("grading_system") or "").lower()
    raw = profile.get("grading_value")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = float(str(raw).replace("%", "").strip())
    except (TypeError, ValueError):
        return None
    if "cgpa" in system or "10" in system:
        return round(value * 9.5, 1) if 0 < value <= 10 else None
    if "gpa" in system or "4" in system:
        return round(value / 4.0 * 100.0, 1) if 0 < value <= 4 else None
    if "percent" in system or not system:
        # A sub-10 "percentage" is almost certainly a CGPA in disguise.
        return round(value, 1) if 10 < value <= 100 else None
    return None


def profile_completeness(profile: Dict[str, Any]) -> Dict[str, Any]:
    """0-100 completeness with the exact missing fields, heaviest first."""
    checks = {
        "full_name": _present(profile.get("full_name")),
        "target_course": _present(profile.get("target_course")),
        "degree_level": _present(profile.get("degree_level")),
        "preferred_countries": _present(profile.get("preferred_countries")),
        "home_country": _present(profile.get("home_country")),
        "grading": gpa_percent(profile) is not None,
        "english_tests": _present(profile.get("english_tests")),
        "budget": _present(profile.get("budget_text"))
        or _present(profile.get("budget_per_year_usd")),
        "intake_session": _present(profile.get("intake_session")),
        "work_experience_years": _present(
            profile.get("work_experience_years")),
        "sop_answers": sum(1 for k in _SOP_ANSWER_KEYS
                           if _present(profile.get(k))) >= 3,
    }
    score, missing, filled = 0, [], []
    for field, (label, weight) in PROFILE_FIELDS.items():
        if checks[field]:
            score += weight
            filled.append(field)
        else:
            missing.append({"field": field, "label": label,
                            "weight": weight})
    missing.sort(key=lambda m: -m["weight"])
    return {"score": score, "filled": filled, "missing": missing}


def profile_fingerprint(profile: Dict[str, Any]) -> str:
    """Stable hash of the canonical profile: same profile, same print.

    Lets a multi-application evaluation prove one profile fed every
    application, and lets the UI warn if the profile changed after a
    readiness/badge result was issued.
    """
    canonical = json.dumps(profile, sort_keys=True, default=str,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def english_score(profile: Dict[str, Any],
                  test: str = "IELTS") -> Optional[float]:
    """Best recorded score for one English test, tolerant of key styles."""
    tests = profile.get("english_tests")
    if not isinstance(tests, dict):
        return None
    want = re.sub(r"[^a-z]", "", test.lower())
    for key, value in tests.items():
        if want in re.sub(r"[^a-z]", "", str(key).lower()):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    return None
