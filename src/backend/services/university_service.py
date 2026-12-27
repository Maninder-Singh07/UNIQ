"""
university_service.py — Application-service layer for the Study Abroad API.

Wraps the domain layer (core.models + core.database) into JSON-serializable
operations for the Next.js frontend. No business logic lives here — only
orchestration + serialization. The core logic (eligibility-first ranking,
grading systems, budget honesty) is reused exactly as-is.
"""

import re
import unicodedata
from typing import Any, Dict, List, Optional

from ..core import models as m
from ..core import verified as v
from ..core.intakes import future_intakes, intake_error
from ..core.database import COUNTRY_CITIES, TOP10_COUNTRIES, DATA_VERSION


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------

def _uni_to_dict(u: "m.UniversityProfile") -> Dict[str, Any]:
    return {
        "key": m.profile_key(u),
        "name": u.name,
        "officialUrl": u.official_url,
        "country": u.country,
        "city": u.city,
        "institutionType": u.institution_type,
        "qsRank": u.qs_rank, "qsRankApprox": True, "dataStatus": "rough-guidance-estimate",
        "theRank": None,
        "nationalRank": None,
        "subjectStrengths": [],
        "courseName": u.course_name,
        "courseCategory": u.course_category,
        "degreeLevel": u.degree_level,
        "durationYears": u.duration_years,
        "tuitionUsdPerYear": u.tuition_usd_per_year,
        "livingCostUsdPerYear": u.living_cost_usd_per_year,
        "totalCostUsdPerYear": u.total_cost_usd_per_year,
        "avgGradSalaryUsd": 0,
        "scholarships": [],
        "ieltsRequired": u.ielts_required,
        "toeflRequired": u.toefl_required,
        "pteRequired": u.pte_required,
        "duolingoRequired": u.duolingo_required,
        "gpaRequiredPercent": u.gpa_required_percent,
        "greGmatNote": u.gre_gmat_note,
        "acceptanceRatePercent": 0,
        "intakes": u.intakes,
        "deadlines": u.deadlines,
        "placementRatePercent": 0,
        "internshipSupport": False,  # synthesized legacy flag, not verified
        "studentPopulation": 0,
        "internationalStudentPercent": 0,
        "campusFacilities": [],
        "eligibilityCriteria": "Not published in UniQ for this programme. Confirm on the official course page.",
        "campusHighlight": "",
        "facultyHighlight": "",
        "curriculumHighlight": "",
        "topRecruiters": [],
        "logoUrl": m.logo_url(u),
        "monogram": m.monogram(u.name),
    }


def _result_to_dict(r: "m.ComparisonResult", home_country: str,
                    budget_basis: str = "yearly") -> Dict[str, Any]:
    return {
        "university": _uni_to_dict(r.profile),
        # Phase 0: no fit/chance percentages leave the server. Internal
        # scores still rank; the user sees the honest label + reasons.
        "fitLabel": r.fit_label,
        "headline": r.headline,
        "strengths": r.strengths,
        "reasons": r.reasons,
        "risks": r.risks,
        "eligibilityStatus": r.eligibility_status,
        "conditionalNote": r.conditional_note,
        "englishStatus": r.english_status,
        "englishDetail": r.english_detail,
        "budgetStatus": r.budget_status,
        "budgetNote": r.budget_note,
        "tuitionDisplay": m.convert_from_usd(r.profile.tuition_usd_per_year, home_country),
        "livingDisplay": m.convert_from_usd(r.profile.living_cost_usd_per_year, home_country),
        "totalDisplay": m.convert_from_usd(r.profile.total_cost_usd_per_year, home_country),
        "costEstimateNote": m.COST_ESTIMATE_NOTE,
        # Legacy rows only ever match the exact catalogue course.
        "courseMatch": "exact",
        "courseMatchNote": "Exact course name match in rough-guidance data.",
        "budgetBasis": budget_basis,
    }


def _num(value: Any) -> float:
    """Tolerant numeric parse — '2 years', '2,5', '' and None all survive.
    ROOT-CAUSE FIX for /api/rerank and /api/search 500s: float('2 years')
    raised ValueError and the whole request failed; the UI then looked
    like the button 'did nothing'."""
    if value is None or isinstance(value, bool) or isinstance(value, (list, dict)):
        # bool/list/dict are wrong types, not numbers: str([7.5]) used to
        # extract 7.5 and True became an IELTS score of 1.0.
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    import re as _re
    m = _re.search(r"-?\d+(?:\.\d+)?", text)
    return float(m.group(0)) if m else 0.0


_COUNTRY_ALIASES = {
    "uk": "United Kingdom", "u.k.": "United Kingdom", "britain": "United Kingdom",
    "great britain": "United Kingdom", "england": "United Kingdom",
    "us": "USA", "u.s.": "USA", "u.s.a.": "USA", "united states": "USA",
    "united states of america": "USA", "america": "USA",
    "holland": "Netherlands", "deutschland": "Germany",
    "nz": "New Zealand", "aotearoa": "New Zealand",
}
_COUNTRY_CANON = {c.lower(): c for c in TOP10_COUNTRIES}


def _normalize_country(name: Any) -> str:
    """'usa' / 'UK' / 'United States' / 'Canada ' -> canonical DB country.
    Unknown names pass through unchanged (search then honestly returns
    no matches, with a note) instead of being silently dropped."""
    if not isinstance(name, str):
        return ""
    key = name.strip().lower()
    return _COUNTRY_CANON.get(key) or _COUNTRY_ALIASES.get(key) or name.strip()


