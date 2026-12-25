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
                     "Ireland": "EUR", "Netherlands": "EUR"}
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
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _valid_https_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or "." not in parsed.netloc:
        return False
    host = parsed.netloc.lower()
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


def validate_programme(rec: Any) -> List[str]:
    """Return validation errors for one record ([] means valid)."""
    if not isinstance(rec, dict):
        return ["record is not an object"]
    pid = rec.get("programme_id") or "<missing programme_id>"
    errs: List[str] = []

    def err(msg: str) -> None:
        errs.append(f"{pid}: {msg}")

    for key in rec:
        low = str(key).lower()
        if any(part in low for part in _BANNED_KEY_PARTS):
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
    for amount_field, currency_field in (
            ("tuition_amount", "tuition_currency"),
            ("semester_fee_amount", "semester_fee_currency"),
            ("deposit_amount", "deposit_currency")):
        amount, currency = rec.get(amount_field), rec.get(currency_field)
        if amount is not None:
            if not _is_number(amount) or amount < 0:
                err(f"{amount_field} must be a number >= 0 or null (unknown)")
            if currency != expected_currency:
                err(f"{currency_field} must be {expected_currency} "
                    f"for {rec.get('country')}")
    if rec.get("tuition_amount") is not None \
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
    for field in ("duration_semesters", "duration_months"):
        v = rec.get(field)
        if v is not None and (not _is_number(v) or v <= 0):
            err(f"{field} must be positive or null (unknown)")
    for field in ("intakes", "other_tests", "subject_credit_rules", "unknowns"):
        if not isinstance(rec.get(field), list):
            err(f"{field} must be a list")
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


def is_corridor(student: Any) -> bool:
    """Master's + CS/IT/AI/cyber course + country within the verified corridor."""
    if _student_value(student, "degree_level", "") != "Master's":
        return False
    if _student_value(student, "target_course", "") not in _CORRIDOR_COURSES:
        return False
    countries = _student_value(student, "preferred_countries", []) or []
    return (not countries) or any(c in _CORRIDOR_COUNTRIES for c in countries)


def corridor_programmes(student: Any,
                        programmes: Optional[List[Dict[str, Any]]] = None
                        ) -> List[Dict[str, Any]]:
    """Verified-status programmes in the corridor (suspended excluded)."""
    if not is_corridor(student):
        return []
    records = programmes if programmes is not None else load_verified_programmes()
    countries = _student_value(student, "preferred_countries", []) or []
    return [r for r in records
            if r.get("status") == "verified"
            and (not countries or r.get("country") in countries)]


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------

def _living_amount(amount: Any) -> Optional[Tuple[float, bool]]:
    """(amount, was_range). Range strings use the midpoint, noted in display."""
    if _is_number(amount) and amount > 0:
        return float(amount), False
    if isinstance(amount, str):
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", amount)]
        if len(nums) == 2 and all(n > 0 for n in nums):
            return (nums[0] + nums[1]) / 2.0, True
        if len(nums) == 1 and nums[0] > 0:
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
        # Total would understate without the semester fee: unknown.
        tuition_total = None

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
    pct = _student_value(student, "cgpa_percent", 0) or 0
    if _is_number(pct) and pct > 0:
        return float(pct)
    if _student_value(student, "grading_system", "") == "Percentage":
        v = _student_value(student, "grading_value", 0) or 0
        return float(v) if _is_number(v) else 0.0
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
    text = " ".join(str(x) for x in rec.get("other_tests") or []).lower()
    m = re.search(r"toefl(?: ibt)?\s*(?:>=|\u2265)?\s*(\d{2,3})", text)
    generic = bool(re.search(
        r"toefl[^.]{0,40}accepted|accepted[^.]{0,40}toefl", text))
    return (float(m.group(1)) if m else None), generic


def _pte_acceptance(rec: Dict[str, Any]) -> Tuple[Optional[float], bool]:
    """(explicit PTE threshold on the official page, generic accepted).

    Only what the checked page states: e.g. Bonn/Darmstadt/Freiburg/
    Bremen name PTE 76, RWTH PTE >= 70, Coventry/NTU accept PTE/
    Pearson generally. Silence means acceptance is unconfirmed.
    """
    text = " ".join(str(x) for x in rec.get("other_tests") or [])
    m = re.search(r"pte(?: academic)?\s*(?:>=|\u2265)?\s*(\d{2})", text.lower())
    generic = bool(re.search(
        r"(pte|pearson)[^.]{0,40}accepted|accepted[^.]{0,40}(pte|pearson)",
        text.lower()))
    return (float(m.group(1)) if m else None), generic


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

    if system == "none-published" and not india_rule:
        # Absence of a published floor is not a pass: qualitative
        # floors ("very high standing") still gate in reality.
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
        nums = re.findall(r"\d+(?:\.\d+)?", str(value))
        if nums:
            threshold = float(nums[0])
            approx = german_grade_approx(percent)
            strictly = "strictly better" in str(value).lower()
            failed = approx >= threshold if strictly else approx > threshold
            if failed:
                conditions.append(
                    f"Grade: needs German grade {value}; your {percent:.0f}% is "
                    f"about German {approx:.1f} (approx conversion, university decides)")
            return label
    if system == "india-percent" and value:
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", str(value))]
        if nums and percent < nums[0]:
            conditions.append(
                f"Grade: needs {value}; your score is {percent:.0f}%")
        elif "top" in str(value).lower():
            conditions.append(f"Grade: confirm the class-rank part of the rule ({value})")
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
        text = f"{value or ''} {note or ''}".lower()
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


