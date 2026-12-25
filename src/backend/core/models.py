"""
models.py  —  Logic layer for the Study Abroad AI Agent (v3)
------------------------------------------------------------
Data models, database synthesis, budget parsing, exam conversion,
filtering, and the multi-factor recommendation engine.

ARCHITECTURE NOTE:
This module contains pure domain logic and data models. It's framework-agnostic
and can be used by any UI layer (FastAPI, Next.js API routes, CLI tools, etc.).
All business logic for eligibility checking, ranking, and recommendations lives here.

WHAT CHANGED IN v3 — THE RANKING ENGINE WAS REDESIGNED FROM SCRATCH:
The old system produced two loosely-related signals (a 0-100 "profile
match" and a Dream/Target/Safe admission grouping) and sorted by their
average. v3 replaces that with a transparent EIGHT-PILLAR weighted
model producing one "AI Fit Score" (0-100) per university:

    Pillar          What it measures
    --------------  ---------------------------------------------------
    academic        Admission realism: CGPA & English margins vs. the
                    university's cutoffs, aptitude tests, work
                    experience (MBA-aware), backlogs, selectivity tier
    course          Course & curriculum compatibility (incl. category
                    fallback for custom-typed courses)
    reputation      QS/tier standing + research orientation
    career          Placement rate, salary vs. country baseline, co-op
    roi             Affordability & payback: total cost vs. budget AND
                    program cost vs. typical graduate salary
    scholarship     Funding availability (weighted by student's wish)
    location        Country/city preference + intake alignment
    visa            Visa friendliness, post-study work rights, safety
                    and quality of life (COUNTRY_META)

Each pillar returns 0..1 with human-readable reasons/risks; weighted
(weights shift toward the student's stated priority) and blended into
the final score. Dream/Target/Safe grouping labels are REMOVED —
admission likelihood is still computed and shown per-card, but the
single ranked order IS the recommendation.

DATA HONESTY: institution names/cities/URLs/types/QS bands in
university_database.py are real/curated. Tuition, cutoffs, acceptance
rates, populations, salaries etc. are ILLUSTRATIVE figures synthesized
deterministically here — stable across runs, but not scraped from
official sources. The UI must keep saying "verify on the official site".
"""

import re
import difflib
import unicodedata
import zlib
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from .database import (
    UNIVERSITY_SEED, TOP10_COUNTRIES, COUNTRY_PROFILE, COUNTRY_CITIES,
    COUNTRY_META, COURSE_CATALOG, SCOPE_COURSES, HIGH_COST_CITIES,
    ELITE_BUSINESS_SCHOOLS, STRONG_BUSINESS_SCHOOLS,
    FACILITY_POOL, ELIGIBILITY_TEMPLATE,
    CAMPUS_HIGHLIGHTS, FACULTY_HIGHLIGHTS, CURRICULUM_HIGHLIGHTS,
    RECRUITER_POOL, SCHOLARSHIP_POOL_BY_COUNTRY, GENERIC_SCHOLARSHIPS,
    CITY_ALIASES, METRO_FALLBACK, DATA_VERSION,
    RESEARCH_ONLY_CATEGORIES,
)

DATA_REFRESHED = "modelled estimate, not refreshed from official pages"
COST_ESTIMATE_NOTE = (
    "Rough estimate only (" + DATA_REFRESHED + "); "
    "confirm tuition and living costs on the official course page."
)

# =========================================================================
# 1. DATA MODELS
# =========================================================================

class UniversityProfile(BaseModel):
    # Identity & location
    name: str
    official_url: str
    country: str
    city: str
    institution_type: str          # e.g. "Public Research University", "Business School"
    # Rankings (None = not ranked in that table)
    qs_rank: Optional[int] = None
    the_rank: Optional[int] = None
    national_rank: Optional[int] = None
    subject_strengths: List[str] = Field(default_factory=list)
    # Program
    course_name: str
    course_category: str
    degree_level: str              # "Bachelor's" / "Master's" / "PhD"
    duration_years: float
    # Money
    tuition_usd_per_year: float
    living_cost_usd_per_year: float
    avg_grad_salary_usd: float
    scholarships: List[str] = Field(default_factory=list)
    # Admission
    ielts_required: float
    toefl_required: int
    pte_required: int
    duolingo_required: int
    gpa_required_percent: float
    gre_gmat_note: str = "Not required"
    acceptance_rate_percent: float = 50.0
    competitiveness: int = 3       # 1 (open) – 5 (most selective), illustrative
    intakes: List[str] = Field(default_factory=list)
    deadlines: str = ""
    # Outcomes & campus
    placement_rate_percent: float = 75.0
    internship_support: bool = False   # co-op or formal internship program
    student_population: int = 20000
    international_student_percent: float = 20.0
    campus_facilities: List[str] = Field(default_factory=list)
    eligibility_criteria: str = ELIGIBILITY_TEMPLATE
    campus_highlight: str = ""
    faculty_highlight: str = ""
    curriculum_highlight: str = ""
    top_recruiters: List[str] = Field(default_factory=list)

    @property
    def scholarships_available(self) -> bool:
        return bool(self.scholarships)

    @property
    def total_cost_usd_per_year(self) -> float:
        return self.tuition_usd_per_year + self.living_cost_usd_per_year


class StudentProfile(BaseModel):
    target_course: str
    degree_level: str
    preferred_countries: List[str] = Field(default_factory=list)
    preferred_city: str = ""
    budget_per_year_usd: float
    # Budget basis (batch 2): "yearly" default. With "total",
    # total_budget_inr is the whole-programme rupee budget and
    # budget_per_year_usd holds only a rough 2-year-equivalent for
    # legacy rows; verified programmes convert by their own duration.
    budget_basis: str = "yearly"
    total_budget_inr: float = 0.0
    home_country: str
    # Academic score: raw value + grading system, normalized once to percent.
    # NEVER treat grading_value as a percentage directly — an 8.5 CGPA read
    # as 8.5% was exactly the class of bug this design removes.
    grading_system: str = "Percentage"      # "Percentage" | "CGPA (10-point)" | "GPA (4-point)"
    grading_value: float = 0
    cgpa_percent: float = 0                 # normalized % equivalent, set via normalize_academic
    intake_session: str
    wants_scholarship: bool = False
    work_experience_years: float = 0
    backlogs: int = 0
    priority_focus: str = "No specific priority"
    priority_note: str = ""
    # English tests actually taken: {"IELTS": 7.0, "TOEFL iBT": 100, ...}
    english_tests: Dict[str, float] = Field(default_factory=dict)
    # Optional IELTS component bands {listening, reading, writing,
    # speaking}; only used to clear a published subscore minimum.
    # Absent/partial bands never clear it (batch 3).
    ielts_band_scores: Dict[str, float] = Field(default_factory=dict)
    # Optional self-reported transcript credits by broad area
    # {computer_science, mathematics, programming, thesis_project}.
    # Only rules mapping to a reported area can clear; unmapped
    # rules stay a named transcript check (batch 3).
    subject_credits: Dict[str, float] = Field(default_factory=dict)
    # Aptitude exams (0 = not taken)
    sat_score: float = 0
    act_score: float = 0
    gre_score: float = 0
    gmat_score: float = 0
    other_exam_name: str = ""
    other_exam_score: str = ""


# ---- Grading systems: validation + normalization to a percent equivalent ----

GRADING_SYSTEMS = {
    # name -> (min, max, converter to approx. percent)
    "Percentage": (0.0, 100.0, lambda v: v),
    "CGPA (10-point)": (0.0, 10.0, lambda v: v * 9.5),   # common Indian CBSE-style mapping
    "GPA (4-point)": (0.0, 4.0, lambda v: v / 4.0 * 100.0),
}


class AcademicParse(BaseModel):
    ok: bool
    percent: float = 0.0
    display: str = ""      # e.g. "8.5 CGPA (≈ 81%)"
    error: str = ""


def normalize_academic(system: str, raw_text: str) -> AcademicParse:
    """Validate + convert an academic score in its declared grading system
    to an approximate percent equivalent. Conversions are indicative
    (universities publish their own tables) but categorically better than
    misreading an 8.5 CGPA as 8.5%."""
    text = (raw_text or "").strip().replace("%", "")
    if system not in GRADING_SYSTEMS:
        return AcademicParse(ok=False, error="Pick a grading system first.")
    if not text:
        return AcademicParse(ok=False, error="Enter your score.")
    try:
        value = float(text)
    except ValueError:
        return AcademicParse(ok=False, error=f"“{raw_text}” isn't a number.")
    lo, hi, conv = GRADING_SYSTEMS[system]
    # Spec rule: NEVER assume values like 8.5 / 9.2 are percentages. A
    # sub-10 "percentage" is almost certainly a CGPA/GPA typed under the
    # wrong system — reject with guidance instead of silently accepting.
    if system == "Percentage" and 0 < value <= 10:
        return AcademicParse(ok=False, error=(
            f"“{raw_text}” looks like a CGPA/GPA, not a percentage — "
            "switch the grading system to CGPA (10-point) or GPA (4-point)."))
    if not (lo <= value <= hi):
        hint = {"Percentage": "0–100", "CGPA (10-point)": "0–10", "GPA (4-point)": "0–4"}[system]
        # A very common real mistake: percentage typed while CGPA selected etc.
        suggestion = ""
        if system == "CGPA (10-point)" and 10 < value <= 100:
            suggestion = " That looks like a percentage — switch the grading system to Percentage."
        elif system == "GPA (4-point)" and 4 < value <= 10:
            suggestion = " That looks like a 10-point CGPA — switch the grading system."
        elif system == "Percentage" and 0 < value <= 10:
            suggestion = " That looks like a CGPA/GPA — switch the grading system."
        return AcademicParse(ok=False, error=f"A {system} score must be between {hint}.{suggestion}")
    pct = max(min(conv(value), 100.0), 0.0)
    if system == "Percentage":
        display = f"{value:g}%"
    else:
        unit = "CGPA" if "CGPA" in system else "GPA"
        display = f"{value:g} {unit} (≈ {pct:.0f}%)"
    return AcademicParse(ok=True, percent=pct, display=display)


def academic_display(s: "StudentProfile") -> str:
    """Human-readable form of the student's academic score for UI text."""
    if s.grading_system == "Percentage" or s.grading_value == 0:
        return f"{s.cgpa_percent:.0f}%"
    unit = "CGPA" if "CGPA" in s.grading_system else "GPA"
    return f"{s.grading_value:g} {unit} (≈ {s.cgpa_percent:.0f}%)"


class ComparisonResult(BaseModel):
    profile: UniversityProfile
    fit_score: float               # 0-100 AI Fit Score — THE ranking number
    fit_label: str                 # "Exceptional match" ... "Fair match"
    admission_chance_percent: float
    admission_note: str            # "High admit likelihood" / "Competitive" / "Ambitious reach"
    pillar_scores: Dict[str, float] = Field(default_factory=dict)   # pillar -> 0-100
    headline: str = ""             # one-line personalized hook for the card
    strengths: List[str] = Field(default_factory=list)              # top strength chips
    reasons: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    # Eligibility transparency (set by the mandatory gate)
    eligibility_status: str = "eligible"    # "eligible" | "conditional" | "undetermined"
    conditional_note: str = ""              # pathway explanation / missing-info message
    english_status: str = "met"             # "met" | "below" | "missing"
    english_detail: str = ""                # exact requirement vs your score
    budget_status: str = "within"           # "within" | "stretch" | "over"
    budget_note: str = ""                   # honest, human-readable budget label


# =========================================================================
# 2. DETERMINISTIC SYNTHESIS HELPERS
#    (stable pseudo-randomness — same numbers every run, per institution)
# =========================================================================

def _h(seed: str, mod: int, offset: int = 0) -> int:
    """Stable hash in [offset, offset+mod) — Python's built-in hash() is
    salted per process, so it can NOT be used for reproducible data."""
    return offset + (zlib.crc32(seed.encode("utf-8")) % max(mod, 1))


def _round_to(value: float, step: int) -> int:
    return int(round(value / step) * step)


IELTS_TO_TOEFL = {7.5: 110, 7.0: 100, 6.5: 90, 6.0: 79, 5.5: 60}
IELTS_TO_PTE = {7.5: 76, 7.0: 65, 6.5: 58, 6.0: 50, 5.5: 42}
IELTS_TO_DUOLINGO = {7.5: 135, 7.0: 120, 6.5: 105, 6.0: 95, 5.5: 85}


def _tier_for(name: str, inst_type: str, qs_rank: Optional[int]) -> int:
    if name in ELITE_BUSINESS_SCHOOLS:
        return 5
    if name in STRONG_BUSINESS_SCHOOLS:
        return 4
    if qs_rank is not None:
        if qs_rank <= 25:
            return 5
        if qs_rank <= 100:
            return 4
        if qs_rank <= 300:
            return 3
        return 2
    if "College" in inst_type or "Polytechnic" in inst_type or "Applied Sciences" in inst_type:
        return 1 if "Polytechnic" in inst_type or "College" in inst_type else 2
    return 2


def _degree_levels_for(inst_type: str, scope: str) -> List[str]:
    if scope == "BIZ":
        return ["Master's"]
    if "College" in inst_type or "Polytechnic" in inst_type or "Applied Sciences" in inst_type:
        return ["Bachelor's", "Master's"]
    if "Research" in inst_type:
        return ["Bachelor's", "Master's", "PhD"]
    return ["Bachelor's", "Master's"]


_NO_BACHELOR = {"MBA"}
_NO_PHD = {"MBA", "International Business", "Business Analytics", "Journalism & Media",
           "Digital Media & Design"}