_DEGREE_ALIASES = {
    "bachelor's": "Bachelor's", "bachelors": "Bachelor's", "bachelor": "Bachelor's",
    "bs": "Bachelor's", "bsc": "Bachelor's", "b.sc": "Bachelor's",
    "undergraduate": "Bachelor's", "ug": "Bachelor's",
    "master's": "Master's", "masters": "Master's", "master": "Master's",
    "ms": "Master's", "msc": "Master's", "m.sc": "Master's",
    "graduate": "Master's", "pg": "Master's", "postgraduate": "Master's",
    "phd": "PhD", "ph.d": "PhD", "ph.d.": "PhD", "doctorate": "PhD",
    "doctoral": "PhD",
}


def _normalize_degree(name: Any) -> str:
    """'Masters' / \"master's\" / 'MS' / 'Ph.D' -> canonical degree level.
    Unknown non-empty values pass through (empty result + note)."""
    if not isinstance(name, str):
        return ""
    return _DEGREE_ALIASES.get(name.strip().lower(), name.strip())


def _english_in_range(test: str, score: float) -> bool:
    spec = m.ENGLISH_TEST_RANGES.get(m.canonical_english_test(test))
    return spec is None or (spec[0] <= score <= spec[1])


def _echo_safe(value: Any) -> str:
    """User text echoed into a note, without angle brackets so a
    note can never become markup if a client renders it as HTML."""
    return str(value).replace("<", "").replace(">", "").strip()[:60]