def _other_tests_gate(rec: Dict[str, Any], student: Any, percent: float,
                      conditions: List[str]) -> None:
    gre_present = (_student_value(student, "gre_score", 0) or 0) > 0
    for raw in rec.get("other_tests") or []:
        text = str(raw)
        low = text.lower()
        # Alternatives, process steps and non-gates are not conditions.
        if any(s in low for s in ("not required", "optional", "reference required",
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
            if gre_present:
                gre = _student_value(student, "gre_score", 0) or 0
                quant = re.search(r"quant(?:itative)?[^0-9]{0,20}(?:≥|>=|at least|minimum)?\s*(1[3-7]\d)", low)
                if quant and gre < int(quant.group(1)) + 130:
                    conditions.append(
                        f"Test condition: {text} (your GRE total {gre:.0f} "
                        "does not by itself prove the quant minimum; "
                        "confirm your quant section score)")
                    continue
                if quant or "top" in low or "percentile" in low:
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
        conditions.append(
            f"English: IELTS {floor:g} required (PTE/TOEFL equivalents "
            f"may be accepted, confirm the exact score); "
            f"no IELTS, PTE or TOEFL score in your profile.{moi}")
        english_detail = (f"Needs IELTS {floor:g} or PTE/TOEFL equivalent; "
                          "no IELTS, PTE or TOEFL score in your profile yet.")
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
    if entry_year.startswith("2026"):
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
                                           "numerate", "any") and not credit_rules:
        conditions.append(f"Background check: {background}")

    # Backlogs (batch 2): a named conditional note, never a hard
    # rejection without a published rule. Every verified record is
    # currently silent/unknown on backlogs, so say exactly that.
    backlogs = _student_value(student, "backlogs", 0) or 0
    if _is_number(backlogs) and backlogs > 0:
        rule = str(rec.get("backlog_rule") or "unknown").strip()
        if rule.lower() in ("unknown", "", "none", "not published"):
            conditions.append(
                f"Backlogs: you reported {int(backlogs)} backlog(s); "
                "this programme does not publish a backlog rule on "
                "the official page checked, so confirm the limit "
                "before applying. This is not a rejection.")
        else:
            conditions.append(
                f"Backlogs: you reported {int(backlogs)} backlog(s); "
                f"published rule: {rule}")

    # Course-field match: exact vs adjacent, labelled in the payload.
    match_kind, match_field, match_note = course_match(
        rec, str(_student_value(student, "target_course", "") or ""))

    intake = str(_student_value(student, "intake_session", "") or "")
    if intake:
        # Season model: Spring Jan-Mar, Summer Apr-Jul, Fall Aug-Nov
        # (German "winter" semester starts Oct, UK September = Fall).
        season_months = {"spring": {1, 2, 3}, "summer": {4, 5, 6, 7},
                         "fall": {8, 9, 10, 11}, "winter": {12, 1}}
        month_names = {"january": 1, "february": 2, "march": 3, "april": 4,
                       "may": 5, "june": 6, "july": 7, "august": 8,
                       "september": 9, "october": 10, "november": 11, "december": 12}
        parts = intake.split()
        season = parts[0].lower() if parts else ""
        year = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        starts = [str(x).strip().lower() for x in (rec.get("intakes") or []) if str(x).strip()]
        if not starts:
            conditions.append(f"Intake: start dates not published in checked data; confirm a {intake} start on the official page")
        elif season in season_months:
            matched = False
            for start in starts:
                if start in ("winter", "fall", "autumn"):
                    matched = matched or season == "fall"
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
    if conditions:
        eligibility = "conditional"
    elif undetermined:
        eligibility = "undetermined"
    else:
        eligibility = "eligible"
    all_conditions = conditions + undetermined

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
    costs = programme_costs(rec)
    per_year_inr = costs["perYearInr"]
    total_inr = costs["totalProgrammeInr"]
    duration_years = costs["durationYears"]
    budget_basis = str(_student_value(student, "budget_basis", "yearly")
                       or "yearly").lower()
    total_budget_inr = _student_value(student, "total_budget_inr", 0) or 0
    if budget_basis == "total" and _is_number(total_budget_inr) \
            and total_budget_inr > 0:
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
        elif cost_inr <= budget_inr:
            budget_status, budget_rank = "within", 0
            budget_note = f"{cost_label}, within {basis_label}." + assumption
        elif cost_inr <= budget_inr * 1.15:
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
        elif per_year_inr <= budget_inr:
            budget_status, budget_rank = "within", 0
            budget_note = f"About {_lakh(per_year_inr)} per year, within your stated yearly budget."
        elif per_year_inr <= budget_inr * 1.15:
            budget_status, budget_rank = "stretch", 1
            budget_note = f"About {_lakh(per_year_inr)} per year, slightly over your stated yearly budget."
        else:
            budget_status, budget_rank = "over", 2
            budget_note = f"About {_lakh(per_year_inr)} per year, over your stated yearly budget."

    if english_status == "missing" and proof is None:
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
    ))
    for result in results:
        del result["_budgetRank"]
    return results