def _courses_for(scope: str, degree_level: str) -> List[str]:
    courses = SCOPE_COURSES[scope]
    if degree_level == "Bachelor's":
        return [c for c in courses if c not in _NO_BACHELOR]
    if degree_level == "PhD":
        return [c for c in courses if c not in _NO_PHD]
    return courses


def _offers_course(inst_type: str, course: str) -> bool:
    """Academic disciplines (Psychology, Physics, …) are only offered by
    comprehensive research universities — colleges/polytechnics/UAS/
    business schools keep their applied focus. Honesty over volume."""
    if COURSE_CATALOG[course] in RESEARCH_ONLY_CATEGORIES:
        return "Research" in inst_type
    return True


def _tuition_usd(country: str, inst_type: str, tier: int, course: str,
                 degree_level: str, seed: str) -> int:
    base = COUNTRY_PROFILE[country]["tuition_usd"]
    # German public universities charge near-zero tuition, but private/UAS/
    # business schools there charge real fees — override the country base.
    if country == "Germany" and ("Private" in inst_type or "Business School" in inst_type):
        base = 24000
    elif country == "Germany" and "Applied Sciences" in inst_type:
        base = 9000 if "SRH" in seed or "Private" in inst_type else base
    mult = 1.0
    if "Business School" in inst_type:
        mult *= 1.6
    elif "Private" in inst_type:
        mult *= 1.25
    elif "College" in inst_type or "Polytechnic" in inst_type:
        mult *= 0.75
    elif "Applied Sciences" in inst_type:
        mult *= 0.85
    if tier == 5:
        mult *= 1.30
    elif tier == 4:
        mult *= 1.12
    if course == "MBA":
        mult *= 1.75 if tier == 5 else 1.35
    if degree_level == "Bachelor's":
        mult *= 0.85
    elif degree_level == "PhD":
        mult *= 0.5   # PhDs frequently funded/discounted vs. sticker price
    jitter = 0.9 + _h(seed + "tuition", 21) / 100.0   # 0.90 – 1.10
    return _round_to(base * mult * jitter, 100)


def _build_profile(seed_row: tuple, course: str, degree_level: str,
                   idx: int) -> UniversityProfile:
    (name, country, city, url, inst_type, qs_rank, scope, coop) = seed_row
    cp = COUNTRY_PROFILE[country]
    tier = _tier_for(name, inst_type, qs_rank)
    seed = f"{name}|{course}|{degree_level}"

    # --- English requirement band (institution-level, stable per name) ---
    ielts = cp["ielts_base"]
    if tier == 5:
        ielts = min(ielts + 0.5 + (_h(name, 2)) * 0.5, 7.5)
    elif tier == 4:
        ielts = min(ielts + 0.5, 7.0)
    elif tier <= 2 and _h(name + "easy", 2) == 0:
        ielts = max(ielts - 0.5, 5.5)
    ielts = round(ielts * 2) / 2

    # --- Duration ---
    duration = cp["duration"]
    if degree_level == "Bachelor's":
        duration = 3.0 if country in ("United Kingdom", "Australia", "New Zealand",
                                      "Ireland", "Netherlands", "France", "Germany", "Singapore") else 4.0
    elif degree_level == "PhD":
        duration = 4.0
    elif course == "MBA":
        duration = 1.0 if cp["duration"] <= 1.5 else 2.0

    # --- Money ---
    tuition = _tuition_usd(country, inst_type, tier, course, degree_level, seed)
    living_mult = 1.25 if city in HIGH_COST_CITIES else 1.0
    living = _round_to(cp["living_usd"] * living_mult * (0.95 + _h(seed + "liv", 11) / 100.0), 100)
    category = COURSE_CATALOG[course]
    salary_mult = {"Computing & IT": 1.10, "Engineering": 1.00, "Business & Management": 1.05,
                   "Social Sciences & Education": 0.82, "Natural & Life Sciences": 0.90,
                   "Media & Design": 0.85, "Health Sciences": 0.95}[category]
    if course == "MBA":
        salary_mult = 1.5
    tier_salary = {5: 1.35, 4: 1.18, 3: 1.0, 2: 0.9, 1: 0.85}[tier]
    salary = _round_to(cp["salary_usd"] * salary_mult * tier_salary
                       * (0.95 + _h(seed + "sal", 11) / 100.0), 500)

    # --- Admission stats ---
    acceptance_bands = {5: (8, 18), 4: (20, 38), 3: (40, 62), 2: (58, 78), 1: (72, 92)}
    lo, hi = acceptance_bands[tier]
    acceptance = lo + _h(seed + "acc", hi - lo)
    placement = min(70 + tier * 3 + (5 if coop else 0) + _h(seed + "plc", 8), 97)
    gpa_required = {5: 75.0, 4: 70.0, 3: 65.0, 2: 60.0, 1: 55.0}[tier]

    if degree_level == "Bachelor's":
        gre_gmat = "Not required (SAT/ACT may strengthen your application)"
    elif course == "MBA":
        gre_gmat = "GMAT ~600–700 or GRE equivalent typically expected; waivers possible for strong work experience"
    elif degree_level in ("Master's", "PhD") and tier >= 4 and country == "USA":
        gre_gmat = "GRE recommended (~310+) for competitive applicants"
    else:
        gre_gmat = "GRE/GMAT generally not required — verify on the program page"

    # --- Population & internationals ---
    if "Business School" in inst_type:
        population = 1500 + _h(name + "pop", 4000)
    elif "College" in inst_type or "Polytechnic" in inst_type:
        population = 9000 + _h(name + "pop", 18000)
    else:
        population = 16000 + _h(name + "pop", 30000)
    intl_pct = 12 + _h(name + "intl", 28)

    # --- Scholarships (institution-level, ~85% offer at least one) ---
    scholarships: List[str] = []
    if _h(name + "sch", 7) != 0:
        pool = SCHOLARSHIP_POOL_BY_COUNTRY.get(country, []) + GENERIC_SCHOLARSHIPS
        first = _h(name + "sch1", len(pool))
        scholarships.append(pool[first])
        if tier >= 3:
            second = _h(name + "sch2", len(pool))
            if second != first:
                scholarships.append(pool[second])

    # --- Ranking derivatives ---
    the_rank = None
    if qs_rank is not None:
        the_rank = max(1, qs_rank + (_h(name + "the", 41) - 20))
    strengths = sorted({category, COURSE_CATALOG[SCOPE_COURSES[scope][_h(name + "str", len(SCOPE_COURSES[scope]))]]})

    fac_start = idx % 4
    return UniversityProfile(
        name=name, official_url=url, country=country, city=city,
        institution_type=inst_type, qs_rank=qs_rank, the_rank=the_rank,
        subject_strengths=strengths,
        course_name=course, course_category=category, degree_level=degree_level,
        duration_years=duration,
        tuition_usd_per_year=tuition, living_cost_usd_per_year=living,
        avg_grad_salary_usd=salary, scholarships=scholarships,
        ielts_required=ielts,
        toefl_required=IELTS_TO_TOEFL.get(ielts, 90),
        pte_required=IELTS_TO_PTE.get(ielts, 58),
        duolingo_required=IELTS_TO_DUOLINGO.get(ielts, 105),
        gpa_required_percent=gpa_required, gre_gmat_note=gre_gmat,
        acceptance_rate_percent=acceptance, competitiveness=tier,
        intakes=list(cp["intakes"]), deadlines=cp["deadlines"],
        placement_rate_percent=placement, internship_support=coop,
        student_population=population, international_student_percent=intl_pct,
        campus_facilities=FACILITY_POOL[fac_start:fac_start + 4],
        campus_highlight=CAMPUS_HIGHLIGHTS[idx % len(CAMPUS_HIGHLIGHTS)],
        faculty_highlight=FACULTY_HIGHLIGHTS[idx % len(FACULTY_HIGHLIGHTS)],
        curriculum_highlight=CURRICULUM_HIGHLIGHTS[idx % len(CURRICULUM_HIGHLIGHTS)],
        top_recruiters=RECRUITER_POOL[category][:6],
    )


def build_database() -> List[UniversityProfile]:
    profiles: List[UniversityProfile] = []
    for idx, seed_row in enumerate(UNIVERSITY_SEED):
        inst_type, scope = seed_row[4], seed_row[6]
        for degree_level in _degree_levels_for(inst_type, scope):
            for course in _courses_for(scope, degree_level):
                if not _offers_course(inst_type, course):
                    continue
                profiles.append(_build_profile(seed_row, course, degree_level, idx))
    _assign_national_ranks(profiles)
    return profiles


def _assign_national_ranks(profiles: List[UniversityProfile]) -> None:
    """National rank = order of QS-ranked institutions within each country."""
    by_country: Dict[str, Dict[str, Optional[int]]] = {}
    for p in profiles:
        by_country.setdefault(p.country, {})[p.name] = p.qs_rank
    national: Dict[str, int] = {}
    for country, insts in by_country.items():
        ranked = sorted((n for n, q in insts.items() if q is not None), key=lambda n: insts[n])
        for pos, n in enumerate(ranked, start=1):
            national[n] = pos
    for p in profiles:
        p.national_rank = national.get(p.name)


UNIVERSITY_DB: List[UniversityProfile] = build_database()


def profile_key(u: UniversityProfile) -> str:
    """Composite identity key — multiple rows share a university name
    (different course/degree variants), so name alone is ambiguous."""
    return f"{u.name}|||{u.degree_level}|||{u.course_name}"


_PROFILE_BY_KEY: Dict[str, UniversityProfile] = {
    profile_key(u): u for u in UNIVERSITY_DB}


def get_universities_by_keys(keys: List[str]) -> List[UniversityProfile]:
    """Look up profiles by composite key, de-duplicated, in input order.
    Unknown / non-string keys are ignored (never an error)."""
    out: List[UniversityProfile] = []
    seen = set()
    for k in keys or []:
        if not isinstance(k, str) or k in seen:
            continue
        seen.add(k)
        u = _PROFILE_BY_KEY.get(k)
        if u is not None:
            out.append(u)
    return out


COURSE_NAMES: List[str] = list(COURSE_CATALOG.keys())

# =========================================================================
# 2b. COURSE LIBRARY — a broad catalog of international programs with
#     synonyms/abbreviations, resolved to what our database actually
#     offers. Honesty rule: disciplines we don't cover yet resolve to
#     supported=False and the UI says so — we never fake-match Medicine
#     to an IT program.
# =========================================================================

# canonical DB course -> (display aliases). Everything here IS supported.
_SUPPORTED_COURSE_ALIASES: Dict[str, List[str]] = {
    "Computer Science": ["CS", "CSE", "Computing", "Informatics", "Computer Sci", "BSc Computer Science",
                         "MSc Computer Science", "MS Computer Science", "MSc CS",
                         "Computer Science and Engineering", "Computer Science Engineering",
                         "Theoretical Computer Science"],
    "Data Science": ["DS", "Data Analytics", "Big Data", "Data Engineering", "Applied Statistics",
                     "Statistics", "Business Intelligence", "Data Analysis"],
    "Artificial Intelligence": ["AI", "Machine Learning", "ML", "Deep Learning", "Robotics AI",
                                "Intelligent Systems", "NLP", "Computer Vision", "Generative AI"],
    "Cybersecurity": ["Cyber Security", "Information Security", "InfoSec", "Network Security",
                      "Ethical Hacking", "Digital Forensics", "Security Engineering"],
    "Information Technology": ["IT", "Information Systems", "IS", "ICT", "Information Management",
                               "Health Informatics", "IT Management"],
    "Software Engineering": ["SE", "Software Development", "Software Dev", "Programming",
                             "Web Development", "Mobile Development", "DevOps", "Cloud Computing",
                             "Cloud Engineering", "Game Development"],
    "Computer Engineering": ["CE", "Embedded Systems", "IoT", "Internet of Things",
                             "Hardware Engineering", "VLSI"],
    "Electrical Engineering": ["EE", "Electrical and Electronics", "EEE", "Electronics",
                               "Power Systems", "Telecommunications", "Signal Processing",
                               "Mechatronics", "Control Systems"],
    "Mechanical Engineering": ["ME", "Mech Eng", "Automotive Engineering", "Aerospace Engineering",
                               "Aeronautical Engineering", "Manufacturing Engineering",
                               "Industrial Engineering", "Thermal Engineering"],
    "Civil Engineering": ["Structural Engineering", "Construction Management",
                          "Transportation Engineering", "Geotechnical Engineering",
                          "Environmental Engineering", "Urban Planning"],
    "MBA": ["Master of Business Administration", "Executive MBA", "EMBA", "Global MBA",
            "Business Administration", "Management", "MiM", "Master in Management",
            "Project Management", "Operations Management", "Supply Chain Management",
            "Human Resource Management", "HRM", "Entrepreneurship"],
    "Business Analytics": ["BA", "Business Analysis", "Analytics", "Marketing Analytics",
                           "Digital Marketing", "Marketing", "Market Research"],
    "Finance": ["Financial Engineering", "FinTech", "Financial Technology", "Accounting",
                "Accountancy", "Banking", "Investment", "Quantitative Finance", "Economics",
                "Econometrics", "Actuarial Science", "Risk Management"],
    "International Business": ["IB", "Global Business", "International Trade",
                               "International Management", "International Relations Business"],
    # ---- v21: newly covered academic disciplines (research universities) ----
    "Psychology": ["Psych", "Clinical Psychology", "Counselling", "Counseling",
                   "Behavioural Science", "Behavioral Science", "Cognitive Science",
                   "Organizational Psychology", "Child Psychology", "Neuroscience"],
    "International Relations": ["IR", "Political Science", "Politics", "Public Policy",
                                "Diplomacy", "Global Studies", "Development Studies",
                                "Peace Studies", "Public Administration"],
    "Education": ["Teaching", "M.Ed", "B.Ed", "TESOL", "Early Childhood Education",
                  "Pedagogy", "Educational Leadership", "Curriculum Studies",
                  "Special Education", "Higher Education"],
    "Biotechnology": ["Biotech", "Biomedical Science", "Bioinformatics", "Genetics",
                      "Molecular Biology", "Microbiology", "Biochemistry",
                      "Life Sciences", "Genomics", "Bioengineering"],
    "Environmental Science": ["Sustainability", "Climate Science", "Ecology",
                              "Renewable Energy", "Conservation", "Environmental Studies",
                              "Environmental Management", "Marine Science"],
    "Mathematics": ["Math", "Maths", "Applied Mathematics", "Pure Mathematics",
                    "Operations Research", "Mathematical Sciences", "Actuarial Mathematics"],
    "Physics": ["Astrophysics", "Astronomy", "Applied Physics", "Quantum Computing",
                "Quantum Physics", "Theoretical Physics", "Engineering Physics"],
    "Chemistry": ["Chemical Sciences", "Applied Chemistry", "Medicinal Chemistry",
                  "Materials Chemistry", "Analytical Chemistry"],
    "Biology": ["Biological Sciences", "Zoology", "Botany", "Marine Biology",
                "Cell Biology", "Physiology", "Biosciences"],
    "Journalism & Media": ["Journalism", "Media Studies", "Communications",
                           "Mass Communication", "Broadcasting", "Digital Journalism",
                           "Public Relations", "Film Studies", "Film & Media"],
    "Digital Media & Design": ["Design", "Graphic Design", "UX Design", "UI Design",
                               "Product Design", "Animation", "Game Design",
                               "Interaction Design", "Visual Communication", "Digital Arts"],
    "Public Health": ["MPH", "Epidemiology", "Health Administration", "Global Health",
                      "Health Sciences", "Health Policy", "Community Health",
                      "Sports Science", "Nutrition", "Kinesiology"],
}