def _strict_number(value: Any, unit_pattern: str = "") -> Optional[float]:
    """Whole-value numeric parse for validation. Unlike _num (which
    tolerantly extracts a number for ranking), "abc" and "7abc"
    return None here so validate/search can name the bad field.
    An optional trailing unit ("2 years") is still accepted."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(",", "")
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)" + unit_pattern, text)
    return float(match.group(1)) if match else None


# Work-experience / backlog bounds match the wizard's own limits.
WORK_EXPERIENCE_MAX_YEARS = 50
BACKLOGS_MAX = 50
DEGREE_LEVELS = ("Bachelor's", "Master's", "PhD")


def _profile_field_errors(p: Dict[str, Any]) -> Dict[str, str]:
    """Shared field validation for /api/validate and /api/search
    (live-test lane B: validate checked none of these, and search
    silently ignored a non-numeric IELTS score and extreme work
    experience). Returns {field: error}; absent/empty fields are
    not errors here (partial profiles validate live in the wizard),
    but a present impossible value always is."""
    errors: Dict[str, str] = {}

    tests = p.get("englishTests")
    if isinstance(tests, dict):
        for name, score in tests.items():
            if score is None or (isinstance(score, str)
                                  and not score.strip()):
                continue  # blank = not taken, not a bad score
            canon = m.canonical_english_test(str(name))
            spec = m.ENGLISH_TEST_RANGES.get(canon)
            if spec is None:
                errors["englishTests"] = (
                    f"Unknown English test “{_echo_safe(name)}”. "
                    "Pick a test from the list.")
                break
            num = _strict_number(score)
            if num is None:
                errors["englishTests"] = (
                    f"{canon} score must be a number "
                    f"(for example {spec[3].split('e.g. ')[-1]}).")
                break
            if num == 0:
                errors["englishTests"] = (
                    f"{canon} score must be more than 0, or leave "
                    "it blank if you have not taken the test.")
                break
            if not spec[0] <= num <= spec[1]:
                errors["englishTests"] = (
                    f"{canon} score must be between "
                    f"{spec[0]:g} and {spec[1]:g}.")
                break

    backlogs = p.get("backlogs")
    if backlogs is not None and not (isinstance(backlogs, str)
                                      and not backlogs.strip()):
        num = _strict_number(backlogs)
        if num is None or num != int(num) \
                or not 0 <= num <= BACKLOGS_MAX:
            errors["backlogs"] = (
                f"Backlogs must be a whole number between 0 and "
                f"{BACKLOGS_MAX}.")

    work = p.get("workExperienceYears")
    if work is not None and not (isinstance(work, str)
                                  and not work.strip()):
        num = _strict_number(work, r"\s*(?:years?|yrs?)?")
        if num is None or not 0 <= num <= WORK_EXPERIENCE_MAX_YEARS:
            errors["workExperienceYears"] = (
                f"Work experience must be between 0 and "
                f"{WORK_EXPERIENCE_MAX_YEARS} years.")

    countries = p.get("preferredCountries")
    if isinstance(countries, list) and countries:
        unknown = [c for c in countries
                   if isinstance(c, str) and c.strip()
                   and _normalize_country(c) not in TOP10_COUNTRIES]
        if unknown:
            errors["preferredCountries"] = (
                "No universities in our database for: "
                + ", ".join(_echo_safe(c) for c in unknown) + ".")

    degree = p.get("degreeLevel")
    if isinstance(degree, str) and degree.strip() \
            and _normalize_degree(degree) not in DEGREE_LEVELS:
        errors["degreeLevel"] = (
            f"Degree level “{_echo_safe(degree)}” is not one we "
            "cover (Bachelor's, Master's, PhD).")
    return errors


def _institution_dedupe_keys(name: str) -> set:
    """Normalised identity keys for verified-vs-legacy de-dup.

    Exact-name matching let one institution appear twice with
    opposite verdicts (lane C H6: verified "FAU Erlangen-Nürnberg
    (Friedrich-Alexander-Universität)" plus legacy
    "Friedrich-Alexander-Universität Erlangen-Nürnberg"). Keys are
    accent/punctuation-insensitive, include the name with and
    without a parenthetical, and one explicit alias for the FAU
    variant. Deliberately no fuzzy/subset matching: "University
    of York" and "York St John University" are different
    institutions and must both survive."""
    def _norm(text: str) -> str:
        folded = unicodedata.normalize("NFKD", text or "")
        folded = folded.encode("ascii", "ignore").decode().lower()
        return " ".join(re.findall(r"[a-z0-9]+", folded))

    keys = {_norm(name)}
    without_paren = re.sub(r"\([^)]*\)", " ", name or "")
    keys.add(_norm(without_paren))
    for paren in re.findall(r"\(([^)]*)\)", name or ""):
        keys.add(_norm(paren))
    aliases = {
        "friedrich alexander universitat erlangen nurnberg":
            "fau erlangen nurnberg",
        "fau erlangen nurnberg friedrich alexander universitat":
            "fau erlangen nurnberg",
    }
    keys |= {aliases[k] for k in list(keys) if k in aliases}
    return {k for k in keys if k}


# Total-budget validation range (rupees, whole programme).
TOTAL_BUDGET_MIN_INR = 50_000
TOTAL_BUDGET_MAX_INR = 200_000_000  # Rs 20 crore


def _budget_basis(p: Dict[str, Any]) -> str:
    raw = p.get("budgetBasis")
    return raw.strip().lower() if isinstance(raw, str) else ""


def _total_budget_inr(p: Dict[str, Any], home: str) -> float:
    """Whole-programme rupee budget from totalBudgetInr, else from
    budgetText read as a total. 0 when absent/unparseable."""
    raw = p.get("totalBudgetInr")
    if raw is not None and raw != "" and not isinstance(raw, bool):
        value = _num(raw)
        if value > 0:
            return value
        return 0.0
    text = p.get("budgetText", "")
    bp = m.parse_budget(text if isinstance(text, str)
                        else (str(text) if isinstance(text, (int, float))
                              and not isinstance(text, bool) else ""), home)
    if not bp.ok:
        return 0.0
    # amount_original is in the parsed currency; convert to rupees
    # at the planning rate (Rs 86/USD) when it was not already INR.
    return bp.amount_original if bp.currency == "INR" else bp.amount_usd * 86.0


def _budget_error(p: Dict[str, Any], home: str) -> Optional[str]:
    """Actionable budget-basis error, or None. Yearly is default."""
    basis = _budget_basis(p)
    if basis in ("", "yearly"):
        return None
    if basis != "total":
        return "Budget basis must be 'yearly' or 'total'."
    total = _total_budget_inr(p, home)
    if total <= 0:
        return ("Enter your total budget for the whole course "
                "(for example 25 lakh) or switch to a yearly budget.")
    if not (TOTAL_BUDGET_MIN_INR <= total <= TOTAL_BUDGET_MAX_INR):
        return ("Total budget must be between Rs 50,000 and "
                "Rs 20 crore for the whole course.")
    return None


def _student_from_payload(p: Dict[str, Any]) -> "m.StudentProfile":
    """Build a StudentProfile from the frontend's JSON payload, running the
    same validation/normalization as the domain layer."""
    def _s(key: str, default: str = "") -> str:
        v = p.get(key)
        return v if isinstance(v, str) else default

    home = _s("homeCountry") or "Other"
    budget_raw = p.get("budgetText", "")
    bp = m.parse_budget(budget_raw if isinstance(budget_raw, str)
                        else (str(budget_raw) if isinstance(budget_raw, (int, float))
                              and not isinstance(budget_raw, bool) else ""), home)
    grading_raw = p.get("gradingValue", "")
    ap = m.normalize_academic(_s("gradingSystem") or "Percentage",
                              grading_raw if isinstance(grading_raw, str)
                              else (str(grading_raw) if isinstance(grading_raw, (int, float))
                                    and not isinstance(grading_raw, bool) else ""))
    city_res = m.resolve_city(_s("preferredCity"))
    # Course: resolve typed/selected course to a DB course when supported;
    # unsupported/free-text queries pass through for word-level matching.
    course_res = m.resolve_course(_s("targetCourse"))
    target_course = course_res.matched if course_res.supported else _s("targetCourse")

    # Defensive shape-coercion. The frontend always sends these as a dict /
    # list, but a stale localStorage entry from an older app version (merged in
    # by useProfile's shallow {...empty, ...parsed} merge) could leave a stray
    # list or scalar here, which would raise AttributeError / iterate a string
    # deep inside the domain layer. Coerce once at the boundary so the pipeline
    # is robust to legacy shapes; valid inputs are passed through unchanged.
    apt_raw = p.get("aptitudeTests")
    apt_in = apt_raw if isinstance(apt_raw, dict) else {}
    eng_raw = p.get("englishTests")
    eng_in = eng_raw if isinstance(eng_raw, dict) else {}
    pcs_raw = p.get("preferredCountries")
    if isinstance(pcs_raw, list):
        pcs = list(dict.fromkeys(
            _normalize_country(c) for c in pcs_raw
            if isinstance(c, str) and c.strip()))
    elif isinstance(pcs_raw, str) and pcs_raw.strip():
        pcs = [_normalize_country(pcs_raw)]
    else:
        pcs = []

    # Aptitude: strongest valid score per engine slot from the multi-test list.
    apt = m.best_aptitude_scores(
        {k: _num(v) for k, v in apt_in.items()})
    # Back-compat: old flat fields still honoured if the new dict is absent.
    # Range-validated like the dict path (lane B: flat greScore=1 or
    # 9999 bypassed best_aptitude_scores and cleared GRE gates).
    if not any(apt.values()):
        apt = m.best_aptitude_scores({
            "GRE": _num(p.get("greScore")), "GMAT": _num(p.get("gmatScore")),
            "SAT": _num(p.get("satScore")), "ACT": _num(p.get("actScore"))})
    basis = _budget_basis(p) or "yearly"
    total_inr = _total_budget_inr(p, home) if basis == "total" else 0.0
    if basis == "total" and total_inr > 0:
        # Legacy rows compare per year: rough 2-year equivalent.
        # Verified programmes convert by their own duration and
        # label any 2-year assumption (core/verified.py).
        budget_per_year_usd = (total_inr / 2.0) / 86.0
    elif basis == "total":
        budget_per_year_usd = 0.0
    else:
        basis = "yearly"
        budget_per_year_usd = bp.amount_usd if bp.ok else 0
    return m.StudentProfile(
        target_course=target_course,
        degree_level=_normalize_degree(p.get("degreeLevel")),
        preferred_countries=pcs,
        preferred_city=city_res.resolved_city,
        budget_per_year_usd=budget_per_year_usd,
        budget_basis=basis,
        total_budget_inr=total_inr if basis == "total" else 0.0,
        home_country=home,
        grading_system=_s("gradingSystem") or "Percentage",
        grading_value=_num(p.get("gradingValue")),
        cgpa_percent=ap.percent if ap.ok else 0,
        intake_session=_s("intakeSession"),
        wants_scholarship=p.get("wantsScholarship") is True,
        work_experience_years=max(_num(p.get("workExperienceYears")), 0.0),
        backlogs=max(int(_num(p.get("backlogs"))), 0),
        priority_focus=_s("priorityFocus") or "No specific priority",
        priority_note=_s("priorityNote"),
        # Drop out-of-official-range English scores (IELTS 99 etc.) so
        # they read as "no valid proof", never as requirement met.
        english_tests={k: _num(v) for k, v in eng_in.items()
                       if _num(v) > 0 and _english_in_range(k, _num(v))},
        # Batch 3/4: only in-range bands in official 0.5 steps
        # (6.53 is not a real IELTS band) and sane credits.
        ielts_band_scores={
            str(k).strip().lower(): _num(v)
            for k, v in (p.get("ieltsBandScores") or {}).items()
            if isinstance(p.get("ieltsBandScores"), dict)
            and str(k).strip().lower() in
            ("listening", "reading", "writing", "speaking")
            and 0 < _num(v) <= 9
            and abs(_num(v) * 2 - round(_num(v) * 2)) < 1e-9},
        subject_credits={
            str(k).strip().lower(): _num(v)
            for k, v in (p.get("subjectCredits") or {}).items()
            if isinstance(p.get("subjectCredits"), dict)
            and str(k).strip().lower() in
            ("computer_science", "mathematics", "programming",
             "thesis_project")
            and 0 < _num(v) <= 400},
        sat_score=apt["sat"],
        act_score=apt["act"],
        gre_score=apt["gre"],
        gmat_score=apt["gmat"],
    )


# ---------------------------------------------------------------------------
# Public service operations (one per API route)
# ---------------------------------------------------------------------------

def get_meta() -> Dict[str, Any]:
    """Static form/config data the frontend needs once at load.

    ``countries`` stays the profile-wizard destination list (modelled
    guidance exists only there). University search gets its own
    wider country list plus separate per-tier counts: identity-
    verified institutions are never merged into the verified-
    programme count, and the legacy seed is not called verified."""
    from ..core.discovery_identity import identity_catalogue
    identity = identity_catalogue()
    search_countries = sorted(set(TOP10_COUNTRIES)
                              | set(identity["countryNames"]))
    return {
        "universitySearchCountries": search_countries,
        "identityVerifiedInstitutions": identity["institutions"],
        "identityVerifiedCountries": identity["countries"],
        "identityTierLabel": identity["label"],
        "dataVersion": DATA_VERSION,
        "dataRefreshed": m.DATA_REFRESHED,
        "courses": m.COURSE_NAMES,
        "degreeLevels": ["Bachelor's", "Master's", "PhD"],
        "countries": TOP10_COUNTRIES,
        "citiesByCountry": COUNTRY_CITIES,
        "homeCountries": m.HOME_COUNTRY_NAMES,
        "gradingSystems": list(m.GRADING_SYSTEMS.keys()),
        "englishTests": list(m.ENGLISH_TEST_OPTIONS),
        "englishTestRanges": {k: {"min": v[0], "max": v[1], "step": v[2], "hint": v[3]}
                              for k, v in m.ENGLISH_TEST_RANGES.items()},
        "aptitudeByDegree": m.APTITUDE_EXAMS_BY_DEGREE,
        "aptitudeTests": {k: {"min": v["min"], "max": v["max"], "step": v["step"],
                              "hint": v["hint"], "aliases": v["aliases"], "for": v["for"]}
                          for k, v in m.APTITUDE_TESTS.items()},
        "courseLibrary": m.course_library(),
        "priorities": m.PRIORITY_OPTIONS,
        "intakes": future_intakes(),
        "pillars": {k: {"label": v[0], "icon": v[1]} for k, v in m.PILLARS.items()},
    }


def validate_profile(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Field-level validation echoes for live hints (budget, academics, city)."""
    def _s(key: str) -> str:
        v = payload.get(key)
        return v if isinstance(v, str) else ""

    home = _s("homeCountry") or "Other"
    # Numeric budgetText/gradingValue validate the same as search
    # (audit leg 2 #19: validate said "enter budget" for 2500000).
    def _scalar_text(key: str) -> str:
        v = payload.get(key)
        if isinstance(v, str):
            return v
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return str(v)
        return ""
    bp = m.parse_budget(_scalar_text("budgetText"), home)
    basis = _budget_basis(payload) or "yearly"
    budget_err = _budget_error(payload, home)
    total_inr = _total_budget_inr(payload, home) if basis == "total" else 0.0
    if basis == "total" and budget_err is None:
        budget = {"ok": True,
                  "note": (f"Rs {total_inr:,.0f} total for the whole "
                           "course; verified programmes are compared "
                           "on their full programme cost."),
                  "error": "", "amountUsd": total_inr / 86.0,
                  "basis": "total", "totalBudgetInr": total_inr}
    elif budget_err is not None:
        budget = {"ok": False, "note": "", "error": budget_err,
                  "amountUsd": 0, "basis": basis,
                  "totalBudgetInr": total_inr or None}
    else:
        budget = {"ok": bp.ok, "note": bp.note, "error": bp.error,
                  "amountUsd": bp.amount_usd, "basis": "yearly",
                  "totalBudgetInr": None}
    ap = m.normalize_academic(_s("gradingSystem") or "Percentage",
                              _scalar_text("gradingValue"))
    city = m.resolve_city(_s("preferredCity"))
    course = m.resolve_course(_s("targetCourse"))
    intake_err = intake_error(_s("intakeSession")) if _s("intakeSession") else None
    # Same field checks search enforces (lane B): a wizard step
    # trusting validate alone must not wave through IELTS 100,
    # backlogs -5, work 999, an unknown country or "Diploma".
    field_errors = _profile_field_errors(payload)

    def _field(key: str) -> Dict[str, Any]:
        return {"ok": key not in field_errors,
                "error": field_errors.get(key, "")}

    return {
        "intake": {"ok": intake_err is None, "error": intake_err, "options": future_intakes()},
        "englishTests": _field("englishTests"),
        "backlogs": _field("backlogs"),
        "workExperienceYears": _field("workExperienceYears"),
        "preferredCountries": _field("preferredCountries"),
        "degreeLevel": _field("degreeLevel"),
        "budget": budget,
        "academic": {"ok": ap.ok, "display": ap.display, "error": ap.error, "percent": ap.percent},
        "city": {"query": city.query, "resolvedCity": city.resolved_city,
                 "method": city.method, "note": city.note,
                 "hasUniversities": m.city_has_universities(city.resolved_city)},
        "course": {"query": course.query, "matched": course.matched,
                   "supported": course.supported, "method": course.method,
                   "note": course.note},
    }


