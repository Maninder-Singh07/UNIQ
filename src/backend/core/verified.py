"""Verified-depth programme store: load, server-validate, gate, rank.

Additive beside the legacy seed/formula data (SCHEMA-PROPOSAL.md).
One record per real programme in ``data/verified-programmes.json``,
every load-bearing field sourced from an official page. Suspended
(and stale/retired) records stay in the file with explicit unknowns
but are never ranked as verified.

Security (Maninder's 3 standing skills): eligibility, cost and
ranking logic lives only on the server; records are validated on
load and the verified section fails closed (empty + note) if the
data does not validate. No synthesized field (acceptance, salary,
placement, scholarship, chance/fit percentage) may exist on a
verified record, and none is emitted. The beta gate for SOP /
upload / apply is untouched by this module.

Money: planning rates checked 24 Dec 2026, EUR 1 = Rs 99 and
GBP 1 = Rs 119 (sample-report basis). The legacy July 2026 FX in
models.py is NOT used for verified totals. The student's
``budget_per_year_usd`` is converted to INR at Rs 86/USD approx
only for the within/over-budget comparison against per-year INR.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "verified-programmes.json"

EUR_INR = 99.0
GBP_INR = 119.0
CAD_INR = 65.0  # Bank of Canada 24 Dec 2026: CAD 1 = Rs 64.77, rounded up
AUD_INR = 60.0  # Federal Bank 22 Dec 2026: AUD 1 ~ Rs 59.1, rounded up
USD_INR_BUDGET = 86.0  # approx, budget comparison only (see module docstring)
RATE_NOTE = (
    "Planning rates checked 24-25 Dec 2026: EUR 1 = Rs 99, GBP 1 = Rs 119, CAD 1 = Rs 65, AUD 1 = Rs 60. "
    "Rupee totals are planning estimates; confirm the live rate before paying. "
    "International fees usually rise each year; multi-year totals assume no rise. "
    "Your yearly budget is compared in rupees at about Rs 86 per US dollar."
)
_CURRENCY_INR = {"EUR": EUR_INR, "GBP": GBP_INR, "CAD": CAD_INR, "AUD": AUD_INR}
_CURRENCY_SYMBOL = {"EUR": "€", "GBP": "£", "CAD": "CA$", "AUD": "A$"}
_COUNTRY_CURRENCY = {"Germany": "EUR", "United Kingdom": "GBP",
                     "Canada": "CAD", "Australia": "AUD",
                     "Ireland": "EUR", "Netherlands": "EUR",
                     "France": "EUR", "Italy": "EUR"}
_CORRIDOR_COUNTRIES = set(_COUNTRY_CURRENCY)
# Canonical course names (models.resolve_course output) in the corridor.
_CORRIDOR_COURSES = {
    "Computer Science", "Information Technology", "Artificial Intelligence",
    "Cybersecurity", "Data Science", "Software Engineering",
    "Computer Engineering",
}
_STATUSES = {"verified", "stale", "suspended", "retired"}
_LANGUAGES = {"english", "german", "mixed"}
_CONFIDENCE = {"high", "medium", "low"}
_GRADE_SYSTEMS = {"german-grade", "uk-class", "honours-class", "india-percent", "cgpa",
                  "none-published"}
_TUITION_PERIODS = {"per-semester", "per-year", "total"}
_LIVING_PERIODS = {"per-year", "per-month", "9-months", "total"}
# Aggregators can never source a verified field (schema rule 5).
_AGGREGATOR_DOMAINS = (
    "mastersportal", "studyportals", "topuniversities", "shiksha",
    "collegedunia", "educations.com", "findamasters", "postgrad",
    "hotcourses", "idp.com", "leverageedu", "yocket", "graduateland",
    "bachelorsportal", "phdportal", "distancelearningportal",
)
# Synthesized fields are banned on verified records (schema rule 8).
_BANNED_KEY_PARTS = ("acceptance", "salary", "placement", "scholarship",
                     "chance", "fit_score", "fitscore", "admission_rate")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class VerifiedDataError(ValueError):
    """Verified data failed server-side validation; fail closed."""


# ---------------------------------------------------------------------------
# Validation (server-side, on load; never trust the file blindly)
# ---------------------------------------------------------------------------

def _is_number(v: Any) -> bool:
    # Finite only: NaN tuition passed ">= 0" and infinity crashed
    # programme_costs on round() (lane B property fuzz). A non-finite
    # student score/budget is likewise no proof at all.
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def _valid_https_url(url: Any) -> bool:
    if not isinstance(url, str) or any(c.isspace() for c in url):
        return False
    parsed = urlparse(url)
    # hostname, not netloc: "https://www.uni-passau.de@evil.example/x"
    # has the real host evil.example behind userinfo that reads as
    # the official domain (lane B). Userinfo is never official.
    if parsed.scheme != "https" or not parsed.hostname \
            or "." not in parsed.hostname \
            or parsed.username or parsed.password:
        return False
    host = parsed.hostname.lower()
    return not any(bad in host for bad in _AGGREGATOR_DOMAINS)


def _valid_date(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _ielts_ok(v: Any) -> bool:
    return v is None or (_is_number(v) and 0 <= v <= 9
                         and float(v * 2).is_integer())


# Every record in this store is a master's programme; a PhD or
# bachelor's record merged by mistake must fail closed, not rank
# as a verified master's (lane B).
_MASTER_DEGREES = {"msc", "m.sc.", "m.sc", "ms", "m.s.", "ma", "m.a.",
                   "meng", "m.eng.", "mcs", "mcsc", "mcompsc", "mcomp",
                   "master", "masters", "master's"}
# Canonical fields plus the one suspended adjacent field in the data.
_KNOWN_FIELDS = {"computer science", "information technology",
                 "artificial intelligence", "ai", "cybersecurity",
                 "cyber security", "data science", "software engineering",
                 "computer engineering", "information systems"}


def _banned_keys(obj: Any) -> List[str]:
    """Synthesized-field keys at any nesting depth (lane B: a nested
    grade_rule.acceptance_rate previously passed validation)."""
    found: List[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if any(part in str(key).lower() for part in _BANNED_KEY_PARTS):
                found.append(str(key))
            found.extend(_banned_keys(value))
    elif isinstance(obj, list):
        for value in obj:
            found.extend(_banned_keys(value))
    return found


def validate_programme(rec: Any) -> List[str]:
    """Return validation errors for one record ([] means valid)."""
    if not isinstance(rec, dict):
        return ["record is not an object"]
    pid = rec.get("programme_id") or "<missing programme_id>"
    errs: List[str] = []

    def err(msg: str) -> None:
        errs.append(f"{pid}: {msg}")

    for key in _banned_keys(rec):
        err(f"synthesized field {key!r} is banned on verified records")
    if not isinstance(rec.get("programme_id"), str) \
            or not _SLUG_RE.match(rec["programme_id"]):
        err("programme_id must be a stable slug")
    for field in ("institution_name", "country", "city", "programme_name",
                  "degree", "field", "application_route"):
        if not isinstance(rec.get(field), str) or not rec[field].strip():
            err(f"{field} must be a non-empty string")
    if rec.get("country") not in _COUNTRY_CURRENCY:
        err("country must be a corridor country: " + ", ".join(sorted(_COUNTRY_CURRENCY)))
    if rec.get("status") not in _STATUSES:
        err(f"status must be one of {sorted(_STATUSES)}")
    if str(rec.get("degree") or "").strip().lower() not in _MASTER_DEGREES:
        err("degree must be a master's degree (this store is master's only)")
    field_key = re.sub(r"\s+", " ", str(rec.get("field") or "")
                       .strip().lower().replace("-", " "))
    if field_key not in _KNOWN_FIELDS:
        err("field must be a known corridor field")
    if rec.get("aps_required_india") not in (True, False, None, "unknown"):
        err("aps_required_india must be true/false/null/'unknown'")
    if rec.get("german_level_required") is not None \
            and not isinstance(rec.get("german_level_required"), str):
        err("german_level_required must be a string or null")
    if rec.get("conflict_note") is not None \
            and not isinstance(rec.get("conflict_note"), str):
        err("conflict_note must be a string or null")
    if not _valid_https_url(rec.get("official_programme_url")):
        err("official_programme_url must be an https official page, "
            "not an aggregator")
    if rec.get("language_of_instruction") not in _LANGUAGES:
        err(f"language_of_instruction must be one of {sorted(_LANGUAGES)}")
    if rec.get("confidence") not in _CONFIDENCE:
        err(f"confidence must be one of {sorted(_CONFIDENCE)}")
    if not isinstance(rec.get("conversion_course"), bool):
        err("conversion_course must be true/false")
    if not _valid_date(rec.get("last_verified_on")):
        err("last_verified_on must be an ISO date")
    sources = rec.get("sources")
    if not isinstance(sources, list) or not sources:
        err("sources must be a non-empty list")
    else:
        for src in sources:
            if not isinstance(src, dict) or not _valid_https_url(src.get("url")):
                err("every source needs an https official url")
                break
            if not _valid_date(src.get("checked_on")):
                err("every source needs a checked_on date")
                break

    expected_currency = _COUNTRY_CURRENCY.get(rec.get("country"))
    # Generous sanity caps: a misplaced decimal (tuition 1,700,000)
    # must fail closed instead of ranking as a real price.
    amount_caps = {"tuition_amount": 500_000,
                   "semester_fee_amount": 50_000,
                   "deposit_amount": 200_000}
    for amount_field, currency_field in (
            ("tuition_amount", "tuition_currency"),
            ("semester_fee_amount", "semester_fee_currency"),
            ("deposit_amount", "deposit_currency")):
        amount, currency = rec.get(amount_field), rec.get(currency_field)
        if amount is not None:
            if not _is_number(amount) or amount < 0 \
                    or amount > amount_caps[amount_field]:
                err(f"{amount_field} must be a number between 0 and "
                    f"{amount_caps[amount_field]} or null (unknown)")
        # A stated currency must match the country even when the
        # amount is still unknown (lane B).
        if currency is not None and currency != expected_currency:
            err(f"{currency_field} must be {expected_currency} "
                f"for {rec.get('country')}")
        elif amount is not None and currency != expected_currency:
            err(f"{currency_field} must be {expected_currency} "
                f"for {rec.get('country')}")
    if rec.get("tuition_period") is not None \
            and rec.get("tuition_period") not in _TUITION_PERIODS:
        err(f"tuition_period must be one of {sorted(_TUITION_PERIODS)}")
    elif rec.get("tuition_amount") is not None \
            and rec.get("tuition_period") not in _TUITION_PERIODS:
        err(f"tuition_period must be one of {sorted(_TUITION_PERIODS)}")

    if not _ielts_ok(rec.get("ielts_overall")):
        err("ielts_overall must be null (unknown) or 0-9 in 0.5 steps")
    if not _ielts_ok(rec.get("ielts_subscore_min")):
        err("ielts_subscore_min must be null or 0-9 in 0.5 steps")
    overall, sub = rec.get("ielts_overall"), rec.get("ielts_subscore_min")
    if _is_number(overall) and _is_number(sub) and sub > overall:
        err("ielts_subscore_min cannot exceed ielts_overall")

    grade = rec.get("grade_rule")
    if not isinstance(grade, dict) or grade.get("system") not in _GRADE_SYSTEMS:
        err(f"grade_rule.system must be one of {sorted(_GRADE_SYSTEMS)}")
    elif any(grade.get(k) is not None and not isinstance(grade.get(k), str)
             for k in ("value", "note")):
        err("grade_rule.value/note must be strings or null")
    living = rec.get("living_basis")
    if living is not None:
        if not isinstance(living, dict):
            err("living_basis must be an object or null (unknown)")
        else:
            if living.get("currency") != expected_currency:
                err(f"living_basis.currency must be {expected_currency}")
            if living.get("period") not in _LIVING_PERIODS:
                err(f"living_basis.period must be one of {sorted(_LIVING_PERIODS)}")
            if _living_amount(living.get("amount")) is None:
                err("living_basis.amount must be a positive number or range")
    # Duration sanity: 0.1 months or 600 semesters is a data typo,
    # and it silently rescales every total/per-year figure.
    for field, low, high in (("duration_semesters", 1, 12),
                             ("duration_months", 3, 72)):
        v = rec.get(field)
        if v is not None and (not _is_number(v) or not low <= v <= high):
            err(f"{field} must be between {low} and {high} "
                "or null (unknown)")
    months, semesters = rec.get("duration_months"), rec.get("duration_semesters")
    if _is_number(months) and _is_number(semesters) \
            and not 1 <= semesters * 12 / months <= 4:
        err("duration_months/semesters imply an impossible terms-per-year")
    for field in ("intakes", "other_tests"):
        value = rec.get(field)
        if not isinstance(value, list) \
                or any(not isinstance(x, str) for x in value):
            err(f"{field} must be a list of strings")
    credit_rules = rec.get("subject_credit_rules")
    if not isinstance(credit_rules, list):
        err("subject_credit_rules must be a list")
    else:
        for rule in credit_rules:
            if isinstance(rule, str):
                continue
            if not isinstance(rule, dict) \
                    or not isinstance(rule.get("area"), str) \
                    or (rule.get("ects_or_credits") is not None
                        and (not _is_number(rule.get("ects_or_credits"))
                             or not 0 < rule["ects_or_credits"] <= 400)):
                err("each subject_credit_rules entry needs an area "
                    "string and a sane ects_or_credits or null")
                break
    unknowns = rec.get("unknowns")
    if not isinstance(unknowns, list) or any(
            not (isinstance(u, str)
                 or (isinstance(u, dict)
                     and isinstance(u.get("field"), str)))
            for u in unknowns):
        err("unknowns must be strings or objects with a field name")
    return errs


def validate_programmes(records: Any) -> List[str]:
    if not isinstance(records, list) or not records:
        return ["programmes must be a non-empty list"]
    errs: List[str] = []
    seen = set()
    for rec in records:
        errs.extend(validate_programme(rec))
        pid = rec.get("programme_id") if isinstance(rec, dict) else None
        if pid in seen:
            errs.append(f"{pid}: duplicate programme_id")
        seen.add(pid)
    return errs


@lru_cache(maxsize=4)
def _load_cached(path_str: str) -> Tuple[Dict[str, Any], ...]:
    raw = json.loads(Path(path_str).read_text(encoding="utf-8"))
    records = raw.get("programmes") if isinstance(raw, dict) else raw
    errs = validate_programmes(records)
    if isinstance(raw, dict) and isinstance(records, list):
        # Header metadata must agree with the records it describes:
        # the expansion merge left countries summing to the old
        # 40-record pilot beside 111 records (lane B).
        if raw.get("count") is not None and raw["count"] != len(records):
            errs.append("header count does not match programmes length")
        countries = raw.get("countries")
        if isinstance(countries, dict):
            actual: Dict[str, int] = {}
            for rec in records:
                if isinstance(rec, dict):
                    actual[rec.get("country")] = \
                        actual.get(rec.get("country"), 0) + 1
            if countries != actual:
                errs.append("header countries do not match programme records")
    if errs:
        raise VerifiedDataError("; ".join(errs[:10]))
    return tuple(records)


def load_verified_programmes(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load + server-validate every record (suspended included).

    Raises VerifiedDataError on any invalid record so callers fail
    closed instead of ranking unvalidated data.
    """
    return list(_load_cached(str(path or DATA_PATH)))