# Disciplines students will search for that our database does NOT yet
# cover — resolved honestly with supported=False. (Mostly regulated
# professional programs that need accreditation-specific data.)
_UNSUPPORTED_DISCIPLINES: Dict[str, List[str]] = {
    "Medicine": ["MBBS", "MD", "Medical School", "Surgery", "Clinical Medicine"],
    "Nursing": ["BSN", "RN", "Midwifery"],
    "Pharmacy": ["PharmD", "Pharmaceutical Science", "Pharmacology"],
    "Dentistry": ["DDS", "Dental Surgery", "BDS"],
    "Law": ["LLB", "LLM", "Juris Doctor", "JD", "Legal Studies", "Criminology"],
    "Architecture": ["B.Arch", "M.Arch", "Interior Design", "Landscape Architecture"],
    "Fine Arts": ["BFA", "MFA", "Visual Arts", "Music", "Performing Arts",
                  "Photography", "Creative Writing", "Fashion Design"],
    "Hospitality & Tourism": ["Hotel Management", "Tourism", "Culinary Arts",
                              "Event Management", "Hospitality"],
    "Aviation": ["Pilot Training", "Aeronautics", "Air Traffic Management",
                 "Aviation Management"],
    "Agriculture": ["Agronomy", "Horticulture", "Food Science", "Agribusiness",
                    "Veterinary Science", "Animal Science", "Forestry"],
    "Humanities": ["History", "Philosophy", "Literature", "English Literature",
                   "Linguistics", "Languages", "Classics", "Theology",
                   "Sociology", "Anthropology", "Geography", "Social Work"],
}

# Flattened lookup: lowercase name/alias -> (canonical, supported)
_COURSE_LOOKUP: Dict[str, Tuple[str, bool]] = {}
for _canon, _aliases in _SUPPORTED_COURSE_ALIASES.items():
    _COURSE_LOOKUP[_canon.lower()] = (_canon, True)
    for _a in _aliases:
        _COURSE_LOOKUP.setdefault(_a.lower(), (_canon, True))
for _disc, _aliases in _UNSUPPORTED_DISCIPLINES.items():
    _COURSE_LOOKUP.setdefault(_disc.lower(), (_disc, False))
    for _a in _aliases:
        _COURSE_LOOKUP.setdefault(_a.lower(), (_disc, False))


class CourseResolution(BaseModel):
    query: str
    matched: str = ""          # canonical name (DB course when supported)
    supported: bool = False
    method: str = "none"       # exact | alias | fuzzy | none
    note: str = ""


def course_library() -> List[Dict[str, Any]]:
    """Full searchable library for the frontend autocomplete."""
    lib: List[Dict[str, Any]] = []
    for canon, aliases in _SUPPORTED_COURSE_ALIASES.items():
        lib.append({"name": canon, "aliases": aliases, "supported": True})
    for disc, aliases in _UNSUPPORTED_DISCIPLINES.items():
        lib.append({"name": disc, "aliases": aliases, "supported": False})
    return lib


def resolve_course(query: str) -> CourseResolution:
    """Resolve any typed course via exact → alias → fuzzy matching.
    Never errors; unsupported disciplines come back honestly flagged."""
    q = (query or "").strip()
    if not q:
        return CourseResolution(query=q)
    ql = q.lower()
    hit = _COURSE_LOOKUP.get(ql)
    method = "exact" if hit and ql == hit[0].lower() else ("alias" if hit else "")
    # Generic single words are not a course: fuzzy matching turned
    # "Engineering" into Biotechnology (via "bioengineering") and
    # "Business" into Agriculture (via "agribusiness"). Refuse honestly.
    if not hit and ql in ("engineering", "business", "science", "data",
                          "health", "technology", "studies", "arts"):
        return CourseResolution(
            query=q, method="none",
            note=f"“{q}” is too broad to match to one program — "
                 "try a specific course name.")
    if not hit:
        cand = difflib.get_close_matches(ql, list(_COURSE_LOOKUP.keys()), n=3, cutoff=0.78)
        for c in cand:
            # Reject suffix-only matches ("engineering" inside
            # "bioengineering") and very short candidates for a longer
            # query ("cse" -> "se"): both silently pick a wrong course.
            if c != ql and c.endswith(ql) and " " not in c:
                continue
            if len(c) < len(ql) - 1:
                continue
            hit, method = _COURSE_LOOKUP[c], "fuzzy"
            break
    if not hit:
        return CourseResolution(
            query=q, method="none",
            note=f"“{q}” isn't in our course library yet, so search cannot "
                 "match it. Pick a supported course name to see universities.")
    canon, supported = hit
    note = ""
    if method in ("alias", "fuzzy") and canon.lower() != ql:
        note = f"Recognised “{q}” as {canon}."
    if not supported:
        note = (f"{canon} programs aren't in our database yet — today we cover Computing & IT, "
                "Engineering, Business, Sciences, Psychology, Education, Media and Public "
                "Health. We'd rather tell you that than show wrong matches.")
    return CourseResolution(query=q, matched=canon, supported=supported,
                            method=method or "exact", note=note)

# Cities that actually have at least one institution in the DB (lowercased),
# used for the gentle "no universities here yet" hint under the city field.
_DB_CITIES_LOWER = {u.city.lower() for u in UNIVERSITY_DB}


def city_has_universities(city: str) -> bool:
    return bool(city) and city.lower() in _DB_CITIES_LOWER


class CityResolution(BaseModel):
    """Outcome of intelligent city matching (exact → alias → fuzzy → metro)."""
    query: str
    resolved_city: str = ""       # canonical city used for ranking boost ("" = none)
    method: str = "none"          # exact | alias | fuzzy | metro | none
    note: str = ""                # human-readable explanation for the UI


# Known cities = every selector city PLUS every metro-fallback key (towns like
# Fremont/Oakland that aren't in the dropdown but must still resolve when typed).
_ALL_KNOWN_CITIES: List[str] = sorted(
    {c for cities in COUNTRY_CITIES.values() for c in cities} | set(METRO_FALLBACK.keys()))
_CITY_CANON = {c.lower(): c for c in _ALL_KNOWN_CITIES}


def resolve_city(query: str) -> CityResolution:
    """Resolve free-typed / selected city names intelligently.

    Order: exact match → alias table → fuzzy match (typo-tolerant) →
    metro-region fallback (only if the matched city itself has no
    universities). Never errors — worst case returns method='none'.
    """
    q = (query or "").strip()
    if not q:
        return CityResolution(query=q)
    ql = q.lower()

    # 1) exact
    city = _CITY_CANON.get(ql)
    method = "exact" if city else ""
    # 2) alias
    if not city:
        alias = CITY_ALIASES.get(ql)
        if alias:
            city, method = alias, "alias"
    # 3) fuzzy (typo tolerance: 'Haywrad' -> 'Hayward'). Cutoff 0.82 is
    # deliberately conservative — matching the WRONG city silently would be
    # worse than matching none (e.g. 'Atlantis' must not become 'Atlanta').
    if not city:
        candidates = difflib.get_close_matches(ql, list(_CITY_CANON.keys()), n=1, cutoff=0.82)
        if candidates:
            city, method = _CITY_CANON[candidates[0]], "fuzzy"
    if not city:
        return CityResolution(query=q, method="none",
                              note=f"“{q}” didn't match any city in our coverage.")

    note = ""
    if method == "alias":
        note = f"Recognised “{q}” as {city}."
    elif method == "fuzzy":
        note = f"Interpreted “{q}” as {city}."

    # 4) metro fallback — matched city exists but has no universities in DB
    if not city_has_universities(city):
        hub = METRO_FALLBACK.get(city)
        if hub and city_has_universities(hub):
            return CityResolution(
                query=q, resolved_city=hub, method="metro",
                note=f"No universities listed in {city} itself — showing the nearby "
                     f"{hub} metro area instead.")
        return CityResolution(
            query=q, resolved_city=city, method=method or "exact",
            note=f"No universities currently listed in {city}.")
    return CityResolution(query=q, resolved_city=city, method=method or "exact", note=note)


def logo_url(u: UniversityProfile, size: int = 128) -> str:
    """University logo via Google's public favicon service (no API key).
    The UI must pair this with a monogram fallback for failed loads."""
    domain = urlparse(u.official_url).netloc or u.official_url
    return f"https://www.google.com/s2/favicons?domain={domain}&sz={size}"


def monogram(name: str) -> str:
    """Two-letter monogram used when a logo image fails to load."""
    words = [w for w in re.split(r"[^A-Za-z]", name) if w and w[0].isupper()]
    return ((words[0][0] + (words[1][0] if len(words) > 1 else "")) if words else name[:2]).upper()


# =========================================================================
# 3. CURRENCY & NATURAL-LANGUAGE BUDGET PARSING
# =========================================================================

# Approximate USD exchange rates — update periodically; NOT live rates.
FX_RATES_PER_USD = {
    "India": ("INR", "₹", 86.0),
    "United Kingdom": ("GBP", "£", 0.79),
    "Germany": ("EUR", "€", 0.92),
    "France": ("EUR", "€", 0.92),
    "Canada": ("CAD", "C$", 1.37),
    "Australia": ("AUD", "A$", 1.52),
    "USA": ("USD", "$", 1.0),
    "Singapore": ("SGD", "S$", 1.34),
    "UAE": ("AED", "د.إ", 3.67),
    "Nepal": ("NPR", "Rs.", 137.0),
    "Netherlands": ("EUR", "€", 0.92),
    "Ireland": ("EUR", "€", 0.92),
    "New Zealand": ("NZD", "NZ$", 1.65),
    "Other": ("USD", "$", 1.0),
}
HOME_COUNTRY_NAMES = list(FX_RATES_PER_USD.keys())

CURRENCY_RATES_PER_USD = {
    "USD": 1.0, "INR": 86.0, "GBP": 0.79, "EUR": 0.92, "CAD": 1.37,
    "AUD": 1.52, "SGD": 1.34, "AED": 3.67, "NPR": 137.0, "NZD": 1.65,
}
CURRENCY_SYMBOLS = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€", "CAD": "C$",
                    "AUD": "A$", "SGD": "S$", "AED": "د.إ", "NPR": "Rs.", "NZD": "NZ$"}


def convert_from_usd(amount_usd: float, home_country: str) -> str:
    """Rough-estimate display: INR rounded to lakh, other currencies
    rounded to the nearest 500. Exact-to-the-rupee figures claimed a
    precision the underlying data does not have (Phase 0)."""
    currency, symbol, rate = FX_RATES_PER_USD.get(home_country, FX_RATES_PER_USD["Other"])
    amount = amount_usd * rate
    if currency == "INR":
        if amount >= 100000:
            return f"\u2248 \u20b9{amount / 100000:.1f} lakh"
        return f"\u2248 \u20b9{round(amount / 1000) * 1000:,.0f}"
    if amount <= 0:
        return f"{symbol}0 {currency}"
    return f"\u2248 {symbol}{round(amount / 500) * 500:,.0f} {currency}"


def fx_code(home_country: str) -> str:
    return FX_RATES_PER_USD.get(home_country, FX_RATES_PER_USD["Other"])[0]


class BudgetParse(BaseModel):
    ok: bool
    amount_usd: float = 0.0
    amount_original: float = 0.0
    currency: str = "USD"
    note: str = ""          # human-readable interpretation, shown live in the UI
    error: str = ""