def _budget_basis_note(student: "m.StudentProfile") -> str:
    if student.budget_basis == "total" and student.total_budget_inr > 0:
        return (f"Budget basis: total. Rs {student.total_budget_inr:,.0f} "
                "for the whole course. Verified programmes are compared "
                "on full programme cost using their actual duration; "
                "where duration is not confirmed a 2-year assumption is "
                "labelled on the card. Rough-guidance rows use a "
                "2-year per-year equivalent.")
    return ("Budget basis: yearly. Costs are compared per year; "
            "send budgetBasis=total with totalBudgetInr to compare "
            "whole-programme cost instead.")


# Response-size guard: an unfiltered / allowBroader search matched 824
# institutions (~2.4 MB JSON). Return the top slice plus honest totals;
# normal filtered searches (<100) are unaffected.
MAX_RANKED_RETURNED = 100
MAX_EXCLUDED_RETURNED = 100
MAX_COMPARE_RETURNED = 10


def search(payload: Dict[str, Any]) -> Dict[str, Any]:
    """The eligibility-first pipeline: filter → mandatory gate → rank."""
    student = _student_from_payload(payload)
    allow_broader = payload.get("allowBroader") is True
    target_raw = payload.get("targetCourse")
    course_res = m.resolve_course(target_raw if isinstance(target_raw, str) else "")
    budget_check = m.assess_budget(student)
    home = student.home_country

    def _empty(course_supported: bool, course_note: str, search_note: str = ""):
        return {
            "ranked": [], "excluded": [],
            "nRanked": 0, "nExcluded": 0, "truncated": False,
            "nEligible": 0, "nConditional": 0, "nUndetermined": 0,
            "nWithinBudget": 0, "budgetFloorUsd": 0,
            "budgetFloorDisplay": m.convert_from_usd(0, home),
            "cheapestName": None,
            "budgetCheck": {"level": budget_check.level,
                            "message": budget_check.message},
            "costEstimateNote": m.COST_ESTIMATE_NOTE,
            "fallbackAll": False, "allowBroader": allow_broader,
            "courseSupported": course_supported,
            "courseNote": course_note,
            "searchNote": search_note,
            "verifiedCount": 0,
            "verifiedExactCount": 0,
            "verifiedAdjacentCount": 0,
            "verifiedNote": "",
            "budgetBasis": student.budget_basis,
            "totalBudgetInr": student.total_budget_inr or None,
            "budgetBasisNote": _budget_basis_note(student),
        }

    # Unsupported/empty course: never fall back to the whole DB (that
    # returned ~16k ranked rows / 52 MB). Return empty + honest note.
    intake_err = intake_error(str(payload.get("intakeSession") or ""))
    if payload.get("intakeSession") and intake_err:
        return _empty(True, intake_err, "Pick a future intake to see matches.")
    # Illogical inputs must not silently rank (audit 25 Dec): CGPA 99,
    # IELTS 99, negative backlogs, zero budget all returned matches.
    academic = m.normalize_academic(str(payload.get("gradingSystem") or "Percentage"), str(payload.get("gradingValue") or ""))
    if payload.get("gradingValue") not in (None, "") and not academic.ok:
        return _empty(True, academic.error, "Fix your academic score to see matches.")
    # English / backlogs / work: same checks as validate. A
    # non-numeric IELTS ("abc") or work 999/-10 used to rank
    # silently as if the field were missing (lane B); now they
    # block with the field named, like out-of-range scores did.
    # Unknown country / degree keep the note-and-empty behaviour
    # below, so a mixed country list still returns its valid half.
    field_errors = _profile_field_errors(payload)
    for field, fix_note in (
            ("englishTests", "Fix your English score to see matches."),
            ("backlogs", "Fix backlogs to see matches."),
            ("workExperienceYears",
             "Fix your work experience to see matches.")):
        if field in field_errors:
            return _empty(True, field_errors[field], fix_note)
    budget_err = _budget_error(payload, home)
    if budget_err:
        return _empty(True, budget_err, "Fix your budget to see matches.")
    if payload.get("budgetText") and student.budget_per_year_usd <= 0:
        # Surface the parser's own reason: a huge budget
        # ("999999999 lakh") was reported as "Budget must be more
        # than zero", pointing the user the wrong way (lane B).
        raw_budget = payload.get("budgetText")
        parsed = m.parse_budget(
            raw_budget if isinstance(raw_budget, str) else str(raw_budget),
            home)
        budget_message = parsed.error or "Budget must be more than zero."
        # _empty echoes budget_check; replace the "$0/yr below the
        # minimum" assessment with the real parser reason.
        budget_check = m.BudgetAssessment(level="unrealistic",
                                          message=budget_message)
        return _empty(True, budget_message,
                      "Fix your budget to see matches.")
    if not course_res.supported:
        return _empty(False, (
            course_res.note
            if course_res.note and "free text" not in course_res.note
            else "This course is not in the catalogue yet; "
                 "try a supported course name."))

    notes = []
    city_raw = payload.get("preferredCity")
    city_res = m.resolve_city(city_raw if isinstance(city_raw, str) else "")
    if city_res.note:
        notes.append(city_res.note)
    if isinstance(city_raw, str) and city_raw.strip() \
            and city_res.method == "none":
        # Preferred city is a ranking boost, not a filter, so an
        # unresolvable city ("Atlantis") must not zero out the search:
        # say so plainly and still show the selected-country matches.
        notes.append("Showing matches in your selected countries instead.")
    unknown_countries = [c for c in student.preferred_countries
                         if c not in TOP10_COUNTRIES]
    if unknown_countries and not allow_broader:
        notes.append("No universities in our database for: "
                     + ", ".join(unknown_countries) + ".")
    if student.degree_level and student.degree_level not in (
            "Bachelor's", "Master's", "PhD") and not allow_broader:
        notes.append(f"Degree level “{student.degree_level}” is not one we "
                     "cover (Bachelor's, Master's, PhD).")

    matches = m.strict_filter(student, allow_broader=allow_broader)
    if not matches and not notes:
        notes.append(
            f"No {course_res.matched} programs"
            + (f" at {student.degree_level} level" if student.degree_level else "")
            + " match your country filters yet.")
    report = m.rank_with_eligibility(matches, student)
    # Budget floor from the cheapest ACTUAL ranked result (Phase 0).
    budget_check = m.assess_budget(student, report.budget_floor_usd,
                                   report.cheapest_name)
    # Verified-depth: official-page programmes first (budget-first
    # inside), legacy formula rows below as rough guidance. Fails
    # closed to legacy-only if the verified data does not validate.
    verified_ranked: List[Dict[str, Any]] = []
    if v.is_corridor(student):
        try:
            verified_ranked = v.verified_results(student)
            exact_n = sum(r["courseMatch"] == "exact" for r in verified_ranked)
            verified_note = (
                f"{len(verified_ranked)} verified programmes checked on "
                f"official pages are shown first, budget-first: {exact_n} "
                f"exact {student.target_course} match(es) first in each "
                f"budget group, {len(verified_ranked) - exact_n} adjacent-"
                "course programme(s) labelled adjacent. Results below "
                "them are rough guidance, not yet verified."
                if verified_ranked else
                "No verified programmes for this corridor yet; results "
                "below are rough guidance, not yet verified.")
        except v.VerifiedDataError:
            verified_note = ("Verified programmes are temporarily "
                             "unavailable; results below are rough guidance.")
    else:
        verified_note = ("Verified programmes currently cover Master's "
                         "CS/IT/AI/cybersecurity in Germany, UK, Canada, Australia, Ireland, Netherlands, France and Italy only. "
                         "Results below are rough guidance, not yet verified.")
    # Budget verdict from cheapest verified option when corridor applies
    # (honesty fix: legacy cheapest name contradicted verified cards).
    cheapest_name = report.cheapest_name
    budget_floor_usd = report.budget_floor_usd
    if verified_ranked:
        priced = [r for r in verified_ranked
                  if r["verified"]["perYearInr"] is not None]
        if priced:
            cheapest = min(priced, key=lambda r: r["verified"]["perYearInr"])
            cheapest_name = cheapest["university"]["name"]
            budget_floor_usd = cheapest["verified"]["perYearInr"] / 86.0
            budget_check = m.assess_budget(student, budget_floor_usd,
                                           cheapest_name, cheapest_verified=True)
            if any(r["verified"].get("budgetStatus") == "within" for r in verified_ranked):
                budget_check = m.BudgetAssessment(level="ok", cheapest_usd=budget_floor_usd)
    verified_keys = set()
    for x in verified_ranked:
        verified_keys |= _institution_dedupe_keys(x["university"]["name"])
    legacy_deduped = [
        r for r in report.ranked
        if not (_institution_dedupe_keys(r.profile.name) & verified_keys)]
    legacy_dicts = [_result_to_dict(r, home, student.budget_basis) for r in legacy_deduped]
    all_ranked = verified_ranked + legacy_dicts
    # Every verified programme is returned even when the corridor
    # exceeds the ranked cap (105 verified > 100 cap: five verified
    # rows were silently cut while verifiedCount still claimed
    # 105, lane B). Legacy rows fill the remaining cap.
    returned_ranked = verified_ranked + legacy_dicts[
        :max(0, MAX_RANKED_RETURNED - len(verified_ranked))]
    return {
        "ranked": returned_ranked,
        "excluded": [{"university": _uni_to_dict(e.profile), "failures": e.failures}
                     for e in report.excluded[:MAX_EXCLUDED_RETURNED]],
        "nRanked": len(all_ranked),
        "nExcluded": len(report.excluded),
        "truncated": (len(all_ranked) > len(returned_ranked)
                      or len(report.excluded) > MAX_EXCLUDED_RETURNED),
        "nEligible": sum(r["eligibilityStatus"] == "eligible" for r in all_ranked),
        "nConditional": sum(r["eligibilityStatus"] == "conditional" for r in all_ranked),
        "nUndetermined": sum(r["eligibilityStatus"] == "undetermined" for r in all_ranked),
        "nWithinBudget": sum(r["budgetStatus"] == "within" for r in all_ranked),
        "verifiedCount": len(verified_ranked),
        "verifiedExactCount": sum(r["courseMatch"] == "exact" for r in verified_ranked),
        "verifiedAdjacentCount": sum(r["courseMatch"] == "adjacent" for r in verified_ranked),
        "verifiedNote": verified_note,
        "budgetBasis": student.budget_basis,
        "totalBudgetInr": student.total_budget_inr or None,
        "budgetBasisNote": _budget_basis_note(student),
        "budgetFloorUsd": budget_floor_usd,
        "budgetFloorDisplay": m.convert_from_usd(budget_floor_usd, home),
        "cheapestName": cheapest_name,
        "budgetCheck": {"level": budget_check.level, "message": budget_check.message},
        "costEstimateNote": m.COST_ESTIMATE_NOTE,
        "fallbackAll": False,
        "allowBroader": allow_broader,
        "courseSupported": True,
        "courseNote": course_res.note,
        "searchNote": " ".join(notes),
    }