# ---------------------------------------------------------------------------
# Corridor match
# ---------------------------------------------------------------------------

def _student_value(student: Any, name: str, default: Any = None) -> Any:
    if isinstance(student, dict):
        return student.get(name, default)
    return getattr(student, name, default)


_DEGREE_CANON = {
    "master's": "Master's", "masters": "Master's", "master": "Master's",
    "ms": "Master's", "msc": "Master's", "m.sc": "Master's",
    "graduate": "Master's", "pg": "Master's", "postgraduate": "Master's",
    "bachelor's": "Bachelor's", "bachelors": "Bachelor's",
    "bachelor": "Bachelor's", "bs": "Bachelor's", "bsc": "Bachelor's",
    "undergraduate": "Bachelor's", "ug": "Bachelor's",
    "phd": "PhD", "ph.d": "PhD", "ph.d.": "PhD", "doctorate": "PhD",
    "doctoral": "PhD",
}
_COURSE_CANON = {c.lower(): c for c in _CORRIDOR_COURSES}
_COUNTRY_CANON = {c.lower(): c for c in _CORRIDOR_COUNTRIES}
_COUNTRY_CANON.update({"italia": "Italy", "italian republic": "Italy",
                       "french republic": "France", "uk": "United Kingdom",
                       "britain": "United Kingdom"})
_COUNTRY_CANON.update({"uk": "United Kingdom", "u.k.": "United Kingdom",
                       "britain": "United Kingdom",
                       "great britain": "United Kingdom",
                       "england": "United Kingdom",
                       "holland": "Netherlands",
                       "deutschland": "Germany"})


def _canon_degree(value: Any) -> str:
    return _DEGREE_CANON.get(str(value or "").strip().lower(),
                             str(value or "").strip())


def _canon_course(value: Any) -> str:
    return _COURSE_CANON.get(str(value or "").strip().lower(),
                             str(value or "").strip())


def _canon_countries(student: Any) -> List[str]:
    countries = _student_value(student, "preferred_countries", []) or []
    if isinstance(countries, str):
        countries = [countries]
    return [_COUNTRY_CANON.get(str(c).strip().lower(), str(c).strip())
            for c in countries if str(c).strip()]


def is_corridor(student: Any) -> bool:
    """Master's + CS/IT/AI/cyber course + country within the verified corridor.

    Case/alias variants ("masters", "computer science", "germany")
    canonicalise here as well as in the service layer, so a direct
    caller cannot silently fall out of (or into) the corridor.
    """
    if _canon_degree(_student_value(student, "degree_level", "")) != "Master's":
        return False
    if _canon_course(_student_value(student, "target_course", "")) \
            not in _CORRIDOR_COURSES:
        return False
    countries = _canon_countries(student)
    return (not countries) or any(c in _CORRIDOR_COUNTRIES for c in countries)


def corridor_programmes(student: Any,
                        programmes: Optional[List[Dict[str, Any]]] = None
                        ) -> List[Dict[str, Any]]:
    """Verified-status programmes in the corridor (suspended excluded)."""
    if not is_corridor(student):
        return []
    records = programmes if programmes is not None else load_verified_programmes()
    countries = _canon_countries(student)
    return [r for r in records
            if r.get("status") == "verified"
            and (not countries or r.get("country") in countries)]


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------

def _living_amount(amount: Any) -> Optional[Tuple[float, bool]]:
    """(amount, was_range). Range strings use the midpoint, noted in display."""
    if _is_number(amount) and 0 < amount <= 200_000:
        return float(amount), False
    if isinstance(amount, str):
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", amount)]
        # A reversed range ("1500-900") is a typo, not a midpoint.
        if len(nums) == 2 and 0 < nums[0] <= nums[1] <= 200_000:
            return (nums[0] + nums[1]) / 2.0, True
        if len(nums) == 1 and 0 < nums[0] <= 200_000:
            return nums[0], False
    return None


def _duration_years(rec: Dict[str, Any]) -> Optional[float]:
    if _is_number(rec.get("duration_months")):
        return rec["duration_months"] / 12.0
    if _is_number(rec.get("duration_semesters")):
        return rec["duration_semesters"] / 2.0
    return None