# Order matters: longer/explicit tokens first so "C$"/"CA$" win over "$".
_CURRENCY_TOKENS: List[Tuple[str, str]] = [
    ("canadian dollar", "CAD"), ("australian dollar", "AUD"),
    ("new zealand dollar", "NZD"), ("singapore dollar", "SGD"),
    ("usd", "USD"), ("us$", "USD"),
    ("inr", "INR"), ("rs.", "INR"), ("rs ", "INR"), ("₹", "INR"),
    ("gbp", "GBP"), ("£", "GBP"),
    ("eur", "EUR"), ("euro", "EUR"), ("€", "EUR"),
    ("cad", "CAD"), ("ca$", "CAD"), ("c$", "CAD"),
    ("aud", "AUD"), ("au$", "AUD"), ("a$", "AUD"),
    ("sgd", "SGD"), ("s$", "SGD"),
    ("nzd", "NZD"), ("nz$", "NZD"),
    ("aed", "AED"), ("dirham", "AED"),
    ("npr", "NPR"),
    ("dollar", "USD"), ("$", "USD"),
]

_MULTIPLIERS: List[Tuple[str, float]] = [
    (r"crores?|cr\b", 1e7),
    (r"lakhs?|lacs?|lakh|lac", 1e5),
    (r"million[s]?|mn\b|m\b", 1e6),
    (r"thousand[s]?|k\b", 1e3),
]


def parse_budget(text: str, home_country: str) -> BudgetParse:
    """Parse natural-language budget input into USD.

    Accepts: '10 lakh', '1.5 crore', '₹20 lakh', 'USD 50,000', '$60,000',
    'EUR 30,000', 'CAD 45k', '1.2m', plain numbers, etc.
    Rules:
      * Explicit currency (symbol or code) always wins.
      * lakh/crore with no explicit currency → INR (NPR if home is Nepal).
      * Otherwise no currency stated → the student's home-country currency.
    """
    raw = (text or "").strip()
    if not raw:
        return BudgetParse(ok=False, error="Please enter your yearly budget.")
    if raw.lstrip().startswith("-"):
        return BudgetParse(ok=False, error="Budget must be more than zero.")
    low_raw = raw.lower()
    if re.search(r"\d\s*[-–]\s*\d", low_raw) or "between" in low_raw:
        return BudgetParse(ok=False, error="Please enter one budget figure, not a range — use the lower end if unsure.")
    if re.search(r"\d,\d\s*(lakh|lac|crore)", low_raw):
        return BudgetParse(ok=False, error="Please write decimals with a dot, e.g. 20.5 lakh.")
    s = low_raw.replace(",", "").replace("per year", "").replace("/year", "").replace("/yr", "").strip()

    # 1) currency detection (before stripping anything)
    currency: Optional[str] = None
    for token, code in _CURRENCY_TOKENS:
        if token[0].isalpha():
            m = re.search(r"(?<![a-z])" + re.escape(token) + r"s?(?![a-z])", s)
            if m:
                currency = code
                s = s[:m.start()] + " " + s[m.end():]
                break
        elif token in s:
            currency = code
            s = s.replace(token, " ", 1)
            break

    # 2) multiplier detection (lakh / crore / k / m ...)
    multiplier = 1.0
    indian_unit = False
    for pattern, mult in _MULTIPLIERS:
        if re.search(pattern, s):
            multiplier = mult
            indian_unit = mult in (1e5, 1e7)
            s = re.sub(pattern, " ", s)
            break

    # 3) the number itself
    num_match = re.search(r"(\d+(?:\.\d+)?)", s)
    if not num_match:
        return BudgetParse(ok=False, error=f"Couldn't find a number in “{raw}”. Try e.g. “20 lakh” or “USD 50,000”.")
    value = float(num_match.group(1)) * multiplier

    # 4) resolve currency if none was written
    if currency is None:
        if indian_unit:
            currency = "NPR" if home_country == "Nepal" else "INR"
        else:
            currency = fx_code(home_country)

    rate = CURRENCY_RATES_PER_USD.get(currency, 1.0)
    usd = value / rate if rate else value
    if usd < 500:
        return BudgetParse(ok=False, error=f"“{raw}” works out to under $500/year — that looks too low. "
                                           "Please check the amount or currency.")
    if usd > 2_000_000:
        return BudgetParse(ok=False, error=f"“{raw}” works out to over $2M/year — that looks like a typo.")
    symbol = CURRENCY_SYMBOLS.get(currency, "")
    note = f"{symbol}{value:,.0f} {currency} ≈ ${usd:,.0f} USD per year"
    return BudgetParse(ok=True, amount_usd=usd, amount_original=value, currency=currency, note=note)


# =========================================================================
# 4. EXAMS — English-test config + IELTS-equivalence conversion
# =========================================================================

ENGLISH_TEST_OPTIONS = [
    "IELTS Academic", "IELTS UKVI", "TOEFL iBT", "TOEFL Essentials", "PTE Academic",
    "Duolingo English Test", "Cambridge English (C1/C2)", "Trinity ISE",
    "LanguageCert Academic", "Oxford ELLT",
]

# name -> (min, max, step, placeholder/help). Official score ranges.
ENGLISH_TEST_RANGES = {
    "IELTS Academic": (0.0, 9.0, 0.5, "Overall band, e.g. 7.0"),
    "IELTS UKVI": (0.0, 9.0, 0.5, "Overall band, e.g. 7.0"),
    "TOEFL iBT": (0.0, 120.0, 1.0, "Total score, e.g. 100"),
    "TOEFL Essentials": (1.0, 12.0, 0.5, "Band score, e.g. 9.5"),
    "PTE Academic": (10.0, 90.0, 1.0, "Overall score, e.g. 65"),
    "Duolingo English Test": (10.0, 160.0, 5.0, "Total score, e.g. 120"),
    "Cambridge English (C1/C2)": (80.0, 230.0, 1.0, "Cambridge scale, e.g. 185"),
    "Trinity ISE": (1.0, 4.0, 1.0, "ISE level: 1 (B1) to 4 (C2)"),
    "LanguageCert Academic": (0.0, 100.0, 1.0, "Overall score, e.g. 75"),
    "Oxford ELLT": (1.0, 12.0, 1.0, "ELLT level, e.g. 9"),
}

# APTITUDE TEST REGISTRY — searchable, validated, degree-hinted.
# name -> {min, max, step, hint, aliases, degree hint (informational)}
APTITUDE_TESTS: Dict[str, Dict[str, Any]] = {
    "GRE": {"min": 260, "max": 340, "step": 1, "hint": "Total, e.g. 320",
            "aliases": ["Graduate Record Examination"], "for": "Master's / PhD"},
    "GMAT Focus": {"min": 205, "max": 805, "step": 10, "hint": "Total, e.g. 645",
                   "aliases": ["GMAT"], "for": "MBA / Business Master's"},
    "SAT": {"min": 400, "max": 1600, "step": 10, "hint": "Total, e.g. 1400",
            "aliases": ["Scholastic Assessment Test"], "for": "Bachelor's"},
    "ACT": {"min": 1, "max": 36, "step": 1, "hint": "Composite, e.g. 32",
            "aliases": ["American College Testing"], "for": "Bachelor's"},
    "LSAT": {"min": 120, "max": 180, "step": 1, "hint": "Score, e.g. 165",
             "aliases": ["Law School Admission Test"], "for": "Law"},
    "MCAT": {"min": 472, "max": 528, "step": 1, "hint": "Total, e.g. 510",
             "aliases": ["Medical College Admission Test"], "for": "Medicine"},
    "UCAT": {"min": 1200, "max": 3600, "step": 10, "hint": "Total, e.g. 2800",
             "aliases": ["University Clinical Aptitude Test"], "for": "Medicine (UK/AU)"},
    "GAMSAT": {"min": 0, "max": 100, "step": 1, "hint": "Overall, e.g. 65",
               "aliases": ["Graduate Medical School Admissions Test"], "for": "Graduate Medicine"},
    "DAT": {"min": 1, "max": 30, "step": 1, "hint": "Academic Average, e.g. 21",
            "aliases": ["Dental Admission Test"], "for": "Dentistry"},
    "MAT": {"min": 200, "max": 800, "step": 1, "hint": "Scaled, e.g. 410",
            "aliases": ["Miller Analogies Test"], "for": "Graduate programs"},
    "TMUA": {"min": 1.0, "max": 9.0, "step": 0.1, "hint": "Score, e.g. 6.5",
             "aliases": ["Test of Mathematics for University Admission"], "for": "Math-heavy UK degrees"},
    "STEP": {"min": 1, "max": 3, "step": 1, "hint": "Grade: 1 (S) to 3", "aliases":
             ["Sixth Term Examination Paper"], "for": "Cambridge Mathematics"},
    "TOLC": {"min": 0, "max": 50, "step": 1, "hint": "Score, e.g. 35",
             "aliases": ["Test OnLine CISIA"], "for": "Italian universities"},
    "HPAT": {"min": 0, "max": 300, "step": 1, "hint": "Total, e.g. 170",
             "aliases": ["Health Professions Admission Test"], "for": "Irish health programs"},
    "GATE": {"min": 0, "max": 1000, "step": 1, "hint": "Score, e.g. 650",
             "aliases": ["Graduate Aptitude Test in Engineering"], "for": "Engineering Master's (India)"},
}

# Which aptitude tests strengthen an application in OUR covered disciplines
# (the engine's admission-chance bonuses). Others are stored, shown, and
# honestly ignored in scoring.
_APTITUDE_RELEVANT = {"GRE", "GMAT Focus", "SAT", "ACT", "GATE"}

# Suggested (not restrictive) tests per degree level for the UI.
APTITUDE_EXAMS_BY_DEGREE = {
    "Bachelor's": ["SAT", "ACT"],
    "Master's": ["GRE", "GMAT Focus", "GATE"],
    "PhD": ["GRE"],
}

_CONVERSION_BANDS = {
    "TOEFL iBT": [(110, 7.5), (100, 7.0), (90, 6.5), (79, 6.0), (60, 5.5)],
    "TOEFL Essentials": [(11, 7.5), (10, 7.0), (9, 6.5), (8, 6.0), (7, 5.5)],
    "PTE Academic": [(76, 7.5), (65, 7.0), (58, 6.5), (50, 6.0), (42, 5.5)],
    "Duolingo English Test": [(135, 7.5), (120, 7.0), (105, 6.5), (95, 6.0), (85, 5.5)],
    "Cambridge English (C1/C2)": [(191, 7.5), (185, 7.0), (176, 6.5), (169, 6.0), (162, 5.5)],
    "Trinity ISE": [(4, 7.5), (3, 6.5), (2, 5.5)],
    "LanguageCert Academic": [(85, 7.5), (75, 7.0), (65, 6.5), (55, 6.0), (45, 5.5)],
    "Oxford ELLT": [(11, 7.5), (10, 7.0), (9, 6.5), (8, 6.0), (7, 5.5)],
}


# Test-name aliases clients actually send. PTE in particular arrives
# as "PTE" / "Pearson PTE" as often as "PTE Academic" (batch 2: PTE
# is accepted alongside IELTS, range 10-90).
ENGLISH_TEST_ALIASES = {
    "ielts": "IELTS Academic",
    "ielts academic": "IELTS Academic",
    "ielts ukvi": "IELTS UKVI",
    "pte": "PTE Academic",
    "pte academic": "PTE Academic",
    "pearson pte": "PTE Academic",
    "pearson test of english": "PTE Academic",
    "pearson": "PTE Academic",
    "toefl": "TOEFL iBT",
    "toefl ibt": "TOEFL iBT",
    "duolingo": "Duolingo English Test",
    "duolingo english test": "Duolingo English Test",
}


def canonical_english_test(test: str) -> str:
    """'PTE' / 'Pearson PTE' -> 'PTE Academic'; unknown passes through."""
    return ENGLISH_TEST_ALIASES.get(str(test).strip().lower(), test)


def _single_test_ielts_equiv(test: str, score: float) -> Optional[float]:
    """IELTS-equivalent of ONE test score (approximate published bands)."""
    if not score:
        return None
    test = canonical_english_test(test)
    # Out-of-range scores are not proof of anything: IELTS 99 / TOEFL 999
    # previously counted as "requirement met" everywhere.
    spec = ENGLISH_TEST_RANGES.get(test)
    if spec is not None and not (spec[0] <= score <= spec[1]):
        return None
    if test in ("IELTS Academic", "IELTS UKVI"):
        return float(score)
    bands = _CONVERSION_BANDS.get(test)
    if not bands:
        return None
    equiv = 5.0
    for threshold, band in bands:
        if score >= threshold:
            equiv = band
            break
    return equiv


def ielts_equivalent(student: StudentProfile) -> Optional[float]:
    """Best IELTS-equivalent across every English test provided — the
    engine automatically uses the STRONGEST valid score and never ignores
    additional tests. Approximate, commonly-published bands."""
    best: Optional[float] = None
    for test, score in (student.english_tests or {}).items():
        equiv = _single_test_ielts_equiv(test, score)
        if equiv is None:
            continue
        best = equiv if best is None else max(best, equiv)
    return best


class EnglishCheck(BaseModel):
    """Per-university English requirement verdict with exact numbers."""
    status: str                     # "met" | "below" | "missing"
    required_ielts: float = 0.0
    best_equiv: Optional[float] = None
    best_test: str = ""             # which of the student's tests was strongest
    detail: str = ""                # e.g. "IELTS required: 6.5 · Your PTE 58 ≈ IELTS 6.0 · Short by 0.5"


