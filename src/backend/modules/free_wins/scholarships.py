"""Scholarship matching over a small curated catalogue.

Honesty rules (same spirit as the rest of UniQ):
  * Only real, well-known schemes with an official source URL.
  * No invented amounts or deadlines -- both change every cycle, so the
    payload points at the official page instead of guessing.
  * ``indicative_min_gpa_percent`` is UniQ's rough competitiveness guide,
    NOT an official cutoff, and is labelled as such everywhere it shows.
  * ``home_countries=None`` means "eligibility depends on a country list
    on the official page -- check yours"; it is never silently assumed.
  * A match score means "worth checking", never "you will get this".
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .profile import gpa_percent, normalize_profile

LAST_REVIEWED = "2026-12-22"
SOURCE_NOTE = (
    "Curated by UniQ from official scheme pages (source_url per item), "
    f"last reviewed {LAST_REVIEWED}. Amounts, deadlines and eligible-"
    "country lists change every cycle and are deliberately not copied "
    "here -- verify on the official page before applying. GPA figures "
    "are indicative competitiveness guides, not official cutoffs. A high "
    "match score means worth checking, not an award prediction.")

# destination country aliases -> canonical (matches core.database names)
_COUNTRY = {
    "uk": "United Kingdom", "u.k.": "United Kingdom",
    "britain": "United Kingdom", "england": "United Kingdom",
    "us": "USA", "u.s.": "USA", "united states": "USA",
    "united states of america": "USA", "america": "USA",
    "holland": "Netherlands", "deutschland": "Germany",
    "nz": "New Zealand",
}
_DEGREE = {
    "bachelor's": "Bachelor's", "bachelors": "Bachelor's",
    "bachelor": "Bachelor's", "undergraduate": "Bachelor's",
    "ug": "Bachelor's", "bs": "Bachelor's", "bsc": "Bachelor's",
    "master's": "Master's", "masters": "Master's", "master": "Master's",
    "ms": "Master's", "msc": "Master's", "graduate": "Master's",
    "pg": "Master's", "postgraduate": "Master's", "mba": "Master's",
    "phd": "PhD", "ph.d": "PhD", "doctorate": "PhD", "doctoral": "PhD",
}


def _country(name: Any) -> str:
    text = str(name or "").strip()
    return _COUNTRY.get(text.lower(), text)


def _degree(name: Any) -> str:
    text = str(name or "").strip()
    return _DEGREE.get(text.lower(), text)


def _s(name, provider, countries, degrees, basis, url, note,
       gpa=None, home=None, fields=None, competitiveness="high"):
    return {
        "name": name, "provider": provider,
        "destination_countries": countries, "degree_levels": degrees,
        "basis": basis,  # merit | need | merit_and_need
        "indicative_min_gpa_percent": gpa,
        "home_countries": home,  # None = check official country list
        "fields_of_study": fields,  # None = any field
        "competitiveness": competitiveness,
        "source_url": url, "note": note,
        "last_reviewed": LAST_REVIEWED,
    }


SCHOLARSHIPS: List[Dict[str, Any]] = [
    _s("Chevening Scholarship", "UK Government (FCDO)",
       ["United Kingdom"], ["Master's"], "merit_and_need",
       "https://www.chevening.org/scholarships/",
       "Fully funded one-year master's; leadership + work experience "
       "matter as much as grades. Eligible-country list on official page.",
       gpa=70),
    _s("Commonwealth Shared Scholarships", "Commonwealth Scholarship Commission (UK)",
       ["United Kingdom"], ["Master's"], "need",
       "https://cscuk.fcdo.gov.uk/scholarships/commonwealth-shared-scholarships/",
       "For students from eligible Commonwealth countries who could not "
       "otherwise afford UK study; specific courses only.",
       gpa=65),
    _s("GREAT Scholarships", "British Council / UK universities",
       ["United Kingdom"], ["Master's"], "merit",
       "https://study-uk.britishcouncil.org/scholarships-funding/great-scholarships",
       "Partial tuition awards at participating UK universities; "
       "eligible countries and subjects vary by year.",
       gpa=65, competitiveness="medium"),
    _s("Fulbright Foreign Student Program", "U.S. Department of State",
       ["USA"], ["Master's", "PhD"], "merit",
       "https://foreign.fulbrightonline.org/about/foreign-fulbright",
       "Administered per home country (e.g. USIEF in India) with its own "
       "deadlines and field priorities; check your country's commission.",
       gpa=70),
    _s("Knight-Hennessy Scholars", "Stanford University",
       ["USA"], ["Master's", "PhD"], "merit",
       "https://knight-hennessy.stanford.edu/",
       "Full funding for Stanford graduate programs; must also be "
       "admitted to the Stanford program itself.",
       gpa=85),
    _s("DAAD Scholarships", "German Academic Exchange Service (DAAD)",
       ["Germany"], ["Master's", "PhD"], "merit",
       "https://www.daad.de/en/study-and-research-in-germany/scholarships/",
       "Many schemes (incl. development-related EPOS courses); search "
       "the DAAD database for your country/field combination.",
       gpa=70),
    _s("Deutschlandstipendium", "German federal government + private sponsors",
       ["Germany"], ["Bachelor's", "Master's"], "merit_and_need",
       "https://www.deutschlandstipendium.de/en/",
       "Monthly stipend awarded by the university you enrol at; apply "
       "through the university, not centrally.",
       gpa=75, competitiveness="medium"),
    _s("Erasmus Mundus Joint Masters", "European Union (EACEA)",
       ["Germany", "France", "Netherlands", "Ireland", "any EU consortium country"],
       ["Master's"], "merit",
       "https://www.eacea.ec.europa.eu/scholarships/erasmus-mundus-catalogue_en",
       "Study in 2+ European countries on one joint program; apply to "
       "the program consortium, scholarship considered automatically.",
       gpa=70),
    _s("Eiffel Excellence Scholarship", "French Ministry for Europe and Foreign Affairs",
       ["France"], ["Master's", "PhD"], "merit",
       "https://www.campusfrance.org/en/the-eiffel-excellence-scholarship-program",
       "Nomination is by the French institution, not the student "
       "directly; monthly allowance, tuition usually separate.",
       gpa=75),
    _s("Holland Scholarship", "Dutch Ministry of Education / universities",
       ["Netherlands"], ["Bachelor's", "Master's"], "merit",
       "https://www.studyinnl.org/finances/holland-scholarship",
       "One-off first-year grant for non-EEA students at participating "
       "institutions; not full funding.",
       gpa=65, competitiveness="medium"),
    _s("Government of Ireland International Education Scholarships",
       "Higher Education Authority (Ireland)",
       ["Ireland"], ["Bachelor's", "Master's", "PhD"], "merit",
       "https://hea.ie/policy/internationalisation/government-of-ireland-international-education-scholarships/",
       "One year of study in Ireland; eligible countries announced "
       "per cycle.",
       gpa=70),
    _s("Vanier Canada Graduate Scholarships", "Government of Canada",
       ["Canada"], ["PhD"], "merit",
       "https://vanier.gc.ca/en/home-accueil.html",
       "Doctoral only, nominated by the Canadian institution; research "
       "excellence and leadership weighted heavily.",
       gpa=85),
    _s("Lester B. Pearson International Scholarship", "University of Toronto",
       ["Canada"], ["Bachelor's"], "merit",
       "https://future.utoronto.ca/pearson-scholarship/",
       "Full undergraduate funding at U of T; requires school "
       "nomination.",
       gpa=90),
    _s("Australia Awards Scholarships", "Australian Government (DFAT)",
       ["Australia"], ["Bachelor's", "Master's"], "merit_and_need",
       "https://www.australiaawards.gov.au/",
       "Only for listed partner countries (check yours first -- many "
       "large sending countries are not eligible).",
       gpa=65),
    _s("Destination Australia", "Australian Government (Dept. of Education)",
       ["Australia"], ["Bachelor's", "Master's"], "merit",
       "https://www.education.gov.au/destination-australia",
       "For study at regional Australian campuses; awarded via the "
       "institution.",
       gpa=60, competitiveness="medium"),
    _s("Manaaki New Zealand Scholarships", "New Zealand Government (MFAT)",
       ["New Zealand"], ["Bachelor's", "Master's", "PhD"], "merit_and_need",
       "https://www.nzscholarships.govt.nz/",
       "Only for listed eligible countries; development focus.",
       gpa=65),
    _s("SINGA (Singapore International Graduate Award)",
       "A*STAR / Singapore universities",
       ["Singapore"], ["PhD"], "merit",
       "https://www.a-star.edu.sg/Scholarships/for-graduate-studies/singapore-international-graduate-award-singa",
       "PhD research in science/engineering at Singapore institutions.",
       gpa=75, fields=["science", "engineering", "technology",
                       "computer", "data", "biology", "chemistry",
                       "physics"]),
    _s("MEXT Scholarship", "Government of Japan",
       ["Japan"], ["Bachelor's", "Master's", "PhD"], "merit",
       "https://www.studyinjapan.go.jp/en/smap-stopj-applications-mext.html",
       "Embassy or university recommendation routes; Japan is outside "
       "UniQ's main country list but the scheme is a major free option.",
       gpa=70),
]


def catalogue() -> Dict[str, Any]:
    return {"scholarships": SCHOLARSHIPS, "count": len(SCHOLARSHIPS),
            "source_note": SOURCE_NOTE, "last_reviewed": LAST_REVIEWED}


def match_scholarships(profile_raw: Optional[Dict[str, Any]],
                       limit: int = 10) -> Dict[str, Any]:
    """Rank curated scholarships against the one shared profile.

    Country and degree are hard gates (a UK master's scheme is not a
    match for a Canada bachelor's plan). GPA, need/merit basis, field
    and home-country eligibility shape the score and are explained.
    """
    profile = normalize_profile(profile_raw)
    countries = [_country(c) for c in
                 (profile.get("preferred_countries") or [])]
    degree = _degree(profile.get("degree_level"))
    home = _country(profile.get("home_country"))
    gpa = gpa_percent(profile)
    need = bool(profile.get("financial_need")
                or profile.get("wants_scholarship"))
    field_text = " ".join(str(profile.get(k) or "") for k in
                          ("target_course", "field_of_study")).lower()

    matches = []
    for sch in SCHOLARSHIPS:
        reasons, gaps = [], []
        dest = sch["destination_countries"]
        country_hit = next((c for c in countries
                            if c in dest or
                            (c and any(c.lower() in d.lower()
                                       for d in dest))), None)
        if countries and not country_hit:
            continue  # hard gate: wrong destination
        if degree and degree not in sch["degree_levels"]:
            continue  # hard gate: wrong degree level
        score = 0
        if country_hit:
            score += 30
            reasons.append(f"Destination matches: {country_hit}.")
        else:
            score += 10
            gaps.append("No preferred country on profile; destination "
                        "fit unconfirmed.")
        if degree:
            score += 25
            reasons.append(f"Open to {degree} applicants.")
        else:
            score += 8
            gaps.append("Degree level not on profile; eligibility "
                        "unconfirmed.")
        # GPA fit vs the indicative guide (never an official cutoff).
        guide = sch["indicative_min_gpa_percent"]
        if gpa is None:
            score += 6
            gaps.append("No academic score on profile; GPA fit unknown.")
        elif guide is None or gpa >= guide + 10:
            score += 20
            reasons.append(f"Your ~{gpa:g}% is comfortably above the "
                           f"indicative ~{guide}% guide.")
        elif gpa >= guide:
            score += 15
            reasons.append(f"Your ~{gpa:g}% meets the indicative "
                           f"~{guide}% guide.")
        elif gpa >= guide - 10:
            score += 7
            gaps.append(f"Your ~{gpa:g}% is below the indicative "
                        f"~{guide}% guide (not an official cutoff).")
        else:
            gaps.append(f"Your ~{gpa:g}% is well below the indicative "
                        f"~{guide}% guide; long shot.")
        # Need / merit alignment.
        if sch["basis"] == "need" and need:
            score += 15
            reasons.append("Need-based scheme and you flagged funding "
                           "need.")
        elif sch["basis"] == "merit_and_need":
            score += 12
            reasons.append("Considers both merit and financial need.")
        elif sch["basis"] == "merit":
            score += 10
            reasons.append("Merit-based; grades/achievements decide.")
        else:
            score += 4
            gaps.append("Need-based scheme; you have not flagged "
                        "financial need.")
        # Field restriction.
        fields = sch["fields_of_study"]
        if not fields:
            score += 10
        elif field_text and any(f in field_text for f in fields):
            score += 10
            reasons.append("Your field is within the scheme's scope.")
        else:
            score += 2
            gaps.append("Field-restricted scheme; your course may be "
                        "out of scope (" + ", ".join(fields[:4]) + "...).")
        # Home-country eligibility honesty.
        if sch["home_countries"] is None:
            gaps.append("Home-country eligibility depends on the "
                        "official country list -- check "
                        + (home or "your country") + " before applying.")
        elif home and home not in sch["home_countries"]:
            continue
        matches.append({**sch, "match_score": min(score, 100),
                        "reasons": reasons, "gaps": gaps})
    matches.sort(key=lambda m: -m["match_score"])
    return {
        "matches": matches[:max(1, limit)],
        "total_considered": len(SCHOLARSHIPS),
        "profile_used": {"countries": countries, "degree_level": degree,
                         "home_country": home, "gpa_percent": gpa,
                         "financial_need": need},
        "source_note": SOURCE_NOTE,
        "last_reviewed": LAST_REVIEWED,
    }