def _duration_semesters(rec: Dict[str, Any]) -> Optional[float]:
    if _is_number(rec.get("duration_semesters")):
        return float(rec["duration_semesters"])
    if _is_number(rec.get("duration_months")):
        return rec["duration_months"] / 6.0
    return None


def _money(amount: float, currency: str) -> str:
    symbol = _CURRENCY_SYMBOL.get(currency, currency + " ")
    return f"{symbol}{amount:,.0f}" if float(amount).is_integer() \
        else f"{symbol}{amount:,.2f}"


def _lakh(inr: float) -> str:
    return f"Rs {inr / 100000:.1f} lakh"


def programme_costs(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Tuition + semester fee by period/duration; living per year.

    Unknown tuition or living => total and per-year are None (shown
    as unknown, sorted last). Never synthesized.
    """
    years = _duration_years(rec)
    semesters = _duration_semesters(rec)
    currency = _COUNTRY_CURRENCY[rec["country"]]
    rate = _CURRENCY_INR[currency]

    tuition_total = tuition_per_year = None
    tuition_display = "Tuition not published on the official page checked; confirm on the course page"
    if _is_number(rec.get("tuition_amount")):
        amount = float(rec["tuition_amount"])
        period = rec["tuition_period"]
        entry = rec.get("tuition_entry_year")
        entry_note = f", entry {entry}" if entry else ", entry year not stated"
        tuition_display = f"{_money(amount, currency)} {period.replace('-', ' ')}{entry_note}"
        if rec.get("tuition_applies_to"):
            tuition_display += f" ({rec['tuition_applies_to']})"
        if period == "per-semester" and semesters:
            tuition_total = amount * semesters
        elif period == "per-year" and years:
            tuition_total = amount * years
        elif period == "total":
            tuition_total = amount
        if period == "per-semester":
            terms_per_year = (semesters / years) if (semesters and years) else 2
            tuition_per_year = amount * terms_per_year
        elif period == "per-year":
            tuition_per_year = amount
        elif period == "total" and years:
            tuition_per_year = amount / years
    if _is_number(rec.get("semester_fee_amount")):
        fee = float(rec["semester_fee_amount"])
        tuition_display += f" + {_money(fee, currency)} semester fee per semester"
        if tuition_total is not None and semesters:
            tuition_total += fee * semesters
        if tuition_per_year is not None:
            tuition_per_year += fee * ((semesters / years) if (semesters and years) else 2)
    elif rec["country"] == "Germany" and _is_number(rec.get("tuition_amount")):
        tuition_display += "; semester fee not published on the page checked"
        # Total AND per-year would understate without the semester
        # fee: both unknown. (Lane B: per-year stayed known, so a
        # budget verdict could say "within" on an understated cost
        # while the total honestly said unknown.)
        tuition_total = None
        tuition_per_year = None

    living_per_year = None
    living_display = "Living cost basis not published on the official page checked; confirm on the course page"
    living = rec.get("living_basis")
    if isinstance(living, dict):
        parsed = _living_amount(living.get("amount"))
        if parsed:
            amount, was_range = parsed
            period = living["period"]
            if period == "per-year":
                living_per_year = amount
            elif period == "per-month":
                living_per_year = amount * 12
            elif period == "9-months":
                living_per_year = amount / 9.0 * 12.0
            elif period == "total" and years:
                living_per_year = amount / years
            basis = str(living.get("type") or "living basis").replace("-", " ")
            raw = living.get("amount")
            shown = f"{_CURRENCY_SYMBOL[currency]}{raw}" if was_range \
                else _money(amount, currency)
            living_display = f"{shown} {period.replace('-', ' ')} ({basis})"
            if was_range:
                living_display += f"; midpoint {_money(amount, currency)} used"
            if living_per_year is not None and period != "per-year":
                living_display += f", about {_money(living_per_year, currency)} per year"

    total_inr = per_year_inr = None
    if tuition_total is not None and living_per_year is not None and years:
        total_inr = round((tuition_total + living_per_year * years) * rate)
    if tuition_per_year is not None and living_per_year is not None:
        per_year_inr = round((tuition_per_year + living_per_year) * rate)
    if total_inr is not None:
        total_display = f"About {_lakh(total_inr)} for the full programme"
        if per_year_inr is not None:
            total_display += f" ({_lakh(per_year_inr)} per year)"
    else:
        total_display = "Total programme cost unknown until the missing cost above is confirmed"
    return {
        "tuitionDisplay": tuition_display,
        "livingDisplay": living_display,
        "totalProgrammeDisplay": total_display,
        "totalProgrammeInr": total_inr,
        "perYearInr": per_year_inr,
        "tuitionPerYearInr": round(tuition_per_year * rate)
            if tuition_per_year is not None else None,
        "livingPerYearInr": round(living_per_year * rate)
            if living_per_year is not None else None,
        "durationYears": years,
    }


# ---------------------------------------------------------------------------
# Hard gates. Failing a gate => conditional with the named condition,
# never eligible. Unknown rule => undetermined unless a known
# condition already applies.
# ---------------------------------------------------------------------------

def _student_percent(student: Any) -> float:
    """Normalised percent, or 0 (unknown) for an impossible value.

    Lane B: grading_value=150 with cgpa_percent=0 (the shape an
    invalid score takes after normalize_academic refuses it) read
    as 150% here and cleared every grade gate on detail/compare,
    which do not re-run search's academic validation.
    """
    pct = _student_value(student, "cgpa_percent", 0) or 0
    if _is_number(pct) and 0 < pct <= 100:
        return float(pct)
    if _student_value(student, "grading_system", "") == "Percentage":
        v = _student_value(student, "grading_value", 0) or 0
        return float(v) if _is_number(v) and 0 < v <= 100 else 0.0
    return 0.0


def german_grade_approx(percent: float) -> float:
    """Approximate German grade from an Indian percent (Bavarian-style).

    100% -> 1.0, 40% -> 4.0. Indicative only; the university's own
    conversion (uni-assist/APS) decides.
    """
    return round(max(1.0, min(5.0, 1.0 + 3.0 * (100.0 - percent) / 60.0)), 2)


def _is_half_step(v: float) -> bool:
    return abs(v * 2 - round(v * 2)) < 1e-9


def _student_ielts(student: Any) -> Optional[float]:
    tests = _student_value(student, "english_tests", {}) or {}
    scores = [v for k, v in tests.items()
              if "ielts" in str(k).lower() and _is_number(v)
              and 0 < v <= 9 and _is_half_step(float(v))]
    return max(scores) if scores else None


def _student_toefl(student: Any) -> Optional[float]:
    """TOEFL iBT only (0-120 whole scores); Essentials bands excluded."""
    tests = _student_value(student, "english_tests", {}) or {}
    scores = [v for k, v in tests.items()
              if "toefl" in str(k).lower()
              and "essential" not in str(k).lower()
              and _is_number(v) and 0 < v <= 120
              and float(v) == int(float(v))]
    return max(scores) if scores else None


def _student_pte(student: Any) -> Optional[float]:
    """PTE score under any alias (PTE / PTE Academic / Pearson PTE).

    Range-validated 10-90: an out-of-range PTE is no proof at all.
    """
    tests = _student_value(student, "english_tests", {}) or {}
    scores = [v for k, v in tests.items()
              if ("pte" in str(k).lower() or "pearson" in str(k).lower())
              and _is_number(v) and 10 <= v <= 90]
    return max(scores) if scores else None


_IELTS_BANDS = ("listening", "reading", "writing", "speaking")


def _student_bands(student: Any) -> Dict[str, float]:
    raw = _student_value(student, "ielts_band_scores", {}) or {}
    if not isinstance(raw, dict):
        return {}
    return {str(k).strip().lower(): float(v) for k, v in raw.items()
            if str(k).strip().lower() in _IELTS_BANDS
            and _is_number(v) and 0 < v <= 9 and _is_half_step(float(v))}


def _student_credits(student: Any) -> Dict[str, float]:
    raw = _student_value(student, "subject_credits", {}) or {}
    if not isinstance(raw, dict):
        return {}
    allowed = ("computer_science", "mathematics", "programming",
               "thesis_project")
    return {str(k).strip().lower(): float(v) for k, v in raw.items()
            if str(k).strip().lower() in allowed
            and _is_number(v) and 0 < v <= 400}


def _credit_bucket(area: str) -> Optional[str]:
    """Map a published credit-rule area to a broad reported bucket.

    Only unambiguous areas map. Mixed/guide/no-number rules return
    None and stay a named transcript check, never auto-cleared.
    """
    a = area.strip().lower()
    if any(x in a for x in ("guide", "expertise", "comparable", "bachelor",
                            "+", "cs or", "fundamental", "further",
                            "theoretical", "algorithm", "databases",
                            "software engineering", "computer engineering",
                            "independent", "cs fundamentals")):
        return None
    if "thesis" in a or "project" in a:
        return "thesis_project"
    if "mathemat" in a or a == "maths":
        return "mathematics"
    if "programming" in a or "oop" in a:
        return "programming"
    if a in ("computer science", "cs"):
        return "computer_science"
    return None


def stale_reason(rec: Dict[str, Any],
                 today: Optional[date] = None) -> Optional[str]:
    """Why a record is stale: overdue / missing_date / invalid_date.

    Split (batch 4) so a missing or malformed recheck date is never
    worded as a simple overdue recheck, and a future-dated
    last_verified_on is treated as invalid data, not fresh proof.
    """
    today = today or date.today()
    checked = rec.get("last_verified_on")
    if checked:
        try:
            # +1 day grace: verified dates are IST, servers run UTC.
            if date.fromisoformat(str(checked)[:10]) > today.fromordinal(
                    today.toordinal() + 1):
                return "invalid_date"
        except ValueError:
            return "invalid_date"
    due = rec.get("next_recheck_due")
    if not due:
        return "missing_date"
    try:
        due_date = date.fromisoformat(str(due)[:10])
    except ValueError:
        return "invalid_date"
    return "overdue" if today > due_date else None


def is_stale(rec: Dict[str, Any], today: Optional[date] = None) -> bool:
    """True when the official-page recheck date has passed (batch 3)."""
    return stale_reason(rec, today) is not None


# PTE -> IELTS-equivalent bands (same table as models.py).
_PTE_BANDS = [(76, 7.5), (65, 7.0), (58, 6.5), (50, 6.0), (42, 5.5)]


def pte_ielts_equivalent(pte: float) -> float:
    for threshold, band in _PTE_BANDS:
        if pte >= threshold:
            return band
    return 5.0


_TOEFL_BANDS = [(110, 7.5), (100, 7.0), (90, 6.5), (79, 6.0), (60, 5.5)]


def toefl_ielts_equivalent(toefl: float) -> float:
    for threshold, band in _TOEFL_BANDS:
        if toefl >= threshold:
            return band
    return 5.0


def _toefl_acceptance(rec: Dict[str, Any]) -> Tuple[Optional[float], bool]:
    # Per entry, not joined text: "accepted" in a neighbouring
    # entry must not confirm TOEFL/PTE acceptance (lane B).
    threshold, generic = None, False
    for entry in rec.get("other_tests") or []:
        text = str(entry).lower()
        m = re.search(
            r"toefl(?: ibt)?\s*(?:>=|\u2265|at least|minimum)?\s*(\d{2,3})",
            text)
        if m and threshold is None:
            threshold = float(m.group(1))
        generic = generic or bool(re.search(
            r"toefl[^.]{0,40}accepted|accepted[^.]{0,40}toefl", text))
    return threshold, generic


def _pte_acceptance(rec: Dict[str, Any]) -> Tuple[Optional[float], bool]:
    """(explicit PTE threshold on the official page, generic accepted).

    Only what the checked page states: e.g. Bonn/Darmstadt/Freiburg/
    Bremen name PTE 76, RWTH PTE >= 70, Coventry/NTU accept PTE/
    Pearson generally. Silence means acceptance is unconfirmed.
    """
    threshold, generic = None, False
    for entry in rec.get("other_tests") or []:
        text = str(entry).lower()
        m = re.search(r"pte(?: academic)?\s*(?:>=|\u2265)?\s*(\d{2})", text)
        if m and threshold is None:
            threshold = float(m.group(1))
        generic = generic or bool(re.search(
            r"(pte|pearson)[^.]{0,40}accepted|"
            r"accepted[^.]{0,40}(pte|pearson)", text))
    return threshold, generic


# Record `field` values are inconsistent in the data ("computer-science"
# vs "Computer Science", "ai" vs "Artificial Intelligence"): canonicalise
# before comparing with the target course, or filtering breaks silently.
_FIELD_CANON = {
    "computer science": "Computer Science",
    "information technology": "Information Technology",
    "artificial intelligence": "Artificial Intelligence",
    "ai": "Artificial Intelligence",
    "cybersecurity": "Cybersecurity",
    "cyber security": "Cybersecurity",
    "data science": "Data Science",
    "software engineering": "Software Engineering",
    "computer engineering": "Computer Engineering",
}


def canonical_field(rec: Dict[str, Any]) -> str:
    raw = str(rec.get("field") or "").strip().lower().replace("-", " ")
    raw = re.sub(r"\s+", " ", raw)
    return _FIELD_CANON.get(raw, str(rec.get("field") or "").strip())


def course_match(rec: Dict[str, Any], target_course: str) -> Tuple[str, str, str]:
    """("exact"|"adjacent", canonical field, honest note) for a record.

    Exact = the programme field is the target course (or the
    programme name is that course, e.g. Software Systems Engineering
    for a Software Engineering target). Everything else in the
    corridor is adjacent and must be labelled as such, never
    presented as the course the student asked for.
    """
    field = canonical_field(rec)
    target = (target_course or "").strip()
    name = str(rec.get("programme_name") or "").lower()
    exact = bool(target) and (
        field == target
        or (target == "Software Engineering"
            and "software" in name and "engineering" in name)
        or (target == "Information Technology"
            and "information technology" in name)
        or (target == "Data Science" and "data science" in name)
        or (target == "Cybersecurity"
            and ("cyber security" in name or "cybersecurity" in name)))
    if exact:
        return "exact", field, f"Exact course match: {field}."
    return ("adjacent", field,
            f"Adjacent course: this programme is {field}, not "
            f"{target or 'your target course'}; it is shown because it "
            "is a verified programme in the same computing corridor.")


def _grade_gate(rec: Dict[str, Any], percent: float,
                conditions: List[str], undetermined: List[str]) -> str:
    """Append named grade conditions; return a student-terms rule label."""
    rule = rec.get("grade_rule") or {}
    system, value = rule.get("system"), rule.get("value")
    note = rule.get("note")
    india_rule = rec.get("india_percent_rule")
    label_parts = []
    if value:
        label_parts.append(f"{value} ({system})" if system != "none-published"
                           else str(value))
    if india_rule:
        label_parts.append(f"India: {india_rule}")
    if note:
        label_parts.append(str(note))
    label = "; ".join(label_parts) or "No grade floor published on the official page checked"

    india_percents = [float(n) for n in re.findall(
        r"(\d+(?:\.\d+)?)\s*%", str(india_rule or ""))]
    if system == "none-published" and not india_percents:
        # Absence of a published floor is not a pass: qualitative
        # floors ("very high standing") still gate in reality.
        # Lane B: india_percent_rule="unknown" is truthy, so 25
        # verified records skipped this branch AND every later
        # branch (no % to parse, system not uk-class) and passed
        # the grade gate silently at any percent, even 40%.
        undetermined.append(
            "Grade: no numeric grade floor was published on the official "
            f"page checked ({label}); the university may still apply one, "
            "so confirm before treating this as eligible")
        return label
    if system == "cgpa":
        undetermined.append(
            f"Grade: published rule is {label}; UniQ cannot convert your "
            "score to that scale reliably, so confirm the equivalent "
            "before treating this as eligible")
        return label
    if percent <= 0:
        undetermined.append("Grade rule to confirm once your academic score is in the profile: " + label)
        return label
    if system == "german-grade" and value:
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", str(value))]
        if nums:
            # Multi-threshold rules ("1.7 named fields; 1.4
            # otherwise", Trier): clearing only the looser number
            # is a variant to confirm, never a silent pass.
            loosest, strictest = max(nums), min(nums)
            approx = german_grade_approx(percent)
            strictly = "strictly better" in str(value).lower()
            failed = approx >= loosest if strictly else approx > loosest
            if failed:
                conditions.append(
                    f"Grade: needs German grade {value}; your {percent:.0f}% is "
                    f"about German {approx:.1f} (approx conversion, university decides)")
            elif approx > strictest:
                conditions.append(
                    f"Grade: rule varies by background ({value}); your "
                    f"{percent:.0f}% is about German {approx:.1f} (approx), "
                    "confirm which threshold applies to your degree")
            return label
    if system == "india-percent" and value:
        # Percent numbers only: "75% and top 10% of class" must not
        # read 10 as a second floor, while "70% overall and 75%
        # computer science average" (Regina) and "70-75%" (Twente)
        # are two-part/range rules a single overall score cannot
        # silently clear (lane B).
        _value_text = re.sub(r"top\s*\d+(?:\.\d+)?\s*%", "",
                             str(value).lower())
        nums = [float(n) for pair in re.findall(
            r"(\d+(?:\.\d+)?)(?:\s*-\s*(\d+(?:\.\d+)?))?\s*%",
            _value_text) for n in pair if n]
        if not nums:
            nums = [float(n) for n in re.findall(
                r"\d+(?:\.\d+)?", str(value))]
        if nums and percent < min(nums):
            conditions.append(
                f"Grade: needs {value}; your score is {percent:.0f}%")
        elif nums and percent < max(nums):
            conditions.append(
                f"Grade: rule has more than one part ({value}); your "
                f"{percent:.0f}% clears only the lower part, confirm "
                "the rest for your degree")
        elif "top" in str(value).lower():
            conditions.append(f"Grade: confirm the class-rank part of the rule ({value})")
        elif not nums:
            undetermined.append(
                "Grade: published rule has no numeric floor UniQ can "
                f"check ({label}); confirm before treating this as eligible")
        return label
    # UK class / India percent rule.
    if india_rule:
        nums = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*%", str(india_rule))]
        if nums:
            low, high = min(nums), max(nums)
            if percent < low:
                conditions.append(
                    f"Grade: India rule is {india_rule}; your score is {percent:.0f}%")
            elif percent < high:
                conditions.append(
                    f"Grade: India rule varies ({india_rule}); your {percent:.0f}% "
                    "needs the exact variant confirmed for your degree/university")
            return label
    if system in ("uk-class", "honours-class"):
        # Irish honours data writes "2.1"/"2.2" with a dot; without
        # this those records were undetermined at every percent.
        text = (f"{value or ''} {note or ''}".lower()
                .replace("2.1", "2:1").replace("2.2", "2:2"))
        if "2:1" in text:
            threshold, name = 60.0, "2:1"
        elif "2:2" in text or "second" in text:
            threshold, name = 55.0, "2:2 / second class"
        else:
            undetermined.append(
                "Grade: exact class not published on the official page checked "
                f"({label}); confirm before applying")
            return label
        if percent < threshold:
            conditions.append(
                f"Grade: needs {name} (about {threshold:.0f}% from India, "
                f"approx); your score is {percent:.0f}%")
        return label
    # Any rule shape not parsed above is undetermined, never a
    # silent pass (lane B invariant: every record at every percent
    # either clears a parsed floor or names a condition).
    undetermined.append(
        "Grade: published rule could not be checked against your "
        f"score ({label}); confirm before treating this as eligible")
    return label


def _other_tests_gate(rec: Dict[str, Any], student: Any, percent: float,
                      conditions: List[str]) -> None:
    # Only an in-range GRE total is proof: gre_score=1 or 9999
    # (flat-field fallback bypassed the aptitude range check)
    # previously cleared every GRE gate (lane B).
    gre_raw = _student_value(student, "gre_score", 0) or 0
    gre_present = _is_number(gre_raw) and 260 <= gre_raw <= 340
    # A grade exemption may be its own other_tests entry (Paderborn:
    # GRE/dMAT line + "exemption if converted grade better than
    # 1.8"); it must clear the test line it belongs to (lane B).
    grade_exempt = False
    for raw in rec.get("other_tests") or []:
        m = re.search(r"exemption if converted grade better than\s*"
                      r"(\d+(?:\.\d+)?)", str(raw).lower())
        if m and percent > 0 \
                and german_grade_approx(percent) < float(m.group(1)):
            grade_exempt = True
    for raw in rec.get("other_tests") or []:
        text = str(raw)
        low = text.lower()
        # Alternatives, process steps and non-gates are not conditions.
        if any(s in low for s in ("not required", "optional", "strongly encouraged",
                                  "not stated as required", "reference required",
                                  "recommendation", "sop", "pre-cas", "fee from",
                                  "processing fee", "class xii", "standard xii",
                                  "moi", "medium of instruction", "pte accepted",
                                  "pearson", "equivalent english")):
            continue
        if low.startswith(("toefl", "pte", "cambridge")) or \
                ("toefl" in low and "alternativ" in low):
            continue
        if "oral aptitude" in low and "worse than" in low:
            nums = re.findall(r"\d+(?:\.\d+)?", low)
            if percent > 0 and nums and german_grade_approx(percent) <= float(nums[-1]):
                continue  # direct-entry grade met, oral test not triggered
            conditions.append(f"Entrance condition: {text}")
            continue
        if "gre" in low or "gate" in low or "dmat" in low:
            if grade_exempt and "entrance" not in low:
                continue
            # "GRE ... if grade worse than 1.5" (Bamberg) is not
            # triggered by a direct-entry grade.
            worse = re.search(r"grade worse than\s*(\d+(?:\.\d+)?)", low)
            if worse and percent > 0 \
                    and german_grade_approx(percent) <= float(worse.group(1)):
                continue
            if gre_present:
                gre = float(gre_raw)
                # A GATE/dMAT-only rule is not cleared by a GRE
                # total, and an entrance exam with a GRE exemption
                # (Darmstadt: V>=155 Q>=165 AW>=3.5) is not cleared
                # by a total that hides the section split.
                if "gre" not in low:
                    conditions.append(f"Test condition: {text}")
                    continue
                if "entrance" in low and "exemption" in low:
                    conditions.append(
                        "Entrance condition to confirm with section "
                        f"scores/documents: {text}")
                    continue
                quant = re.search(r"quant(?:itative)?[^0-9]{0,20}(?:≥|>=|at least|minimum)?\s*(1[3-7]\d)", low)
                if quant and gre < int(quant.group(1)) + 130:
                    conditions.append(
                        f"Test condition: {text} (your GRE total {gre:.0f} "
                        "does not by itself prove the quant minimum; "
                        "confirm your quant section score)")
                    continue
                # Section minima in any notation: "153V/164Q/4.0AW"
                # (Bamberg), "writing >=4.0", verbal/quant floors.
                section_minima = bool(re.search(
                    r"\b1[3-7]\d\s*[vq]\b|\b[3-6](?:\.\d)?\s*aw\b|"
                    r"(writing|analytical|verbal|quant)[^0-9]{0,25}"
                    r"(?:≥|>=|at least|minimum)\s*\d", low))
                if quant or section_minima or "top" in low \
                        or "percentile" in low:
                    conditions.append(
                        f"Test condition to confirm with section scores: {text}")
                    continue
                continue
            if "exemption if converted grade better than" in low:
                nums = re.findall(r"\d+(?:\.\d+)?", low.split("better than")[-1])
                if percent > 0 and nums and german_grade_approx(percent) < float(nums[0]):
                    continue
            conditions.append(f"Test condition: {text}")
            continue
        if any(s in low for s in ("entrance", "aptitude", "screening",
                                  "assessment", "interview")):
            conditions.append(f"Entrance condition: {text}")


def evaluate_programme(rec: Dict[str, Any], student: Any,
                       today: Optional[date] = None) -> Dict[str, Any]:
    """One verified programme as a RankedResult-shaped dict + verified."""
    conditions: List[str] = []
    undetermined: List[str] = []
    percent = _student_percent(student)
    ielts = _student_ielts(student)
    pte = _student_pte(student)
    toefl = _student_toefl(student)
    bands = _student_bands(student)
    credits = _student_credits(student)
    s_reason = stale_reason(rec, today)
    stale = s_reason is not None
    if s_reason == "overdue":
        undetermined.append(
            "Recheck overdue: this programme was checked on "
            f"{rec.get('last_verified_on') or 'an earlier date'} and its "
            f"recheck was due {rec.get('next_recheck_due') or 'earlier'}; "
            "confirm fees and requirements on the official page before "
            "relying on this card")
    elif stale:
        undetermined.append(
            "Recheck date missing or invalid in UniQ data for this "
            "programme; confirm fees and requirements on the official "
            "page before relying on this card")

    # Degree level: every verified record is a master's programme.
    # Search is corridor-gated, but detail/compare/roadmap evaluate
    # by key directly, so a Bachelor's/PhD profile previously read
    # "eligible" for a master's programme (lane B).
    degree_level = _canon_degree(_student_value(student, "degree_level", ""))
    if degree_level and degree_level != "Master's":
        conditions.append(
            f"Degree level: this is a master's programme; your profile "
            f"is set to {degree_level}, so this is not an eligible "
            "match at that level")

    # Language / German.
    language = rec.get("language_of_instruction") or "unknown"
    german = str(rec.get("german_level_required") or "none")
    german_low = german.lower()
    if language == "german":
        conditions.append("Language: programme is taught in German")
    elif language == "mixed":
        conditions.append("Language: mixed German/English teaching; check module language")
    if german_low == "unknown":
        undetermined.append("German level required is not published on the official page checked; confirm before applying")
    elif german_low.startswith("none if english c1"):
        best_equiv = max([x for x in (ielts,
                                      pte_ielts_equivalent(pte)
                                      if pte is not None else None,
                                      toefl_ielts_equivalent(toefl)
                                      if toefl is not None else None)
                          if x is not None], default=None)
        if best_equiv is None or best_equiv < 7.0:
            conditions.append(f"German/English condition: {german}")
    elif german_low != "none":
        by_when = rec.get("german_by_when")
        conditions.append(f"German {german} required" + (f" ({by_when})" if by_when else ""))

    # English: IELTS overall + subscores, or PTE as an accepted
    # alias alongside IELTS (batch 2). PTE is converted to an
    # IELTS equivalent; where the checked page does not name PTE,
    # acceptance stays a named condition, never silently "met"
    # with no caveat and never "no IELTS score" when PTE is present.
    floor = rec.get("ielts_overall")
    sub_min = rec.get("ielts_subscore_min")
    pte_equiv = pte_ielts_equivalent(pte) if pte is not None else None
    toefl_equiv = toefl_ielts_equivalent(toefl) if toefl is not None else None
    # Strongest English proof in IELTS terms, and which test gave it.
    proof = None  # (equiv, label)
    if ielts is not None:
        proof = (ielts, f"IELTS {ielts:g}")
    if pte_equiv is not None and (proof is None or pte_equiv > proof[0]):
        proof = (pte_equiv, f"PTE {pte:g} (about IELTS {pte_equiv:g})")
    if toefl_equiv is not None and (proof is None or toefl_equiv > proof[0]):
        proof = (toefl_equiv,
                 f"TOEFL iBT {toefl:g} (about IELTS {toefl_equiv:g})")
    # Other English proof in the profile (Duolingo, Cambridge,
    # TOEFL Essentials...): verified gates cannot convert it, but
    # must not claim "no score in your profile" (lane B).
    _tests = _student_value(student, "english_tests", {}) or {}
    other_english = [f"{k} {v:g}" for k, v in _tests.items()
                     if _is_number(v) and v > 0
                     and not any(x in str(k).lower() for x in
                                 ("ielts", "pte", "pearson"))
                     and not (str(k).lower().startswith("toefl")
                              and "essential" not in str(k).lower())]
    # A named official alternative score decides over our IELTS
    # equivalent table: Mannheim names TOEFL iBT >=72 beside an
    # IELTS 6.0 floor, but 72 converts to about IELTS 5.5 here, so
    # meeting the official score read as "below" (lane B).
    _pte_threshold, _ = _pte_acceptance(rec)
    _toefl_threshold, _ = _toefl_acceptance(rec)
    named_met = None
    if pte is not None and _pte_threshold is not None \
            and pte >= _pte_threshold:
        named_met = f"PTE {pte:g} meets the named PTE {_pte_threshold:g} score"
    if toefl is not None and _toefl_threshold is not None \
            and toefl >= _toefl_threshold:
        named_met = (f"TOEFL iBT {toefl:g} meets the named TOEFL iBT "
                     f"{_toefl_threshold:g} score")
    if floor is None:
        english_status = "missing"
        cefr = rec.get("english_cefr")
        undetermined.append(
            "IELTS floor not published on the official page checked"
            + (f" (English level stated as {cefr})" if cefr else "")
            + "; confirm the exact English requirement before applying")
        english_detail = ("English requirement not published on the "
                          "official page checked; confirm on the course page."
                          + (f" Your proof: {proof[1]}." if proof else ""))
    elif proof is None:
        english_status = "missing"
        moi = " Medium-of-instruction proof may be accepted; confirm." \
            if rec.get("moi_accepted") is True else ""
        if other_english:
            conditions.append(
                f"English: IELTS {floor:g} required; your "
                f"{', '.join(other_english)} is in your profile, but "
                "acceptance of that test is not confirmed on the "
                f"official page checked; confirm before applying.{moi}")
            english_detail = (
                f"Needs IELTS {floor:g} or a confirmed equivalent; "
                f"your {', '.join(other_english)} acceptance is not "
                "confirmed on the official page checked.")
        else:
            conditions.append(
                f"English: IELTS {floor:g} required (PTE/TOEFL equivalents "
                f"may be accepted, confirm the exact score); "
                f"no IELTS, PTE or TOEFL score in your profile.{moi}")
            english_detail = (f"Needs IELTS {floor:g} or PTE/TOEFL equivalent; "
                              "no IELTS, PTE or TOEFL score in your profile yet.")
    elif proof[0] < floor and named_met:
        english_status = "met"
        english_detail = (f"{named_met} on the official page checked "
                          f"(IELTS floor {floor:g}).")
        if sub_min is not None:
            conditions.append(
                f"English subscores: at least {sub_min:g} in each IELTS "
                "band (or PTE/TOEFL equivalent) to confirm")
    elif proof[0] < floor:
        english_status = "below"
        conditions.append(
            f"English: IELTS {floor:g} required; your {proof[1]} is below it")
        english_detail = f"Needs IELTS {floor:g}; your {proof[1]} is below it."
    else:
        english_status = "met"
        english_detail = f"{proof[1]} meets the IELTS {floor:g} requirement."
        if proof[1].startswith("PTE"):
            threshold, generic = _pte_acceptance(rec)
            if threshold is not None and pte < threshold:
                conditions.append(
                    f"English: this programme names PTE {threshold:g} on "
                    f"the official page checked; your PTE {pte:g} is "
                    "below that named score")
                english_detail = (
                    f"PTE {pte:g} is about IELTS {pte_equiv:g}, but this "
                    f"programme names PTE {threshold:g}; confirm before applying.")
            elif threshold is None and not generic:
                conditions.append(
                    f"English: PTE {pte:g} is about IELTS {pte_equiv:g} and "
                    f"meets the {floor:g} level, but PTE acceptance is not "
                    "named on the official page checked; confirm this "
                    "programme accepts PTE before applying")
        if proof[1].startswith("TOEFL"):
            t_threshold, t_generic = _toefl_acceptance(rec)
            if t_threshold is not None and toefl < t_threshold:
                conditions.append(
                    f"English: this programme names TOEFL iBT "
                    f"{t_threshold:g} on the official page checked; your "
                    f"TOEFL iBT {toefl:g} is below that named score")
            elif t_threshold is None and not t_generic:
                conditions.append(
                    f"English: TOEFL iBT {toefl:g} is about IELTS "
                    f"{toefl_equiv:g} and meets the {floor:g} level, but "
                    "TOEFL acceptance is not named on the official page "
                    "checked; confirm this programme accepts TOEFL "
                    "before applying")
        if sub_min is not None and proof[1].startswith("IELTS"):
            if len(bands) == 4:
                below = [b for b in _IELTS_BANDS if bands[b] < sub_min]
                if below:
                    conditions.append(
                        "English subscores: at least "
                        f"{sub_min:g} in each band; your "
                        + ", ".join(f"{b} {bands[b]:g}" for b in below)
                        + " is below it")
                else:
                    english_detail += (
                        f" All four bands meet the {sub_min:g} minimum "
                        "(self-reported).")
            elif bands:
                missing = [b for b in _IELTS_BANDS if b not in bands]
                conditions.append(
                    f"English subscores: at least {sub_min:g} in each "
                    "band; add your " + ", ".join(missing)
                    + " band score(s) to confirm")
            else:
                conditions.append(
                    f"English subscores: at least {sub_min:g} in each band to confirm "
                    "(add your four IELTS band scores in the profile)")
        elif sub_min is not None:
            conditions.append(
                f"English subscores: at least {sub_min:g} in each IELTS "
                "band (or PTE/TOEFL equivalent) to confirm")

    if sub_min is None and floor is not None and any(
            isinstance(u, dict) and u.get("field") == "ielts_subscore_min"
            for u in rec.get("unknowns") or []):
        undetermined.append(
            "IELTS subscore minimum not confirmed on the official page "
            "checked; a weak band could still block you, confirm before applying")
    entry_year = str(rec.get("tuition_entry_year") or "")
    _entry_match = re.search(r"(20\d{2})", entry_year)
    _intake_match = re.search(
        r"(20\d{2})", str(_student_value(student, "intake_session", "") or ""))
    if _entry_match and _intake_match \
            and int(_entry_match.group(1)) < int(_intake_match.group(1)):
        # Any entry price older than the student's intake year,
        # not only 2026 prices for a 2027 intake (lane B).
        conditions.append(
            f"Tuition shown is the {entry_year} entry price; confirm the "
            "fee for your intake, it will likely be higher")

    # Grade, credits, other tests, background/conversion.
    grade_label = _grade_gate(rec, percent, conditions, undetermined)
    credit_rules = rec.get("subject_credit_rules") or []
    if credit_rules:
        parts = []
        cleared = []
        for rule in credit_rules:
            if isinstance(rule, dict):
                need = rule.get("ects_or_credits")
                bucket = _credit_bucket(str(rule.get("area") or ""))
                if bucket and _is_number(need) and bucket in credits:
                    if credits[bucket] >= need:
                        cleared.append(
                            f"{rule.get('area')} {need:g} "
                            f"(you reported {credits[bucket]:g}, self-checked)")
                        continue
                    parts.append(
                        f"{rule.get('area')} {need:g} ECTS/credits "
                        f"(you reported {credits[bucket]:g} in that area, "
                        "below the published minimum)")
                    continue
                parts.append(f"{rule.get('area')}"
                             + (f" {need:g} ECTS/credits" if _is_number(need) else "")
                             + (f" ({rule['note']})" if rule.get("note") else ""))
            else:
                parts.append(str(rule))
        if parts:
            conditions.append(
                "Subject-credit check against your transcript: "
                + "; ".join(parts)
                + (" Already met on your reported credits: "
                   + "; ".join(cleared) + "." if cleared else ""))
        # All rules cleared by reported credits: no condition. The
        # university still assesses the transcript; strengths say so.
    _other_tests_gate(rec, student, percent, conditions)
    background = str(rec.get("background_required") or "")
    if rec.get("conversion_course"):
        conditions.append(
            "Conversion course: designed for a background change; check your "
            "degree fits (some conversion courses exclude core computer science)")
    elif background.lower().startswith("unknown"):
        undetermined.append(f"Background requirement not published clearly: {background}")
    elif "not admitted" in background.lower() or "excluded" in background.lower():
        conditions.append(f"Background check: {background}")
    elif background and background not in ("computing", "related-listed",
                                           "numerate", "any"):
        # Even when credit rules exist: the long background text
        # can carry its own gate (Goettingen's online aptitude
        # test) that credit rules do not name (lane B).
        conditions.append(f"Background check: {background}")

    # Backlogs (batch 2): a named conditional note, never a hard
    # rejection without a published rule. Every verified record is
    # currently silent/unknown on backlogs, so say exactly that.
    backlogs = _student_value(student, "backlogs", 0) or 0
    if _is_number(backlogs) and backlogs > 0:
        rule = str(rec.get("backlog_rule") or "unknown").strip()
        if rule.lower() in ("unknown", "", "none", "not published"):
            conditions.append(
                f"Backlogs: you reported {backlogs:g} backlog(s); "
                "this programme does not publish a backlog rule on "
                "the official page checked, so confirm the limit "
                "before applying. This is not a rejection.")
        else:
            conditions.append(
                f"Backlogs: you reported {backlogs:g} backlog(s); "
                f"published rule: {rule}")

    # Course-field match: exact vs adjacent, labelled in the payload.
    match_kind, match_field, match_note = course_match(
        rec, _canon_course(_student_value(student, "target_course", "")))

    intake = str(_student_value(student, "intake_session", "") or "").strip()
    if intake:
        # Season model: Spring Jan-Mar, Summer Apr-Jul, Fall Aug-Nov
        # (German "winter" semester starts Oct, UK September = Fall).
        # Lane B: "Autumn 2027" (accepted by intakes.parse_intake)
        # matched no season and silently passed every intake gate;
        # Australian semester-1/2 and term-1/2/3 starts never
        # matched any season either.
        season_months = {"spring": {1, 2, 3}, "summer": {4, 5, 6, 7},
                         "fall": {8, 9, 10, 11}, "autumn": {8, 9, 10, 11},
                         "winter": {12, 1}}
        month_names = {"january": 1, "february": 2, "march": 3, "april": 4,
                       "may": 5, "june": 6, "july": 7, "august": 8,
                       "september": 9, "october": 10, "november": 11, "december": 12}
        # Australian teaching periods, approx start months.
        period_seasons = {"semester-1": {"spring"}, "term-1": {"spring"},
                          "semester-2": {"summer"}, "term-2": {"summer"},
                          "term-3": {"fall"}, "summer-semester": {"summer"}}
        season_match = re.search(
            r"\b(spring|summer|fall|autumn|winter)\b", intake.lower())
        season = season_match.group(1) if season_match else ""
        year_match = re.search(r"\b(20\d{2})\b", intake)
        year = int(year_match.group(1)) if year_match else None
        starts = [str(x).strip().lower() for x in (rec.get("intakes") or []) if str(x).strip()]
        if not season:
            undetermined.append(
                f"Intake: '{intake}' is not a season UniQ can check "
                "against start dates; confirm your start on the "
                "official page")
        elif not starts:
            conditions.append(f"Intake: start dates not published in checked data; confirm a {intake} start on the official page")
        else:
            matched = False
            for start in starts:
                if start in ("winter", "fall", "autumn"):
                    matched = matched or season in ("fall", "autumn")
                elif start in period_seasons:
                    matched = matched or season in period_seasons[start]
                elif start in season_months:
                    matched = matched or start == season
                elif start in month_names:
                    matched = matched or month_names[start] in season_months[season]
                else:  # dated entry like 2027-09 or 2027-01-22
                    bits = start.split("-")
                    if len(bits) >= 2 and bits[0].isdigit() and bits[1].isdigit():
                        matched = matched or (int(bits[1]) in season_months[season]
                                              and (year is None or int(bits[0]) == year))
            if not matched:
                conditions.append(
                    f"Intake: no {intake} start in checked data "
                    f"(starts: {', '.join(starts)}); plan the next matching start")

    # APS, source conflicts and deposits MUST land before the
    # eligibility verdict below. Lane B P0: these three appends sat
    # after `all_conditions = conditions + undetermined`, so the
    # APS condition (20 verified German records), the APS-unknown
    # note and every conflict_note (41 verified records) were
    # computed and then thrown away, and programmes with a source
    # conflict read "eligible" with zero conditions.
    if rec.get("aps_required_india") is True:
        conditions.append(
            "APS certificate: Indian applicants need an APS certificate "
            "for this programme; apply early, it can take weeks")
    elif rec.get("country") == "Germany" and rec.get("aps_required_india") in (None, "unknown"):
        undetermined.append(
            "APS: whether Indian applicants need an APS certificate was "
            "not confirmed on the page checked; confirm before applying")
    if rec.get("conflict_note"):
        undetermined.append(
            "Source conflict to confirm on the official page: "
            + str(rec["conflict_note"])[:300])
    if _is_number(rec.get("deposit_amount")):
        # Known deposits (incl. India/Punjab full-tuition variants)
        # never reached the payload at all (lane B). Deposits are
        # excluded from the cost totals; say so beside the amount.
        deposit_currency = _COUNTRY_CURRENCY[rec["country"]]
        rule_text = str(rec.get("deposit_rule") or "").strip()
        conditions.append(
            f"Deposit: {_money(float(rec['deposit_amount']), deposit_currency)}"
            + (f" ({rule_text})" if rule_text else "")
            + "; deposits are excluded from the cost total above, "
              "confirm the amount that applies to you before paying")

    if conditions:
        eligibility = "conditional"
    elif undetermined:
        eligibility = "undetermined"
    else:
        eligibility = "eligible"
    all_conditions = conditions + undetermined

    costs = programme_costs(rec)
    per_year_inr = costs["perYearInr"]
    total_inr = costs["totalProgrammeInr"]
    duration_years = costs["durationYears"]
    # Budget comparisons carry a 1-rupee tolerance: a rupee budget
    # round-trips INR -> USD -> INR through the service layer, and
    # an exactly-equal yearly budget read as "stretch" on float
    # error alone (lane B boundary test).
    budget_basis = str(_student_value(student, "budget_basis", "yearly")
                       or "yearly").lower()
    total_budget_inr = _student_value(student, "total_budget_inr", 0) or 0
    if budget_basis == "total" and not (_is_number(total_budget_inr)
                                        and total_budget_inr > 0):
        # Total basis with no valid total budget: budget unknown.
        # Falling through to the yearly comparison would judge the
        # card against a budget the student did not state on this
        # basis (lane B).
        budget_status, budget_rank = "unknown", 3
        budget_note = ("No valid total budget stated — budget not "
                       "checked against the whole-programme cost.")
    elif budget_basis == "total":
        # Total-budget basis (batch 2): compare whole-programme cost
        # with the whole-programme budget. Convert by the programme's
        # own duration where known; where duration (or total) is
        # unknown, assume 2 years and label the assumption in the note.
        assumed_years = duration_years if duration_years else 2.0
        assumption = ("" if duration_years else
                      " Duration is not confirmed for this programme, "
                      "so a 2-year duration is assumed for this "
                      "comparison.")
        if total_inr is not None:
            cost_inr, budget_inr = total_inr, float(total_budget_inr)
            cost_label = f"About {_lakh(cost_inr)} for the full programme"
            basis_label = f"your total budget of {_lakh(budget_inr)}"
        elif per_year_inr is not None:
            cost_inr = per_year_inr * assumed_years
            budget_inr = float(total_budget_inr)
            cost_label = (f"About {_lakh(per_year_inr)} per year "
                          f"(about {_lakh(cost_inr)} over "
                          f"{assumed_years:g} years)")
            basis_label = f"your total budget of {_lakh(budget_inr)}"
        else:
            cost_inr = budget_inr = None
            cost_label = basis_label = ""
        if cost_inr is None:
            # Unknown cost is its own status, never "stretch":
            # "slightly over" asserts an overage nobody knows
            # (live-test lane C H3). Rank 3 keeps it after over.
            budget_status, budget_rank = "unknown", 3
            budget_note = ("Cost not published — budget not checked. "
                           "Programme cost unknown until the missing "
                           "cost is confirmed; not counted as within "
                           "your total budget." + assumption)
        elif cost_inr <= budget_inr + 1:
            budget_status, budget_rank = "within", 0
            budget_note = f"{cost_label}, within {basis_label}." + assumption
        elif cost_inr <= budget_inr * 1.15 + 1:
            budget_status, budget_rank = "stretch", 1
            budget_note = (f"{cost_label}, slightly over "
                           f"{basis_label}.") + assumption
        else:
            budget_status, budget_rank = "over", 2
            budget_note = f"{cost_label}, over {basis_label}." + assumption
    else:
        budget_basis = "yearly"
        budget_usd = _student_value(student, "budget_per_year_usd", 0) or 0
        # Yearly comparison in INR: budget_per_year_usd x Rs 86 approx.
        budget_inr = budget_usd * USD_INR_BUDGET if _is_number(budget_usd) else 0
        if per_year_inr is None:
            budget_status, budget_rank = "unknown", 3
            budget_note = ("Cost not published — budget not checked. "
                           "Yearly cost unknown until the missing cost "
                           "is confirmed; not counted as within budget.")
        elif budget_inr <= 0:
            budget_status, budget_rank = "stretch", 1
            budget_note = f"About {_lakh(per_year_inr)} per year; no yearly budget stated to compare."
        elif per_year_inr <= budget_inr + 1:
            budget_status, budget_rank = "within", 0
            budget_note = f"About {_lakh(per_year_inr)} per year, within your stated yearly budget."
        elif per_year_inr <= budget_inr * 1.15 + 1:
            budget_status, budget_rank = "stretch", 1
            budget_note = f"About {_lakh(per_year_inr)} per year, slightly over your stated yearly budget."
        else:
            budget_status, budget_rank = "over", 2
            budget_note = f"About {_lakh(per_year_inr)} per year, over your stated yearly budget."

    if english_status == "missing" and proof is None and not other_english:
        fit_label = "Needs English score"
    elif eligibility == "eligible":
        fit_label = ("Verified eligible on checked rules"
                     if budget_status == "within" else
                     "Verified eligible on checked rules, check budget")
    elif eligibility == "conditional":
        fit_label = "Verified, conditions to meet"
    else:
        fit_label = "Verified, details to confirm"

    unknowns = []
    for item in rec.get("unknowns") or []:
        if isinstance(item, dict):
            unknowns.append(f"{item.get('field')}: {item.get('reason')}"
                            if item.get("reason") else str(item.get("field")))
        else:
            unknowns.append(str(item))
    duration_label = (f"{costs['durationYears']:g} years"
                      if costs["durationYears"] else "Duration not confirmed")
    window = rec.get("application_window") or {}
    deadlines = "; ".join(str(window[k]) for k in ("opens", "closes", "pattern_note")
                          if isinstance(window, dict) and window.get(k))
    strengths = [f"Checked on official page {rec.get('last_verified_on')}"]
    if stale:
        strengths.append("Recheck overdue — confirm before relying on this card"
                         if s_reason == "overdue" else
                         "Recheck date missing/invalid — confirm before relying on this card")
    if language == "english":
        strengths.append("Taught in English")
    if rec.get("conversion_course"):
        strengths.append("Conversion course")
    if match_kind == "exact":
        strengths.append("Exact course match")
    if budget_status == "within":
        strengths.append("Within your total budget on verified costs"
                         if budget_basis == "total" else
                         "Within your yearly budget on verified costs")

    university = {
        "key": rec["programme_id"],
        "name": rec["institution_name"],
        "officialUrl": rec["official_programme_url"],
        "country": rec["country"],
        "city": rec["city"],
        "institutionType": ("University of Applied Sciences" if "Applied Sciences" in rec["institution_name"] else "University"),
        "qsRank": None, "theRank": None, "nationalRank": None,
        "subjectStrengths": [],
        "courseName": f"{rec['degree']} {rec['programme_name']}",
        "courseCategory": match_field,
        "degreeLevel": "Master's",
        "durationYears": costs["durationYears"] or 0,
        # Approx USD mirrors of the verified INR figures (Rs 86/USD),
        # for legacy shape only; verified displays carry the real costs.
        "tuitionUsdPerYear": round(costs["tuitionPerYearInr"] / USD_INR_BUDGET)
            if costs["tuitionPerYearInr"] is not None else 0,
        "livingCostUsdPerYear": round(costs["livingPerYearInr"] / USD_INR_BUDGET)
            if costs["livingPerYearInr"] is not None else 0,
        "totalCostUsdPerYear": round(per_year_inr / USD_INR_BUDGET)
            if per_year_inr is not None else 0,
        "avgGradSalaryUsd": 0,
        "scholarships": [],
        "ieltsRequired": floor or 0,
        "toeflRequired": 0, "pteRequired": 0, "duolingoRequired": 0,
        "gpaRequiredPercent": 0,
        "greGmatNote": "; ".join(str(t) for t in rec.get("other_tests") or [])
            or "No GRE/GMAT condition on the official page checked",
        "acceptanceRatePercent": 0,
        "intakes": list(rec.get("intakes") or []),
        "deadlines": deadlines,
        "placementRatePercent": 0,
        "internshipSupport": False,
        "studentPopulation": 0,
        "internationalStudentPercent": 0,
        "campusFacilities": [],
        "eligibilityCriteria": grade_label,
        "campusHighlight": "", "facultyHighlight": "",
        "curriculumHighlight": "", "topRecruiters": [],
        "logoUrl": "https://www.google.com/s2/favicons?domain="
                   + urlparse(rec["official_programme_url"]).netloc + "&sz=128",
        "monogram": "".join(w[0] for w in rec["institution_name"].split()
                            if w[:1].isupper())[:2].upper(),
    }
    verified = {
        "programmeId": rec["programme_id"],
        "status": rec["status"],
        "checkedOn": rec.get("last_verified_on"),
        "sourceUrl": rec["official_programme_url"],
        "confidence": rec.get("confidence"),
        "confidenceReason": rec.get("confidence_reason"),
        "unknowns": unknowns,
        "conditions": all_conditions,
        "tuitionDisplay": costs["tuitionDisplay"],
        "livingDisplay": costs["livingDisplay"],
        "totalProgrammeDisplay": costs["totalProgrammeDisplay"],
        "totalProgrammeInr": costs["totalProgrammeInr"],
        "perYearInr": per_year_inr,
        "rateNote": RATE_NOTE,
        "language": language,
        "germanLevel": german,
        "conversionCourse": bool(rec.get("conversion_course")),
        "gradeRule": grade_label,
        "ieltsOverall": floor,
        "otherTests": [str(t) for t in rec.get("other_tests") or []],
        "intakes": list(rec.get("intakes") or []),
        "applicationRoute": rec.get("application_route"),
        "apsRequired": rec.get("aps_required_india"),
        "durationLabel": duration_label,
        "applicationWindow": deadlines or None,
        "nextRecheckDue": rec.get("next_recheck_due"),
        "stale": stale,
        "staleReason": s_reason,
        "staleNote": (("Recheck overdue; confirm on the official page."
                       if s_reason == "overdue" else
                       "Recheck date missing or invalid; confirm on the official page.")
                      if stale else None),
        # Batch 2 additions (backward compatible): course-field
        # match and the budget basis this verdict was computed on.
        "courseMatch": match_kind,
        "courseMatchNote": match_note,
        "programmeField": match_field,
        "budgetBasis": budget_basis,
    }
    return {
        "university": university,
        "fitLabel": fit_label,
        "headline": f"{university['courseName']} at {rec['institution_name']}, "
                    f"{rec['city']} — checked on the official page.",
        "strengths": strengths,
        "reasons": all_conditions or ["Meets the verified gates on the official page checked."],
        "risks": [f"Not published, confirm on course page: {u}" for u in unknowns],
        "eligibilityStatus": eligibility,
        "conditionalNote": " ".join(all_conditions),
        "englishStatus": english_status,
        "englishDetail": english_detail,
        "budgetStatus": budget_status,
        "budgetNote": budget_note,
        "tuitionDisplay": costs["tuitionDisplay"],
        "livingDisplay": costs["livingDisplay"],
        "totalDisplay": costs["totalProgrammeDisplay"],
        "costEstimateNote": RATE_NOTE,
        "courseMatch": match_kind,
        "courseMatchNote": match_note,
        "budgetBasis": budget_basis,
        "verified": verified,
        "_budgetRank": budget_rank,
    }


def verified_results(student: Any,
                     programmes: Optional[List[Dict[str, Any]]] = None,
                     today: Optional[date] = None
                     ) -> List[Dict[str, Any]]:
    """Verified-first, budget-first, course-field-weighted ranking.

    Order: eligible, then conditional, then undetermined; within
    budget before stretch/over (unknown cost last); exact course
    match before adjacent-course programmes; then total programme
    INR ascending. Course weighting is what makes a Data Science
    list differ from a Computer Science / Cybersecurity list
    instead of returning the identical 34 in identical order
    (audit leg 1 B1). Adjacent programmes stay visible, labelled
    via courseMatch="adjacent", because for some corridor courses
    only 1-3 exact verified programmes exist. No chance/fit %.
    """
    results = [evaluate_programme(rec, student, today=today)
               for rec in corridor_programmes(student, programmes)]
    results.sort(key=lambda r: (
        {"eligible": 0, "conditional": 1, "undetermined": 2}[r["eligibilityStatus"]],
        1 if r["verified"].get("stale") else 0,
        r["_budgetRank"],
        0 if r["courseMatch"] == "exact" else 1,
        r["verified"]["totalProgrammeInr"] is None,
        r["verified"]["totalProgrammeInr"] or float("inf"),
        r["verified"]["perYearInr"] or float("inf"),
        r["university"]["name"],
        # Final tiebreak on the stable id: two programmes at one
        # institution with equal costs otherwise order by input
        # position, so permuting the data permuted the ranking.
        r["verified"]["programmeId"],
    ))
    for result in results:
        del result["_budgetRank"]
    return results

# ---------------------------------------------------------------------------
# Ask-a-specific-thing: grounded, deterministic, no free-form facts.
# Answers only from verified record fields, always with source+date.
# Unknown stays unknown; chance/guarantee questions are refused.
# ---------------------------------------------------------------------------
_ASK_REFUSE = ("chance", "probability", "guarantee", "guaranteed", "salary",
               "placement", "will i get", "admission rate", "acceptance")
_ASK_FIELDS = [
    (("tuition", "fee", "cost", "price", "total"), "tuition"),
    (("ielts", "english", "language", "b2", "cefr"), "english"),
    (("deadline", "when", "apply", "application", "intake"), "application"),
    (("living", "visa proof", "rent", "accommodation"), "living"),
    (("backlog",), "backlog"), (("cgpa", "percent", "grade", "eligib"), "grade"),
    (("duration", "long", "years", "months"), "duration"),
    (("deposit",), "deposit"), (("city", "where", "campus"), "place"),
]
def answer_programme_question(records, programme_id, question):
    """Return {answer, citations, known} grounded in one record only."""
    q = str(question or "").lower()[:500]
    rec = next((r for r in records if r.get("programme_id") == programme_id), None)
    if rec is None:
        return {"answer": "Unknown programme. Pick a programme from the verified list first.",
                "citations": [], "known": False}
    cites = [{"url": s["url"], "checked_on": s.get("checked_on"),
              "field_group": s.get("field_group")} for s in rec.get("sources", [])]
    if any(w in q for w in _ASK_REFUSE):
        return {"answer": "UniQ does not publish admission chance, guaranteed outcomes, "
                "salary or placement figures for this programme. Check the official "
                "programme page and judge from the verified entry rules and costs.",
                "citations": cites, "known": False}
    if rec.get("status") != "verified":
        return {"answer": f"This record is {rec.get('status')} and is not ranked as "
                "verified yet, so UniQ will not answer from it. Use the official page.",
                "citations": cites, "known": False}
    topic = next((t for keys, t in _ASK_FIELDS if any(k in q for k in keys)), None)
    costs = programme_costs(rec)
    if topic == "tuition":
        ans = costs["tuitionDisplay"] + ". " + costs["totalProgrammeDisplay"] + "."
        known = rec.get("tuition_amount") is not None
    elif topic == "english":
        if rec.get("ielts_overall") is not None:
            ans = f"IELTS {rec['ielts_overall']} overall" + (f", subscore minimum {rec['ielts_subscore_min']}." if rec.get("ielts_subscore_min") else ".")
            known = True
        elif rec.get("english_cefr"):
            ans = (f"The official page states English {rec['english_cefr']} (CEFR). "
                   "No exact IELTS score is published on the pages checked, so UniQ "
                   "does not convert B2 into an IELTS number.")
            known = True
        else:
            ans = "English requirement unknown on the official pages checked."; known = False
    elif topic == "application":
        w = rec.get("application_window") or {}
        ans = f"Route: {rec.get('application_route')}. {w.get('pattern_note') or ''}".strip()
        known = True
    elif topic == "living":
        ans = costs["livingDisplay"] + ". A visa-proof floor is not actual city living cost."
        known = rec.get("living_basis") is not None
    elif topic == "backlog":
        ans = "Backlog rule unknown: no backlog rule was published on the official pages checked. Do not assume backlogs are accepted."
        known = False
    elif topic == "grade":
        g = rec.get("grade_rule") or {}
        ans = (f"Grade rule: {g.get('system')} {g.get('value') or ''} {g.get('note') or ''}".strip()
               + " India percent/CGPA rule: " + str(rec.get("india_percent_rule")) + ".")
        known = g.get("system") != "none-published"
    elif topic == "duration":
        ans = f"Duration: {rec.get('duration_months')} months ({rec.get('duration_semesters')} semesters)."
        known = rec.get("duration_months") is not None
    elif topic == "deposit":
        ans = (f"Deposit: {rec['deposit_amount']} {rec.get('deposit_currency')} - {rec.get('deposit_rule')}."
               if rec.get("deposit_amount") is not None else "Deposit unknown on the official pages checked.")
        known = rec.get("deposit_amount") is not None
    elif topic == "place":
        ans = f"{rec.get('institution_name')} - {rec.get('city')}, {rec.get('country')}" + (f" ({rec['campus']})." if rec.get("campus") else ".")
        known = True
    else:
        ans = (f"{rec.get('programme_name')} at {rec.get('institution_name')}, {rec.get('city')}, "
               f"{rec.get('country')}. Ask about tuition, English/IELTS, deadline, living/visa proof, "
               "backlogs, grades, duration or deposit and UniQ answers only from verified fields.")
        known = True
    ans += f" Last verified {rec.get('last_verified_on')}; recheck due {rec.get('next_recheck_due')}."
    return {"answer": ans, "citations": cites, "known": known}