def check_english(u: UniversityProfile, s: StudentProfile) -> EnglishCheck:
    """Validate the student's English proof against THIS university's
    requirement. Every program in our database requires English proof;
    a missing test is NEVER treated as eligible — it's 'missing'."""
    req = u.ielts_required
    provided = {t: sc for t, sc in (s.english_tests or {}).items() if sc}
    if not provided:
        return EnglishCheck(
            status="missing", required_ielts=req,
            detail=(f"This university requires proof of English proficiency "
                    f"(IELTS {req:g} / TOEFL {u.toefl_required} / PTE {u.pte_required} / "
                    f"Duolingo {u.duolingo_required} or equivalent). Add your score to "
                    "determine eligibility."))
    best_equiv, best_test = None, ""
    for t, sc in provided.items():
        eq = _single_test_ielts_equiv(t, sc)
        if eq is not None and (best_equiv is None or eq > best_equiv):
            best_equiv, best_test = eq, t
    if best_equiv is None:      # provided tests we can't convert — treat as missing
        return EnglishCheck(status="missing", required_ielts=req,
                            detail=f"We couldn't evaluate your English tests against the "
                                   f"IELTS {req:g} requirement — add IELTS/TOEFL/PTE/Duolingo.")
    your = (f"Your {best_test} {provided[best_test]:g}"
            + ("" if best_test.startswith("IELTS") else f" ≈ IELTS {best_equiv:g}"))
    if best_equiv >= req:
        return EnglishCheck(status="met", required_ielts=req, best_equiv=best_equiv,
                            best_test=best_test,
                            detail=f"IELTS required: {req:g} · {your} · Requirement met")
    short = round(req - best_equiv, 1)
    return EnglishCheck(status="below", required_ielts=req, best_equiv=best_equiv,
                        best_test=best_test,
                        detail=f"IELTS required: {req:g} · {your} · Short by {short:g} band(s)")


def best_aptitude_scores(tests: Dict[str, float]) -> Dict[str, float]:
    """From {test_name: score}, keep the strongest score per engine slot
    (gre/gmat/sat/act) and validate against official ranges. Tests outside
    our covered disciplines are ignored by scoring — honestly, not silently:
    the UI states which tests each recommendation actually used."""
    out = {"gre": 0.0, "gmat": 0.0, "sat": 0.0, "act": 0.0}
    slot_map = {"GRE": "gre", "GMAT Focus": "gmat", "GMAT": "gmat",
                "SAT": "sat", "ACT": "act"}
    for name, score in (tests or {}).items():
        slot = slot_map.get(name)
        if not slot or not score:
            continue
        spec = APTITUDE_TESTS.get("GMAT Focus" if name == "GMAT" else name)
        if spec and not (spec["min"] <= score <= spec["max"]):
            continue
        out[slot] = max(out[slot], float(score))
    return out


# =========================================================================
# 5. STRICT FILTERING — country/degree are hard filters BEFORE ranking.
#    Preferred city is NOT a filter: it is a ranking preference (see
#    _score_location), so picking Toronto boosts Toronto institutions
#    without hiding matches elsewhere in the selected countries.
# =========================================================================

def _course_words(course: str) -> set:
    return set(course.lower().split())


def _normalized_text(text: str) -> str:
    """Accent/case/punctuation-insensitive form for identity matching:
    'Université Laval' -> 'universite laval', "Queen's" -> 'queen s'."""
    folded = unicodedata.normalize("NFKD", text or "")
    folded = folded.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", folded).strip()


def _normalized_institution_name(name: str) -> str:
    """Canonical institution name for de-duplication. Trailing
    parenthetical qualifiers/acronyms are dropped, so
    'Toronto Metropolitan University (TMU)' and
    'Toronto Metropolitan University' are the same institution."""
    cleaned = (name or "").strip()
    while True:
        stripped = re.sub(r"\s*\([^)]*\)\s*$", "", cleaned).strip()
        if stripped == cleaned:
            break
        cleaned = stripped
    normalized = _normalized_text(cleaned)
    return normalized[4:] if normalized.startswith("the ") else normalized


def institution_dedupe_key(u: UniversityProfile) -> Tuple[str, str, str, str]:
    """Identity of one result row: normalized name + city + country
    (+ degree level, so Bachelor's/Master's variants stay distinct).
    City/country stay in the key so genuinely distinct campuses that
    share a name are never collapsed into one another."""
    return (_normalized_institution_name(u.name),
            _normalized_text(u.city),
            _normalized_text(u.country),
            _normalized_text(u.degree_level))


def _profile_quality(u: UniversityProfile, course_overlap: int = 0) -> tuple:
    """'Best' ordering when duplicate rows describe one institution:
    closest course match, then strongest QS standing, then the clean
    canonical name (no '(TMU)'-style suffix), then richer/cheaper data.
    Compared with max(), so larger is better in every position."""
    return (
        course_overlap,
        -u.qs_rank if u.qs_rank is not None else -10 ** 9,
        0 if re.search(r"\([^)]*\)\s*$", u.name or "") else 1,
        1 if u.official_url else 0,
        len(u.scholarships),
        u.placement_rate_percent,
        -u.total_cost_usd_per_year,
    )


def strict_filter(student: StudentProfile, allow_broader: bool) -> List[UniversityProfile]:
    target_words = _course_words(student.target_course)
    target_category = COURSE_CATALOG.get(student.target_course)

    def course_overlap(u: UniversityProfile) -> int:
        return len(target_words & _course_words(u.course_name))

    def course_ok(u: UniversityProfile) -> bool:
        # A canonical catalogue course must match EXACTLY. Word-overlap /
        # same-category substitution silently returned wrong programs:
        # MBA (Bachelor's) -> Business Analytics, MBA (PhD) -> Finance,
        # Environmental Science -> Computer Science (shared word
        # "science"), International Business -> International Relations.
        # If no institution offers that course at the chosen degree, the
        # honest answer is an empty result, not a different course.
        if target_category is not None:
            return u.course_name == student.target_course
        # Free-text (non-canonical) target: require every target word to
        # appear in the program name.
        return bool(target_words) and target_words <= _course_words(u.course_name)

    def hard_filters_ok(u: UniversityProfile) -> bool:
        # Country and degree are hard filters. Preferred city is
        # deliberately absent: it only boosts ranking (_score_location),
        # so USA+Canada with preferredCity=Toronto still returns USA and
        # non-Toronto Canada matches instead of Toronto-only results.
        if student.preferred_countries and u.country not in student.preferred_countries:
            return False
        if student.degree_level and u.degree_level != student.degree_level:
            return False
        return True

    if not allow_broader:
        candidates = [u for u in UNIVERSITY_DB if hard_filters_ok(u) and course_ok(u)]
    else:
        candidates = [u for u in UNIVERSITY_DB if course_ok(u)]

    # De-duplicate: one row per institution+degree, keyed on the
    # NORMALIZED name+city+country (exact-name keys let
    # 'Toronto Metropolitan University' and '... (TMU)' both through),
    # keeping the best variant per _profile_quality.
    best_by_institution: Dict[Tuple[str, str, str, str], UniversityProfile] = {}
    for u in candidates:
        dedup_key = institution_dedupe_key(u)
        existing = best_by_institution.get(dedup_key)
        if existing is None or _profile_quality(u, course_overlap(u)) > \
                _profile_quality(existing, course_overlap(existing)):
            best_by_institution[dedup_key] = u
    return list(best_by_institution.values())


# =========================================================================
# 5b. MANDATORY ELIGIBILITY GATE — eligibility FIRST, AI ranking SECOND.
#     A university that clearly fails hard requirements never receives an
#     AI match score; it is reported separately with the reasons why.
# =========================================================================

# English gap (IELTS bands) within which pathway/conditional admission is
# realistically available at less-selective institutions.
PATHWAY_ENGLISH_GAP = 0.5
PATHWAY_FRIENDLY_TYPES = ("College", "Polytechnic", "Applied Sciences", "Private University College")
# Academic shortfall (percent points) below the cutoff that is still within
# holistic-review reach; beyond it the profile is clearly ineligible.
ACADEMIC_GRACE_PP = 5.0


class EligibilityVerdict(BaseModel):
    status: str                    # "eligible" | "conditional" | "undetermined" | "ineligible"
    failures: List[str] = Field(default_factory=list)   # hard failures (ineligible)
    conditions: List[str] = Field(default_factory=list) # notes for conditional
    missing: List[str] = Field(default_factory=list)    # info required to determine eligibility
    english: Optional["EnglishCheck"] = None
    budget_status: str = "within"  # "within" | "stretch" | "over"
    budget_note: str = ""


def check_eligibility(u: UniversityProfile, s: StudentProfile) -> EligibilityVerdict:
    """Mandatory-requirements check, run BEFORE any AI scoring.

    Hard gates (→ ineligible):
      * English clearly below minimum (beyond pathway range, or pathway
        not offered at this institution type)
      * Academic score clearly below the cutoff (beyond holistic grace)
    Undetermined (→ never silently eligible):
      * NO English proof provided — every program in our database requires
        it, so eligibility cannot be determined until a score is added.
    Soft gates (→ conditional, never a hard exclusion):
      * English within pathway range at pathway-friendly institutions
      * MBA with no work experience
    Budget is assessed honestly but is NOT a hard gate.
    """
    failures: List[str] = []
    conditions: List[str] = []
    missing: List[str] = []

    # --- English (mandatory — missing proof is NEVER treated as met) ---
    eng = check_english(u, s)
    if eng.status == "missing":
        missing.append(eng.detail)
    elif eng.status == "below":
        gap = eng.required_ielts - (eng.best_equiv or 0)
        pathway_ok = any(t in u.institution_type for t in PATHWAY_FRIENDLY_TYPES) \
                     or u.competitiveness <= 2
        if gap <= PATHWAY_ENGLISH_GAP and pathway_ok:
            conditions.append(
                f"{eng.detail} — conditional/pathway admission with an English "
                "program is typically possible here")
        else:
            failures.append(f"English requirement not met — {eng.detail}")

    # --- Academics (mandatory) ---
    if s.cgpa_percent <= 0:
        # Missing/invalid academic score: eligibility cannot be
        # determined — never silently "eligible" (same rule as English).
        missing.append(
            "No valid academic score provided — add your percentage/CGPA "
            "to determine eligibility.")
    if s.cgpa_percent > 0:
        shortfall = u.gpa_required_percent - s.cgpa_percent
        if shortfall > ACADEMIC_GRACE_PP:
            failures.append(
                f"Academic cutoff not met: typically ~{u.gpa_required_percent:.0f}%, "
                f"you have {academic_display(s)}")
        elif shortfall > 0:
            conditions.append(
                f"Academics ({academic_display(s)}) sit just below the typical "
                f"~{u.gpa_required_percent:.0f}% cutoff — possible via holistic review, "
                "strong tests, or work experience")

    # --- MBA experience expectation (soft) ---
    if u.course_name == "MBA" and s.work_experience_years < 1:
        conditions.append("Most MBA programs expect 2+ years of work experience — "
                          "expect interviews to probe this")

    # --- Backlogs: conditional note, never a hard rejection without a
    # published programme rule (batch 2). Legacy rows publish no
    # backlog rule, so the honest state is "confirm", not silence
    # (0 vs 30 backlogs used to give identical verdicts) and not
    # ineligible (no source says so).
    if s.backlogs > 0:
        conditions.append(
            f"Backlogs: you reported {s.backlogs} backlog(s); no backlog "
            "rule is published for this programme in UniQ, so confirm "
            "the limit on the official course page before applying. "
            "This is not a rejection.")

    # --- Budget (honest labelling, not a gate) ---
    total = u.total_cost_usd_per_year
    if s.budget_per_year_usd <= 0:
        budget_status, budget_note = "over", "No budget provided"
    elif total <= s.budget_per_year_usd:
        budget_status, budget_note = "within", "Fits your stated budget (tuition + living)"
    elif total <= s.budget_per_year_usd * 1.15:
        # One stretch definition across verified + modelled lanes:
        # total cost no more than 15% over budget. Tuition-only fit
        # with a far-over total is "over", never "slightly over".
        budget_status = "stretch"
        budget_note = ("Slightly over: tuition + living together exceed "
                       "your stated budget by no more than about 15%")
    else:
        budget_status = "over"
        if u.tuition_usd_per_year <= s.budget_per_year_usd:
            budget_note = ("Over budget: tuition alone fits, but tuition + "
                           "living together are more than about 15% above "
                           "your stated budget")
        else:
            gap_usd = u.tuition_usd_per_year - s.budget_per_year_usd
            budget_note = (f"Over budget: tuition alone is about "
                           f"{convert_from_usd(gap_usd, s.home_country)}/yr above "
                           f"your stated budget")
    if getattr(s, "budget_basis", "yearly") == "total" and s.total_budget_inr > 0:
        budget_note += (" (Compared per year: your total budget spread "
                        "over an assumed 2 years for this rough-guidance "
                        "row; verified programmes use their actual "
                        "programme duration.)")

    if failures:
        status = "ineligible"
    elif missing:
        status = "undetermined"
    elif conditions:
        status = "conditional"
    else:
        status = "eligible"
    return EligibilityVerdict(status=status, failures=failures, conditions=conditions,
                              missing=missing, english=eng,
                              budget_status=budget_status, budget_note=budget_note)


class ExcludedUniversity(BaseModel):
    profile: UniversityProfile
    failures: List[str] = Field(default_factory=list)


class EligibilityReport(BaseModel):
    """Outcome of the eligibility-first pipeline for the whole result set."""
    ranked: List[ComparisonResult] = Field(default_factory=list)      # eligible/conditional/undetermined, AI-ranked
    excluded: List[ExcludedUniversity] = Field(default_factory=list)  # failed mandatory gates — NO AI scores
    n_eligible: int = 0
    n_conditional: int = 0
    n_undetermined: int = 0
    n_within_budget: int = 0
    budget_floor_usd: float = 0.0    # cheapest total cost among ranked results
    cheapest_name: str = ""