def _verified_record(key: str) -> Optional[Dict[str, Any]]:
    """Verified-status record by programme_id, or None (fail closed)."""
    try:
        for rec in v.load_verified_programmes():
            if rec["programme_id"] == key and rec["status"] == "verified":
                return rec
    except v.VerifiedDataError:
        return None
    return None


_HOME_CURRENCY = {
    "India": "INR", "Germany": "EUR", "France": "EUR", "Italy": "EUR",
    "Ireland": "EUR", "Netherlands": "EUR", "United Kingdom": "GBP",
    "Canada": "CAD", "Australia": "AUD", "USA": "USD",
}


def university_detail(key: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    student = _student_from_payload(payload)
    rec = _verified_record(key)
    if rec is not None:
        result = v.evaluate_programme(rec, student)
        result.pop("_budgetRank", None)
        conditions = result["verified"]["conditions"]
        # Phase 3: full labelled cost breakup (verified / estimate /
        # unknown per line) on the programme response. Added here, not
        # inside evaluate_programme, so ranking payloads stay lean and
        # the verified dict shape is unchanged.
        from ..core.cost_breakup import cost_breakup
        breakup = cost_breakup(
            rec, _HOME_CURRENCY.get(student.home_country))
        result["costBreakup"] = breakup
        return {
            "result": result,
            "costBreakup": breakup,
            "verdict": {"status": result["eligibilityStatus"], "failures": [],
                        "conditions": conditions, "missing": [],
                        "englishStatus": result["englishStatus"],
                        "englishDetail": result["englishDetail"],
                        "budgetStatus": result["budgetStatus"],
                        "budgetNote": result["budgetNote"]},
            "whyChoose": result["headline"] + " " + result["budgetNote"],
            "pros": result["strengths"],
            "cons": conditions,
            "digest": {"sentimentLabel": "", "summary": "UniQ has no audited student-review data for this university.", "praised": [], "concerns": [], "approxSignals": 0, "refreshed": "", "basisNote": "No review data shown."},
            "siblingCourses": [],
            "ieltsEquivalent": m.ielts_equivalent(student),
            "budgetDisplay": m.convert_from_usd(student.budget_per_year_usd,
                                                student.home_country)
                             if student.budget_per_year_usd else None,
            "budgetBasis": student.budget_basis,
            "totalBudgetInr": student.total_budget_inr or None,
            "budgetBasisNote": _budget_basis_note(student),
        }
    found = m.get_universities_by_keys([key])
    if not found:
        return None
    u = found[0]
    r = m.score_one(u, student)
    verdict = m.check_eligibility(u, student)
    pros, cons = m.generate_pros_cons(u)
    digest = m.generate_review_digest(u)
    siblings = sorted({x.course_name for x in m.UNIVERSITY_DB
                       if x.name == u.name and x.degree_level == u.degree_level
                       and x.course_name != u.course_name})
    equiv = m.ielts_equivalent(student)
    return {
        "result": _result_to_dict(r, student.home_country, student.budget_basis),
        "verdict": {"status": verdict.status, "failures": verdict.failures,
                    "conditions": verdict.conditions, "missing": verdict.missing,
                    "englishStatus": verdict.english.status if verdict.english else "met",
                    "englishDetail": verdict.english.detail if verdict.english else "",
                    "budgetStatus": verdict.budget_status, "budgetNote": verdict.budget_note},
        "whyChoose": "Rough-guidance row, not checked on the official course page. Confirm eligibility, fees and deadlines there before deciding.",
        "pros": [], "cons": r.risks,
        "digest": {"sentimentLabel": "", "summary": "UniQ has no audited student-review data for this university.", "praised": [], "concerns": [], "approxSignals": 0, "refreshed": "", "basisNote": "No review data shown."},
        "siblingCourses": siblings,
        "ieltsEquivalent": equiv,
        "budgetDisplay": m.convert_from_usd(student.budget_per_year_usd, student.home_country)
                         if student.budget_per_year_usd else None,
        "budgetBasis": student.budget_basis,
        "totalBudgetInr": student.total_budget_inr or None,
        "budgetBasisNote": _budget_basis_note(student),
    }


def admission_roadmap(key: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    student = _student_from_payload(payload)
    rec = _verified_record(key)
    if rec is not None:
        result = v.evaluate_programme(rec, student)
        conditions = result["verified"]["conditions"]
        return {
            "summary": "Verified programme checked on the official page; "
                       "work through the named conditions below.",
            "strengths": result["strengths"],
            "gaps": conditions,
            "items": [{"priority": i + 1, "area": "Verified condition",
                       "action": c, "impact": "Required before applying"}
                      for i, c in enumerate(conditions)],
            "disclaimer": "Confirm every condition on the official course "
                          "page before applying. " + v.RATE_NOTE,
        }
    found = m.get_universities_by_keys([key])
    if not found:
        return None
    rm = m.generate_admission_roadmap(found[0], student)
    return {
        "summary": rm.summary,
        "strengths": rm.strengths,
        "gaps": rm.gaps,
        "items": [{"priority": i.priority, "area": i.area,
                   "action": i.action, "impact": i.impact} for i in rm.items],
        "disclaimer": rm.disclaimer,
    }


def rerank(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Counselor-lens re-rank over the current ranked list."""
    student = _student_from_payload(payload)
    raw_keys = payload.get("rankedKeys")
    # De-duplicate preserving order: duplicates previously produced
    # duplicate entries with wrong oldRank values.
    keys = list(dict.fromkeys(
        k for k in raw_keys if isinstance(k, str))) if isinstance(raw_keys, list) else []
    # Verified programmes first-class: deterministic counsellor lens
    # (eligibility, budget, fewer conditions, cheaper total). Legacy
    # rows keep local rerank. Unknown keys reported, never dropped.
    verified = []
    legacy_keys = []
    for k in keys:
        rec = _verified_record(k)
        if rec is not None:
            verified.append((keys.index(k) + 1, v.evaluate_programme(rec, student)))
        else:
            legacy_keys.append(k)
    elig = {"eligible": 0, "conditional": 1, "undetermined": 2, "ineligible": 3}
    bud = {"within": 0, "stretch": 1, "over": 2, "unknown": 3}
    verified.sort(key=lambda x: (elig.get(x[1]["eligibilityStatus"], 9),
        bud.get(x[1]["budgetStatus"], 9),
        len(x[1]["verified"]["conditions"]),
        x[1]["verified"]["totalProgrammeInr"] or float("inf")))
    entries = []
    for new_rank, (old_rank, r) in enumerate(verified, 1):
        move = old_rank - new_rank
        entries.append({"name": r["university"]["name"], "oldRank": old_rank,
            "newRank": new_rank,
            "movement": f"+{move}" if move > 0 else str(move),
            "reason": f"{r['eligibilityStatus']}, {r['budgetStatus']} budget, "
                      f"{len(r['verified']['conditions'])} condition(s), "
                      f"{r['verified']['totalProgrammeDisplay'] or 'total not published'}."})
    ordered = m.get_universities_by_keys(legacy_keys)
    results = [m.score_one(u, student) for u in ordered]
    legacy_entries = m.local_ai_rerank(student, results)
    base = len(entries)
    for e in legacy_entries:
        # e.old_rank is the position among FOUND legacy rows, so
        # map it back through the profile's composite key. Indexing
        # legacy_keys directly misreported ranks whenever an
        # unknown key was interleaved, and u.key (below) does not
        # exist on UniversityProfile — that AttributeError was the
        # live /api/rerank 500 for every legacy search key (lane B).
        legacy_key = m.profile_key(ordered[e.old_rank - 1])
        old_rank = keys.index(legacy_key) + 1
        new_rank = base + e.new_rank
        move = old_rank - new_rank
        movement = (f"▲ {move}" if move > 0
                    else (f"▼ {abs(move)}" if move < 0 else "—"))
        entries.append({"name": e.name, "oldRank": old_rank,
                        "newRank": new_rank, "movement": movement,
                        "reason": e.reason})
    known = ({r["university"]["key"] for _, r in verified}
             | {m.profile_key(u) for u in ordered})
    return {"entries": entries, "unresolvedKeys": [k for k in keys if k not in known]}


def compare(payload: Dict[str, Any]) -> Dict[str, Any]:
    student = _student_from_payload(payload)
    raw_keys = payload.get("keys")
    keys = list(dict.fromkeys(
        k for k in raw_keys if isinstance(k, str)))[:MAX_COMPARE_RETURNED] \
        if isinstance(raw_keys, list) else []
    verified = [v.evaluate_programme(rec, student)
                for k in keys if (rec := _verified_record(k)) is not None]
    for result in verified:
        result.pop("_budgetRank", None)
    unis = m.get_universities_by_keys(keys)
    results = m.rank_all(unis, student)
    return {"results": verified
            + [_result_to_dict(r, student.home_country, student.budget_basis) for r in results]}
