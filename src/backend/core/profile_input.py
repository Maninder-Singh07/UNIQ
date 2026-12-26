"""Allowlisted student-profile normalisation for phase 3 endpoints.

Chat / match-score requests carry a small profile for personalisation
(IELTS, budget + currency, target course, grade, backlogs, credits).
Only the fields named here are ever read; anything else a client sends
(name, email, phone, documents, free-text notes) is ignored at this
boundary, never stored, never echoed, and never sent to an AI provider.
There is no persistence anywhere in the phase 3 path: the profile is
used for the single response and discarded.

Both camelCase (frontend) and snake_case (prototype/API) spellings are
accepted. Out-of-range or non-finite values become ``None`` (unknown),
never a guessed score: an IELTS 99 must not read as "requirement met".
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

_CREDIT_AREAS = ("computer_science", "mathematics", "programming",
                 "thesis_project")
_BANDS = ("listening", "reading", "writing", "speaking")


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        try:
            out = float(text)
        except ValueError:
            return None
        return out if math.isfinite(out) else None
    return None


def _text(raw: Dict[str, Any], *keys: str, cap: int = 120) -> Optional[str]:
    for key in keys:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            # Strip control characters: profile text is reflected in
            # detail lines, raw ESC/NUL would be log/terminal injection.
            cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", value).strip()
            return cleaned[:cap] or None
    return None


def _first_num(raw: Dict[str, Any], *keys: str) -> Optional[float]:
    for key in keys:
        if raw.get(key) is not None:
            return _num(raw.get(key))
    return None


def _ielts(value: Optional[float]) -> Optional[float]:
    if value is None or not 0 < value <= 9:
        return None
    return value if abs(value * 2 - round(value * 2)) < 1e-9 else None


def normalise_profile(raw: Any) -> Dict[str, Any]:
    """Canonical profile dict; every key always present, None = unknown."""
    if not isinstance(raw, dict):
        raw = {}
    profile: Dict[str, Any] = {
        "ielts": None, "toefl": None, "pte": None,
        "ielts_bands": {}, "budget_amount": None, "budget_currency": None,
        "budget_basis": "yearly", "target_course": None, "country": None,
        "home_country": None, "grade_percent": None, "backlogs": None,
        "subject_credits": {}, "documents_held": None, "intake": None,
        "degree_level": None, "background": None,
    }

    tests = raw.get("englishTests") or raw.get("english_tests") or {}
    if isinstance(tests, dict):
        for name, score in list(tests.items())[:20]:
            value = _num(score)
            key = str(name).strip().lower()
            if value is None:
                continue
            if "ielts" in key and profile["ielts"] is None:
                profile["ielts"] = _ielts(value)
            elif key.startswith("toefl") and "essential" not in key \
                    and profile["toefl"] is None and 0 < value <= 120:
                profile["toefl"] = value
            elif ("pte" in key or "pearson" in key) \
                    and profile["pte"] is None and 10 <= value <= 90:
                profile["pte"] = value
    direct_ielts = _ielts(_first_num(raw, "ielts", "ieltsOverall",
                                     "ielts_overall"))
    if direct_ielts is not None:
        profile["ielts"] = direct_ielts
    toefl = _first_num(raw, "toefl", "toeflIbt", "toefl_ibt")
    if toefl is not None and 0 < toefl <= 120:
        profile["toefl"] = toefl
    pte = _first_num(raw, "pte", "pteAcademic")
    if pte is not None and 10 <= pte <= 90:
        profile["pte"] = pte

    bands = raw.get("ieltsBandScores") or raw.get("ielts_bands") or {}
    if isinstance(bands, dict):
        for name, score in bands.items():
            key = str(name).strip().lower()
            value = _ielts(_num(score))
            if key in _BANDS and value is not None:
                profile["ielts_bands"][key] = value

    basis = _text(raw, "budgetBasis", "budget_basis", cap=20)
    if basis and basis.lower() in ("yearly", "total"):
        profile["budget_basis"] = basis.lower()
    amount = _first_num(raw, "budgetAmount", "budget_amount", "budget")
    currency = _text(raw, "budgetCurrency", "budget_currency", cap=3)
    if amount is None and profile["budget_basis"] == "total":
        amount = _first_num(raw, "totalBudgetInr", "total_budget_inr")
        currency = currency or "INR"
    if amount is None:
        budget_text = _text(raw, "budgetText", "budget_text", cap=100)
        if budget_text:
            # Reuse the existing budget parser (lakh/crore/currency
            # words). It returns a USD figure; label it USD honestly
            # rather than pretending the student's currency survived.
            from . import models as _models
            home = _text(raw, "homeCountry", "home_country") or "Other"
            parsed = _models.parse_budget(budget_text, home)
            if parsed.ok and parsed.amount_usd > 0:
                amount, currency = float(parsed.amount_usd), "USD"
    if amount is not None and 0 < amount <= 1_000_000_000:
        profile["budget_amount"] = amount
        if currency and re.fullmatch(r"[A-Za-z]{3}", currency):
            profile["budget_currency"] = currency.upper()

    profile["target_course"] = _text(raw, "targetCourse", "target_course",
                                     "course", cap=120)
    countries = raw.get("preferredCountries") or raw.get("preferred_countries")
    if isinstance(countries, list) and countries:
        first = countries[0]
        if isinstance(first, str) and first.strip():
            profile["country"] = first.strip()[:60]
    profile["country"] = profile["country"] or _text(
        raw, "country", "preferredCountry", cap=60)
    profile["home_country"] = _text(raw, "homeCountry", "home_country",
                                    cap=60)

    percent = _first_num(raw, "gradePercent", "grade_percent",
                         "percent", "percentage")
    if percent is None:
        system = _text(raw, "gradingSystem", "grading_system", cap=50)
        value = _first_num(raw, "gradingValue", "grading_value")
        if system and value is not None:
            from . import models as _models
            parsed = _models.normalize_academic(system, str(value))
            if parsed.ok:
                percent = float(parsed.percent)
    if percent is not None and 0 < percent <= 100:
        profile["grade_percent"] = percent

    backlogs = _first_num(raw, "backlogs", "backlogCount")
    if backlogs is not None and 0 <= backlogs <= 100:
        profile["backlogs"] = int(backlogs)

    credits = raw.get("subjectCredits") or raw.get("subject_credits") or {}
    if isinstance(credits, dict):
        for name, value in credits.items():
            key = str(name).strip().lower()
            number = _num(value)
            if key in _CREDIT_AREAS and number is not None \
                    and 0 < number <= 400:
                profile["subject_credits"][key] = number

    documents = raw.get("documentsHeld")
    if documents is None:
        documents = raw.get("documents_held")
    if isinstance(documents, list):
        held: List[str] = []
        for item in documents[:30]:
            if isinstance(item, str) and item.strip():
                held.append(re.sub(r"[\x00-\x1f\x7f]", " ",
                                   item).strip()[:60])
        profile["documents_held"] = held

    profile["intake"] = _text(raw, "intake", "intakeSession",
                              "intake_session", cap=50)
    profile["degree_level"] = _text(raw, "degreeLevel", "degree_level",
                                    cap=50)
    profile["background"] = _text(raw, "background", "degreeField",
                                  "degree_field", "undergraduateField",
                                  cap=120)
    return profile


def profile_fields_used(profile: Dict[str, Any]) -> List[str]:
    """Names (never values beyond what the answer itself states)."""
    used = []
    for key in ("ielts", "toefl", "pte", "budget_amount", "target_course",
                "country", "grade_percent", "backlogs", "background",
                "intake", "degree_level", "home_country"):
        if profile.get(key) is not None:
            used.append(key)
    if profile.get("ielts_bands"):
        used.append("ielts_bands")
    if profile.get("subject_credits"):
        used.append("subject_credits")
    if profile.get("documents_held") is not None:
        used.append("documents_held")
    return used