def rank_with_eligibility(universities: List[UniversityProfile],
                          student: StudentProfile) -> EligibilityReport:
    """THE pipeline: mandatory eligibility gate first, AI ranking second.
    Clearly-ineligible universities receive no fit score at all; missing
    English proof yields 'undetermined' — shown, capped, never treated
    as fully eligible."""
    ranked: List[ComparisonResult] = []
    excluded: List[ExcludedUniversity] = []
    for u in universities:
        verdict = check_eligibility(u, student)
        if verdict.status == "ineligible":
            excluded.append(ExcludedUniversity(profile=u, failures=verdict.failures))
            continue
        r = score_one(u, student, verdict)
        ranked.append(r)
    # Safety net for callers that bypass strict_filter: results must
    # never show one institution twice under name variants
    # ('Toronto Metropolitan University' vs '... (TMU)'). Keep the
    # highest-scoring ranked row; an institution that made the ranked
    # list is not also reported as excluded.
    best_ranked: Dict[Tuple[str, str, str, str], ComparisonResult] = {}
    for r in ranked:
        key = institution_dedupe_key(r.profile)
        existing = best_ranked.get(key)
        if existing is None or (r.fit_score, _profile_quality(r.profile)) > \
                (existing.fit_score, _profile_quality(existing.profile)):
            best_ranked[key] = r
    ranked = list(best_ranked.values())
    best_excluded: Dict[Tuple[str, str, str, str], ExcludedUniversity] = {}
    for e in excluded:
        key = institution_dedupe_key(e.profile)
        if key in best_ranked:
            continue
        existing = best_excluded.get(key)
        if existing is None or _profile_quality(e.profile) > _profile_quality(existing.profile):
            best_excluded[key] = e
    excluded = list(best_excluded.values())
    # Budget-first (Phase 0): within-budget results always lead, then
    # stretch, then over-budget, each group ordered by internal fit.
    # An over-budget prestige name must never headline a shortlist the
    # student cannot afford.
    order = {"within": 0, "stretch": 1, "over": 2}
    ranked.sort(key=lambda r: (order[r.budget_status], -r.fit_score))
    costs = [(r.profile.total_cost_usd_per_year, r.profile.name) for r in ranked]
    floor, cheapest = min(costs) if costs else (0.0, "")
    return EligibilityReport(
        ranked=ranked, excluded=excluded,
        n_eligible=sum(1 for r in ranked if r.eligibility_status == "eligible"),
        n_conditional=sum(1 for r in ranked if r.eligibility_status == "conditional"),
        n_undetermined=sum(1 for r in ranked if r.eligibility_status == "undetermined"),
        n_within_budget=sum(1 for r in ranked if r.budget_status == "within"),
        budget_floor_usd=floor, cheapest_name=cheapest)


class BudgetAssessment(BaseModel):
    level: str          # "ok" | "tight" | "unrealistic"
    message: str = ""
    cheapest_usd: float = 0.0


def assess_budget(student: StudentProfile,
                  cheapest_actual_usd: float = 0.0,
                  cheapest_actual_name: str = "",
                  cheapest_verified: bool = False) -> BudgetAssessment:
    """Reality-check the budget. When actual ranked results exist the
    floor message uses the cheapest actual result, never a generic
    country minimum that can disagree with the list below it."""
    # Only score countries we actually have cost profiles for; if the student's
    # selection contains none of them (e.g. a stale/unsupported country string),
    # fall back to the TOP10 baseline instead of crashing the request.
    countries = [c for c in (student.preferred_countries or TOP10_COUNTRIES)
                 if c in COUNTRY_PROFILE] or TOP10_COUNTRIES
    floors = []
    for c in countries:
        cp = COUNTRY_PROFILE[c]
        tuition_floor = cp["tuition_usd"] * (0.85 if student.degree_level == "Bachelor's" else 1.0) * 0.6
        floors.append((tuition_floor + cp["living_usd"] * 0.9, c))
    cheapest, cheapest_country = min(floors)
    if cheapest_actual_usd > 0:
        if student.budget_per_year_usd >= cheapest_actual_usd:
            return BudgetAssessment(level="ok", cheapest_usd=cheapest_actual_usd)
        ratio_a = (student.budget_per_year_usd / cheapest_actual_usd
                   if cheapest_actual_usd else 0)
        level_a = "tight" if ratio_a >= 0.7 else "unrealistic"
        who = f" ({cheapest_actual_name})" if cheapest_actual_name else ""
        selected = set(student.preferred_countries or [])
        cheaper = [("the UK" if c=="United Kingdom" else c) for c in ("Germany", "United Kingdom") if c not in selected]
        cheaper_hint = (f"add a cheaper destination such as {' or '.join(cheaper)}, or raise the budget. "
                        if cheaper else "or raise the budget. ")
        if getattr(student, "budget_basis", "yearly") == "total" and student.total_budget_inr > 0:
            budget_phrase = f"Rs {student.total_budget_inr/100000:.1f} lakh total for the whole course"
            cheapest_phrase = (f"about {convert_from_usd(cheapest_actual_usd, student.home_country)}/yr all-in "
                               "(compare it with your total using each programme's actual duration on its card)")
        else:
            budget_phrase = f"about {convert_from_usd(student.budget_per_year_usd, student.home_country)}/yr"
            cheapest_phrase = f"about {convert_from_usd(cheapest_actual_usd, student.home_country)}/yr all-in"
        return BudgetAssessment(
            level=level_a, cheapest_usd=cheapest_actual_usd,
            message=(
                f"None of the options below fit your stated budget of {budget_phrase}. "
                f"The cheapest actual option{who} is {cheapest_phrase} "
                + ("(checked on official pages). " if cheapest_verified else "(rough modelled estimate). ")
                + ("" if cheapest_verified else "Modelled cost means estimated tuition plus living, not an official fee. ")
                + "They are shown separately as over budget, not as matches. "
                + "Check whether your figure is per year or total for the whole course, "
                + cheaper_hint
                + "Treat scholarships as a bonus, never as the plan."))
    if student.budget_per_year_usd >= cheapest:
        return BudgetAssessment(level="ok", cheapest_usd=cheapest)
    # Below the realistic floor everywhere selected
    afford_hint = ""
    all_floors = sorted(
        (COUNTRY_PROFILE[c]["tuition_usd"] * 0.6 + COUNTRY_PROFILE[c]["living_usd"] * 0.9, c)
        for c in TOP10_COUNTRIES)
    affordable = [c for cost, c in all_floors if cost <= student.budget_per_year_usd]
    if affordable and set(affordable) - set(countries):
        afford_hint = (" More affordable destinations for your budget include: "
                       + ", ".join(sorted(set(affordable) - set(countries))[:3]) + ".")
    ratio = student.budget_per_year_usd / cheapest if cheapest else 0
    level = "tight" if ratio >= 0.7 else "unrealistic"
    message = (
        f"Your budget of ~${student.budget_per_year_usd:,.0f}/yr is below the realistic minimum "
        f"of ~${cheapest:,.0f}/yr (cheapest option: {cheapest_country}, tuition + living) for your "
        f"selection. You can increase your budget, target scholarships aggressively, or consider "
        f"more affordable countries.{afford_hint}")
    return BudgetAssessment(level=level, message=message, cheapest_usd=cheapest)

# =========================================================================
# 6. THE RECOMMENDATION ENGINE — eight weighted pillars, one AI Fit Score
#    (only ever invoked AFTER the mandatory eligibility gate above)
# =========================================================================

# pillar key -> (label, icon, base weight). Weights sum to 100.
PILLARS: Dict[str, Tuple[str, str, float]] = {
    "academic":    ("Admission Fit",   "🎓", 18),
    "course":      ("Course Match",    "📚", 16),
    "roi":         ("Cost & ROI",      "💰", 16),
    "career":      ("Career Outcomes", "💼", 15),
    "reputation":  ("Reputation",      "🏆", 12),
    "location":    ("Location Fit",    "📍", 9),
    "scholarship": ("Scholarships",    "🎗", 7),
    "visa":        ("Visa & Life",     "🛂", 7),
}

PRIORITY_OPTIONS = [
    "No specific priority",
    "Low tuition fees / affordability",
    "Strong placement record",
    "Scholarships & financial aid",
    "Studying in my preferred country",
    "Top academic reputation",
    "Internship / co-op opportunities",
]

# Which pillar a stated priority amplifies (weight ×1.5, then renormalized).
_PRIORITY_TO_PILLAR = {
    "Low tuition fees / affordability": "roi",
    "Strong placement record": "career",
    "Scholarships & financial aid": "scholarship",
    "Studying in my preferred country": "location",
    "Top academic reputation": "reputation",
    "Internship / co-op opportunities": "career",
}


def pillar_weights(student: StudentProfile) -> Dict[str, float]:
    """Base weights, shifted toward the student's stated priority and
    renormalized to sum to 100. Modular: tune PILLARS / the boost factor
    without touching any scoring code."""
    weights = {k: float(w) for k, (_, _, w) in PILLARS.items()}
    boosted = _PRIORITY_TO_PILLAR.get(student.priority_focus)
    if boosted:
        weights[boosted] *= 1.5
    total = sum(weights.values())
    return {k: w * 100 / total for k, w in weights.items()}


BASE_ADMISSION_CHANCE_BY_TIER = {5: 22, 4: 40, 3: 58, 2: 78, 1: 88}


def compute_admission_chance(u: UniversityProfile, s: StudentProfile) -> float:
    """Academic-realism estimate. Illustrative, never an official probability."""
    chance = float(BASE_ADMISSION_CHANCE_BY_TIER.get(u.competitiveness, 55))

    equiv = ielts_equivalent(s)
    if equiv is not None:
        margin = equiv - u.ielts_required
        chance += max(min(margin * 12, 24), -30)

    gpa_margin = s.cgpa_percent - u.gpa_required_percent
    chance += max(min(gpa_margin * 0.5, 20), -25)

    if s.gre_score and s.gre_score >= 315:
        chance += 5
    if s.gmat_score and s.gmat_score >= 650:
        chance += 5
    if s.sat_score and s.sat_score >= 1400:
        chance += 5
    if s.act_score and s.act_score >= 32:
        chance += 5

    # Work experience helps most for MBA/business programs.
    if s.work_experience_years >= 2:
        chance += 8 if u.course_name == "MBA" else 3
    elif u.course_name == "MBA" and s.work_experience_years < 2:
        chance -= 10  # most MBA programs expect 2+ years

    # Backlogs hurt more at selective places.
    if s.backlogs > 0:
        chance -= min(s.backlogs * (3 if u.competitiveness >= 4 else 2), 15)

    return max(min(chance, 96), 4)  # never claim a literal 0% or 100%


def admission_note(chance: float) -> str:
    if chance >= 70:
        return "High admit likelihood"
    if chance >= 45:
        return "Competitive"
    return "Ambitious reach"


def _intake_matches(student_intake: str, u: UniversityProfile) -> Optional[bool]:
    """None = can't tell (no intake given). Matches on season keywords."""
    intake = (student_intake or "").lower()
    if not intake:
        return None
    season_aliases = {
        "fall": ["fall", "september", "sep", "august", "aug", "october", "oct", "winter (oct)"],
        "spring": ["spring", "january", "jan", "february", "feb"],
        "summer": ["summer", "may", "april", "apr", "july", "jul"],
    }
    uni_text = " ".join(u.intakes).lower()
    for season, aliases in season_aliases.items():
        if season in intake or any(a in intake for a in aliases[1:]):
            if any(a in uni_text for a in aliases):
                return True
    return False if any(w in intake for w in ["fall", "spring", "summer", "winter", "jan", "sep", "feb", "jul"]) else None


# ---- Pillar scorers: each returns score 0..1 and appends reasons/risks ----

def _score_academic(u: UniversityProfile, s: StudentProfile, chance: float,
                    reasons: list, risks: list) -> float:
    # English reasons/risks come from the verdict's EnglishCheck (exact
    # requirement-vs-score detail) — only the positive case is echoed here.
    equiv = ielts_equivalent(s)
    if equiv is not None and equiv >= u.ielts_required:
        reasons.append(f"Your English level (≈ IELTS {equiv:g}) clears the IELTS {u.ielts_required:g} requirement")
    if s.cgpa_percent and s.cgpa_percent < u.gpa_required_percent:
        risks.append(f"Academic score below the typical ~{u.gpa_required_percent:.0f}% cutoff")
    if u.course_name == "MBA" and s.work_experience_years >= 2:
        reasons.append(f"Your {s.work_experience_years:g} yrs of work experience strengthens this MBA application")
    if s.backlogs > 0 and u.competitiveness >= 4:
        risks.append("Backlogs weigh more at highly selective institutions")
    return chance / 100.0


def _score_course(u: UniversityProfile, s: StudentProfile,
                  reasons: list, risks: list) -> float:
    overlap = len(_course_words(s.target_course) & _course_words(u.course_name)) \
        / max(len(_course_words(s.target_course)), 1)
    if overlap >= 0.5:
        reasons.append(f"'{u.course_name}' closely matches your target course")
        score = 1.0
    elif overlap > 0 or u.course_category == COURSE_CATALOG.get(s.target_course):
        reasons.append(f"'{u.course_name}' is closely related to your target field")
        score = 0.65
    else:
        risks.append("Course name doesn't closely match your target — check the curriculum")
        score = 0.25
    if u.course_category in u.subject_strengths:
        score = min(score + 0.1, 1.0)
    return score


def _score_reputation(u: UniversityProfile, reasons: list) -> float:
    # QS figures on legacy rows are approximate/unverified in UniQ
    # (qsRankApprox): label them, never state them as checked fact.
    score = u.competitiveness / 5 * 0.65
    if u.qs_rank:
        if u.qs_rank <= 50:
            score += 0.35
            reasons.append(f"QS rank about #{u.qs_rank} in UniQ data "
                           "(approximate, unverified; confirm the current ranking)")
        elif u.qs_rank <= 150:
            score += 0.25
            reasons.append(f"QS rank about #{u.qs_rank} in UniQ data "
                           "(approximate, unverified; confirm the current ranking)")
        elif u.qs_rank <= 300:
            score += 0.15
    elif u.name in ELITE_BUSINESS_SCHOOLS or u.name in STRONG_BUSINESS_SCHOOLS:
        score += 0.3
    if "Research" in u.institution_type:
        score = min(score + 0.05, 1.0)
    return min(score, 1.0)


def _score_career(u: UniversityProfile, reasons: list) -> float:
    # Placement/salary/co-op on legacy rows are synthesized. They may
    # still order rows internally, but no co-op, placement or salary
    # claim is emitted as a reason (batch 2 honesty fix).
    score = min(u.placement_rate_percent / 95, 1.0) * 0.5
    baseline = COUNTRY_PROFILE[u.country]["salary_usd"]
    score += min(u.avg_grad_salary_usd / baseline, 1.4) / 1.4 * 0.3
    if u.internship_support:
        score += 0.2
    return min(score, 1.0)


def _score_roi(u: UniversityProfile, s: StudentProfile,
               reasons: list, risks: list) -> float:
    # Budget component (0..1)
    total_cost = u.total_cost_usd_per_year
    if total_cost <= s.budget_per_year_usd:
        reasons.append(f"Total yearly cost (~{convert_from_usd(total_cost, s.home_country)} incl. living) fits your budget")
        budget_score = 1.0
    elif u.tuition_usd_per_year <= s.budget_per_year_usd:
        risks.append("Tuition fits, but tuition + living together exceed your budget")
        budget_score = 0.55
    elif u.tuition_usd_per_year <= s.budget_per_year_usd * 1.15:
        risks.append("Tuition alone is slightly above your budget")
        budget_score = 0.3
    else:
        risks.append("Costs significantly exceed your stated budget")
        budget_score = 0.08
    # Payback component (0..1): whole-program cost vs. typical starting salary
    program_cost = total_cost * u.duration_years
    payback_years = program_cost / max(u.avg_grad_salary_usd, 1)
    if payback_years <= 0.8:
        payback_score = 1.0
    elif payback_years >= 4:
        payback_score = 0.1
    else:
        payback_score = 1.0 - (payback_years - 0.8) / (4 - 0.8) * 0.9
    # No salary/payback reason: graduate salary on legacy rows is
    # synthesized, so a payback claim would be invented (batch 2).
    return budget_score * 0.55 + payback_score * 0.45


def _score_scholarship(u: UniversityProfile, s: StudentProfile,
                       reasons: list, risks: list) -> float:
    # Scholarship names on legacy rows are synthesized: never emit
    # "Funding available (e.g. ...)" as fact (batch 2).
    if s.wants_scholarship:
        risks.append("Scholarship availability is not verified in UniQ "
                     "for this programme; confirm funding on the "
                     "official course page")
    if u.scholarships_available:
        return 1.0 if s.wants_scholarship else 0.85
    return 0.1 if s.wants_scholarship else 0.35


def _score_location(u: UniversityProfile, s: StudentProfile,
                    reasons: list, risks: list) -> float:
    """Country is the hard filter (strict_filter); preferred city is a
    boost inside it. With a preferred city set, institutions there get
    the full location score while other institutions in the selected
    countries score lower but stay in the results — previously both
    scored 1.0, so the city preference had no ranking effect at all
    once the (removed) city hard filter stopped hiding everything else."""
    country_match = u.country in s.preferred_countries if s.preferred_countries else None
    city_match = bool(s.preferred_city) and \
        _normalized_text(s.preferred_city) == _normalized_text(u.city)
    if city_match and country_match is not False:
        if country_match:
            reasons.append(f"In your preferred country ({u.country})")
        reasons.append(f"In your preferred city ({u.city})")
        score = 1.0
    elif country_match:
        reasons.append(f"In your preferred country ({u.country})")
        score = 0.65 if s.preferred_city else 1.0
    elif country_match is None:
        score = 0.45 if s.preferred_city else 0.6
    else:
        # Outside the selected countries a matching city name must not
        # override the country preference (e.g. Toronto, Canada when
        # only the USA was selected).
        score = 0.15
    intake_ok = _intake_matches(s.intake_session, u)
    # Legacy intake lists are a country pattern, not a checked
    # programme fact: label unverified either way (batch 2).
    if intake_ok is True:
        reasons.append("Intake pattern in UniQ data includes your target "
                       f"intake ({', '.join(u.intakes)}); unverified "
                       "estimate, confirm the start date on the "
                       "official course page")
    elif intake_ok is False:
        risks.append("Your intake may not be offered — UniQ pattern "
                     f"lists: {', '.join(u.intakes)} (unverified estimate)")
        score *= 0.55
    else:
        score *= 0.85
    return score


def _score_visa(u: UniversityProfile, reasons: list) -> float:
    meta = COUNTRY_META.get(u.country)
    if not meta:
        return 0.6
    score = (meta["visa"] / 5) * 0.55 + ((meta["safety"] + meta["qol"]) / 2 / 5) * 0.45
    if meta["psw_years"] >= 2:
        reasons.append(f"Post-study work route in {u.country} "
                       f"({meta['psw_note']}); general country pattern, "
                       "check the current immigration rules")
    return min(score, 1.0)


# ---- Headline & strength chips (Bug 5: dynamic, engaging card content) ----

def _headline(u: UniversityProfile, chance: float, pillars: Dict[str, float]) -> str:
    """One honest line per legacy card.

    Batch 2: no synthesized co-op / top-employer / placement /
    salary / international-share / QS headline stated as fact.
    Legacy rows are rough guidance; the headline says so.
    """
    return (f"{u.course_name} in {u.city}, {u.country} — rough-guidance "
            "row, not yet checked on the official course page.")


def _strength_chips(pillars: Dict[str, float]) -> List[str]:
    """Top-3 pillar chips like '💼 Career Outcomes' for the card."""
    top = sorted(pillars.items(), key=lambda kv: kv[1], reverse=True)[:3]
    return [f"{PILLARS[k][1]} {PILLARS[k][0]}" for k, v in top if v >= 55]


def fit_label(score: float) -> str:
    if score >= 85:
        return "Exceptional match"
    if score >= 72:
        return "Excellent match"
    if score >= 60:
        return "Strong match"
    if score >= 48:
        return "Good match"
    return "Fair match"


def honest_fit_label(score: float, verdict: "EligibilityVerdict",
                     u: UniversityProfile, s: StudentProfile) -> str:
    """Phase 0: a capped or compromised result is never Strong/Excellent.

    Priority names the actual blocker: missing English proof, then
    over budget, then below-cutoff/conditional. Only an eligible,
    within-budget, English-met, at-or-above-cutoff result may carry
    the Strong/Excellent/Exceptional wording."""
    english = verdict.english.status if verdict.english else "met"
    if english == "missing" or verdict.status == "undetermined":
        return "Needs English score"
    if verdict.budget_status != "within":
        return "Over budget"
    if english == "below" or verdict.status in ("conditional", "ineligible"):
        return "Borderline"
    if s.cgpa_percent > 0 and s.cgpa_percent < u.gpa_required_percent:
        return "Borderline"
    return fit_label(score)


def score_one(u: UniversityProfile, s: StudentProfile,
              verdict: Optional["EligibilityVerdict"] = None) -> ComparisonResult:
    """Run all eight pillars, blend with (priority-adjusted) weights.
    `verdict` comes from the mandatory eligibility gate; when the student is
    only conditionally eligible, the admission chance is capped and the
    conditions surface as risks — high match scores are never awarded
    against unmet mandatory requirements."""
    if verdict is None:
        verdict = check_eligibility(u, s)
    reasons: List[str] = []
    risks: List[str] = []
    chance = compute_admission_chance(u, s)
    if verdict.status == "ineligible":
        # Compare/detail views still score ineligible universities; never
        # label one an "Excellent match" (was fit 74 / Excellent at 40%
        # academics + IELTS 5.0).
        chance = min(chance, 25.0)
        risks.extend(verdict.failures)
    elif verdict.status == "conditional":
        chance = min(chance, 55.0)          # conditional ≠ strong admit — cap it
        risks.extend(verdict.conditions)
    elif verdict.status == "undetermined":
        chance = min(chance, 50.0)          # can't verify a mandatory requirement
        risks.extend(verdict.missing)

    raw = {
        "academic": _score_academic(u, s, chance, reasons, risks),
        "course": _score_course(u, s, reasons, risks),
        "reputation": _score_reputation(u, reasons),
        "career": _score_career(u, reasons),
        "roi": _score_roi(u, s, reasons, risks),
        "scholarship": _score_scholarship(u, s, reasons, risks),
        "location": _score_location(u, s, reasons, risks),
        "visa": _score_visa(u, reasons),
    }
    weights = pillar_weights(s)
    fit = sum(raw[k] * weights[k] for k in raw)
    if verdict.status == "ineligible":
        fit = min(fit, 45.0)                # hard-gate failure caps hardest
    elif verdict.status == "conditional":
        fit = min(fit, 68.0)                # never an "Excellent match" on conditions
    elif verdict.status == "undetermined":
        fit = min(fit, 62.0)                # unverified mandatory requirement caps harder
    pillar_pct = {k: round(v * 100, 0) for k, v in raw.items()}

    if _PRIORITY_TO_PILLAR.get(s.priority_focus) and \
            raw[_PRIORITY_TO_PILLAR[s.priority_focus]] >= 0.75:
        # Career/scholarship pillars rest on synthesized legacy data:
        # never claim the programme "excels" at those as fact.
        if _PRIORITY_TO_PILLAR[s.priority_focus] in ("career", "scholarship"):
            reasons.append("Your top priority "
                           f"({s.priority_focus.split('/')[0].strip().lower()}) "
                           "is not verified in UniQ for this programme; "
                           "confirm it on the official course page")
        else:
            reasons.append(f"🎯 Excels at your top priority: {s.priority_focus.split('/')[0].strip().lower()}")

    # Honest budget messaging: a reason ONLY when truly within budget.
    if verdict.budget_status != "within":
        # scrub any pillar-generated "fits your budget" phrasing, keep the truth
        reasons = [x for x in reasons if "fits your budget" not in x]
        if verdict.budget_note and verdict.budget_note not in risks:
            risks.insert(0, verdict.budget_note)

    return ComparisonResult(
        profile=u,
        fit_score=round(min(fit, 100), 1),
        fit_label=honest_fit_label(fit, verdict, u, s),
        admission_chance_percent=round(chance, 0),
        admission_note=admission_note(chance),
        pillar_scores=pillar_pct,
        headline=_headline(u, chance, pillar_pct),
        strengths=_strength_chips(pillar_pct),
        reasons=reasons, risks=risks,
        eligibility_status=verdict.status,
        conditional_note="; ".join(verdict.conditions or verdict.missing),
        english_status=verdict.english.status if verdict.english else "met",
        english_detail=verdict.english.detail if verdict.english else "",
        budget_status=verdict.budget_status,
        budget_note=verdict.budget_note,
    )


def rank_all(universities: List[UniversityProfile], student: StudentProfile) -> List[ComparisonResult]:
    """Backward-compatible ranking used by compare/details views. Runs the
    same eligibility-aware scoring; for the eligibility-FIRST results
    pipeline (with exclusions) use rank_with_eligibility."""
    results = [score_one(u, student) for u in universities]
    order = {"within": 0, "stretch": 1, "over": 2}
    return sorted(results, key=lambda r: (order[r.budget_status], -r.fit_score))


# =========================================================================
# 7. NARRATIVE GENERATION — AI-insight text for the details page.
#    Deterministic templates over profile facts + pillar outcomes.
# =========================================================================

def generate_why_choose(r: ComparisonResult, s: StudentProfile) -> str:
    """Honest legacy narrative: no synthesized placement, salary,
    co-op, scholarship, acceptance or QS claim stated as fact."""
    u = r.profile
    bits = [
        f"{u.name} in {u.city}, {u.country} lists {u.course_name} at "
        f"{u.degree_level} level in UniQ rough-guidance data. This row "
        "has not been checked on the official course page, so confirm "
        "eligibility, fees, intakes, funding and career support there "
        "before deciding."
    ]
    money = (f"Modelled cost is about "
             f"{convert_from_usd(u.tuition_usd_per_year, s.home_country)}/year "
             f"tuition plus ~{convert_from_usd(u.living_cost_usd_per_year, s.home_country)} "
             "living costs (rough estimate) and ")
    money += ("fits inside your stated yearly budget."
              if u.total_cost_usd_per_year <= s.budget_per_year_usd
              else "sits above your stated yearly budget.")
    bits.append(money)
    if r.fit_label in ("Needs English score", "Over budget", "Borderline"):
        bits.append(f"Read the label first: this one is \u201c{r.fit_label}\u201d "
                    "for your profile, so treat it as a planning option, "
                    "not a promise.")
    return " ".join(bits)


def generate_pros_cons(u: UniversityProfile) -> Tuple[List[str], List[str]]:
    """No synthesized pro/con stated as fact (batch 2)."""
    pros = ["Rough-guidance row: use it to shortlist, then confirm "
            "every detail on the official course page"]
    cons = ["Placement, salary, co-op, scholarship and acceptance "
            "figures are not verified in UniQ for this programme"]
    if u.qs_rank is None:
        cons.append("No QS rank recorded in UniQ data (unverified)")
    return pros, cons


# =========================================================================
# 8. ADMISSION ROADMAP — "Enhance My Admission Chances" gap analysis.
#    Deterministic, explainable, profile-vs-requirements engine.
# =========================================================================

class RoadmapItem(BaseModel):
    priority: str          # "High" | "Medium" | "Optional"
    area: str              # e.g. "English score", "SOP"
    action: str            # concrete recommendation
    impact: str            # estimated effect, clearly indicative


class AdmissionRoadmap(BaseModel):
    probability_label: str          # "High" | "Moderate" | "Low"
    probability_percent: float
    summary: str
    strengths: List[str] = Field(default_factory=list)
    gaps: List[str] = Field(default_factory=list)
    items: List[RoadmapItem] = Field(default_factory=list)
    projected_chance_percent: float = 0.0   # if High-priority items completed
    disclaimer: str = ("These are indicative estimates from our matching engine, "
                       "not guarantees — admissions decisions involve many factors "
                       "beyond any model.")


def generate_admission_roadmap(u: UniversityProfile, s: StudentProfile) -> AdmissionRoadmap:
    chance = compute_admission_chance(u, s)
    label = "High" if chance >= 70 else ("Moderate" if chance >= 45 else "Low")

    strengths: List[str] = []
    gaps: List[str] = []
    items: List[RoadmapItem] = []
    projected = chance

    equiv = ielts_equivalent(s)
    # --- English ---
    if equiv is None:
        gaps.append("No English test score on file")
        items.append(RoadmapItem(
            priority="High", area="English test",
            action=f"Book an English test and target IELTS {u.ielts_required + 0.5:g} "
                   f"(or TOEFL {min(u.toefl_required + 6, 120)}) — above the "
                   f"IELTS {u.ielts_required:g} minimum",
            impact="Unlocks eligibility; a strong score also helps scholarship files"))
        projected += 15
    elif equiv < u.ielts_required:
        gaps.append(f"English (≈ IELTS {equiv:g}) below the IELTS {u.ielts_required:g} requirement")
        items.append(RoadmapItem(
            priority="High", area="English score",
            action=f"Retake and raise to IELTS {u.ielts_required + 0.5:g} "
                   f"(TOEFL {min(u.toefl_required + 6, 120)} / PTE {min(u.pte_required + 7, 90)}) — "
                   "0.5 above the cutoff is the sweet spot for competitive files",
            impact="Clears the English gate with headroom"))
        projected += min((u.ielts_required + 0.5 - equiv) * 12, 25)
    elif equiv >= u.ielts_required + 0.5:
        strengths.append(f"English comfortably above requirement (≈ IELTS {equiv:g} vs {u.ielts_required:g})")
    else:
        strengths.append(f"English meets the requirement (≈ IELTS {equiv:g})")
        items.append(RoadmapItem(
            priority="Optional", area="English score",
            action=f"A retake to IELTS {u.ielts_required + 1:g} would move you from 'meets' to 'exceeds'",
            impact="Small boost (~+5), mostly useful for scholarship consideration"))

    # --- Academics ---
    margin = s.cgpa_percent - u.gpa_required_percent
    if s.cgpa_percent <= 0:
        gaps.append("No academic score provided")
    elif margin < 0:
        gaps.append(f"Academic score ({academic_display(s)}) below the typical ~{u.gpa_required_percent:.0f}% cutoff")
        items.append(RoadmapItem(
            priority="High", area="Academics",
            action="Grades are usually fixed — offset the gap with a strong GRE/GMAT, "
                   "graded certifications (e.g. university-partnered online courses), and an "
                   "upward-trend explanation in your SOP",
            impact="Can partially offset a below-cutoff GPA at moderately selective schools"))
    elif margin >= 10:
        strengths.append(f"Academics well above the bar ({academic_display(s)} vs ~{u.gpa_required_percent:.0f}%)")
    else:
        strengths.append(f"Academics meet the typical cutoff ({academic_display(s)})")

    # --- Aptitude tests ---
    if u.degree_level in ("Master's", "PhD"):
        if u.course_name == "MBA":
            if s.gmat_score >= 650:
                strengths.append(f"Competitive GMAT ({s.gmat_score:.0f})")
            elif s.gmat_score > 0:
                items.append(RoadmapItem(
                    priority="Medium", area="GMAT",
                    action=f"Retake GMAT targeting 650+ (you have {s.gmat_score:.0f})",
                    impact="Helps at GMAT-weighting business schools"))
            else:
                items.append(RoadmapItem(
                    priority="Medium", area="GMAT/GRE",
                    action="Take the GMAT (target 650+) or GRE equivalent — waivers exist "
                           "but a strong score widens scholarship access",
                    impact="≈ +5–10 points; also strengthens scholarship files"))
            if s.work_experience_years < 2:
                gaps.append(f"Work experience ({s.work_experience_years:g} yr) below the typical 2+ yr MBA expectation")
                items.append(RoadmapItem(
                    priority="High", area="Work experience",
                    action="Gain 1–2 more years of full-time experience (or target MiM programs "
                           "designed for early-career profiles instead)",
                    impact="Largest single lever for MBA applications"))
                projected += 12
            else:
                strengths.append(f"Solid work experience for MBA ({s.work_experience_years:g} yrs)")
        elif "GRE" in u.gre_gmat_note and "not required" not in u.gre_gmat_note.lower():
            if s.gre_score >= 315:
                strengths.append(f"Strong GRE ({s.gre_score:.0f})")
            elif s.gre_score > 0:
                items.append(RoadmapItem(
                    priority="Medium", area="GRE",
                    action=f"Retake GRE targeting 315+ (quant-heavy for {u.course_category}); you have {s.gre_score:.0f}",
                    impact="Helps at GRE-recommending programs"))
            else:
                items.append(RoadmapItem(
                    priority="Medium", area="GRE",
                    action="Take the GRE (target 315+, Q160+) — recommended for this program tier",
                    impact="≈ +5 points; differentiates internationals at selective US schools"))

    # --- Backlogs ---
    if s.backlogs > 0:
        gaps.append(f"{s.backlogs} backlog(s) on record")
        items.append(RoadmapItem(
            priority="Medium", area="Backlogs",
            action="Clear all pending backlogs before applying and address them briefly and "
                   "positively in your SOP (what changed, upward trend since)",
            impact="Removes a known drag on selective applications"))

    # --- Experience & profile depth (always relevant) ---
    if u.course_category == "Computing & IT":
        items.append(RoadmapItem(
            priority="Medium", area="Projects & portfolio",
            action="Ship 2–3 substantial public projects (GitHub) aligned with the curriculum — "
                   "e.g. an end-to-end ML pipeline or production-style web service",
            impact="Strengthens SOP evidence for computing programmes"))
        items.append(RoadmapItem(
            priority="Optional", area="Certifications",
            action="One recognized cloud/data certification (AWS/GCP/Azure or equivalent)",
            impact="Minor admissions effect, larger effect on internship callbacks"))
    elif u.course_category == "Engineering":
        items.append(RoadmapItem(
            priority="Medium", area="Research & projects",
            action="Add a research internship, capstone write-up, or a published/preprint paper "
                   "with a faculty recommender",
            impact="Key differentiator for research-oriented programs"))
    else:
        items.append(RoadmapItem(
            priority="Medium", area="Leadership & impact",
            action="Document 1–2 quantified leadership stories (team size, budget, outcome) "
                   "for essays and interviews",
            impact="Core of competitive business-school files"))

    if s.work_experience_years == 0 and u.course_name != "MBA":
        items.append(RoadmapItem(
            priority="Medium", area="Internship",
            action="Complete at least one relevant internship (even remote/part-time) before the intake",
            impact="Stronger SOP evidence and work experience"))

    items.append(RoadmapItem(
        priority="High", area="SOP",
        action=f"Write a programme-specific SOP that names real modules "
               f"from {u.name}'s official course page and connects them to your goal",
        impact="Generic SOPs are the most common rejection driver at this tier"))
    items.append(RoadmapItem(
        priority="Medium", area="LORs",
        action="Secure 2–3 recommenders who supervised you directly; brief them with your CV "
               "and the program's focus 4+ weeks before deadlines",
        impact="Late/generic LORs frequently delay otherwise-complete applications"))
    if s.wants_scholarship:
        items.append(RoadmapItem(
            priority="High", area="Scholarships",
            action="Check funding on the official course page and apply "
                   "early; scholarship availability is not verified in "
                   "UniQ for this programme",
            impact="Directly addresses your stated funding priority"))

    projected = max(min(projected, 96), chance)
    priority_rank = {"High": 0, "Medium": 1, "Optional": 2}
    items.sort(key=lambda i: priority_rank[i.priority])

    summary = (f"No admission percentage is shown for {u.name}: it would be a "
               "guess dressed as a number. "
               + ("Work through the high-priority actions below first; they close "
                  "real requirement gaps. " if projected > chance + 2 else
                  "Your profile already covers the fundamentals — the actions below protect "
                  "and polish an application that is in good shape. ")
               + "The official course page is the final authority.")

    return AdmissionRoadmap(
        probability_label=label, probability_percent=round(chance, 0),
        summary=summary, strengths=strengths, gaps=gaps, items=items,
        projected_chance_percent=round(projected, 0))


# =========================================================================
# 9. REVIEWS & MEDIA DIGEST — AI-style synthesis over our reference data.
#    HONESTY: we do NOT scrape Reddit/Google/YouTube (ToS + reliability).
#    This digest is generated from the university's profile attributes and
#    clearly labelled as such, with link-outs to the real platforms so
#    students can read primary sources themselves.
# =========================================================================

class ReviewDigest(BaseModel):
    sentiment_label: str            # "Very positive" ... "Mixed"
    sentiment_score: float          # 0-100
    summary: str
    praised: List[str] = Field(default_factory=list)
    concerns: List[str] = Field(default_factory=list)
    approx_signals: int             # illustrative volume of public discussion
    refreshed: str = DATA_REFRESHED
    basis_note: str = ("Synthesized by our engine from this university's reference profile — "
                       "not scraped from review platforms. Use the links below to read "
                       "primary student discussions directly.")


def generate_review_digest(u: UniversityProfile) -> ReviewDigest:
    """No audited review data exists: say so, invent nothing."""
    return ReviewDigest(
        sentiment_label="", sentiment_score=0,
        summary="UniQ has no audited student-review data for this university.",
        praised=[], concerns=[], approx_signals=0,
        basis_note="No review data shown.")


# =========================================================================
# 10. AI RE-RANK (LOCAL ENGINE) — explainable, zero-configuration re-rank
#     that works without any API key. It re-weights the pillar scores using
#     a counselor-style lens (risk balance + stated goals + free-text notes)
#     and explains every move. An optional OpenAI pass can layer on top.
# =========================================================================

class RerankEntry(BaseModel):
    name: str
    old_rank: int
    new_rank: int
    movement: str        # "▲ 2", "▼ 1", "—"
    reason: str


_NOTE_KEYWORDS = {
    "coop": ("career", ["co-op", "coop", "internship", "work experience", "part-time", "part time"]),
    "cheap": ("roi", ["cheap", "affordable", "budget", "low fee", "low tuition", "cost"]),
    "rank": ("reputation", ["ranking", "reputation", "prestige", "top university", "world class"]),
    "stay": ("visa", ["pr ", "settle", "immigration", "stay back", "post study", "work visa"]),
    "fund": ("scholarship", ["scholarship", "funding", "financial aid", "assistantship"]),
    "community": ("location", ["community", "indian students", "city life", "safe", "safety"]),
}


def local_ai_rerank(student: StudentProfile, results: List["ComparisonResult"],
                    top_n: int = 10) -> List[RerankEntry]:
    """Counselor-lens re-rank of the top N results. Adjustments:
    * free-text priority_note keywords boost matching pillars,
    * risk balance: heavy penalty if English/GPA hard requirements unmet,
    * shortlist diversity: gently lifts high-admit options so the top of
      the list isn't all reach schools.
    Fully deterministic and explainable — no network, no API key."""
    subset = results[:top_n]
    note = (student.priority_note or "").lower()
    boosted_pillars = {p for _k, (p, words) in _NOTE_KEYWORDS.items()
                       if any(w in note for w in words)}

    adjusted: List[Tuple[float, "ComparisonResult", List[str]]] = []
    for r in subset:
        score = r.fit_score
        why: List[str] = []
        for p in boosted_pillars:
            pv = r.pillar_scores.get(p, 0)
            delta = (pv - 50) * 0.08
            score += delta
            label = PILLARS[p][0].lower()
            if delta > 1.5:
                why.append(f"strong on the {label} you asked for in your notes")
            elif delta < -1.5:
                why.append(f"weaker on the {label} you asked for in your notes")
        equiv = ielts_equivalent(student)
        if equiv is not None and equiv < r.profile.ielts_required:
            score -= 6
            why.append("English requirement currently unmet — risky until retaken")
        if student.cgpa_percent and student.cgpa_percent < r.profile.gpa_required_percent:
            score -= 4
            why.append("academic cutoff concern")
        if r.admission_chance_percent >= 70 and r.fit_score >= 60:
            score += 2.5
            why.append("dependable admit that anchors your shortlist")
        elif r.admission_chance_percent < 40:
            score -= 1.5
            why.append("ambitious reach — keep, but pair with safer options")
        adjusted.append((score, r, why))

    adjusted.sort(key=lambda t: t[0], reverse=True)
    old_pos = {profile_key(r.profile): i + 1 for i, r in enumerate(subset)}

    entries: List[RerankEntry] = []
    for new_rank, (score, r, why) in enumerate(adjusted, start=1):
        old = old_pos[profile_key(r.profile)]
        move = old - new_rank
        movement = f"▲ {move}" if move > 0 else (f"▼ {abs(move)}" if move < 0 else "—")
        if not why:
            why = ["balanced across all factors — position unchanged by the counselor lens"]
        entries.append(RerankEntry(
            name=r.profile.name, old_rank=old, new_rank=new_rank,
            movement=movement, reason="; ".join(why[:3]).capitalize()))
    return entries
