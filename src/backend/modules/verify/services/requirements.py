"""University-specific document requirements.

User design (22 Dec 2026): when a student selects a university, the system
already knows that university's applying pattern/system and exactly which
documents it will ask for. Verify shows ONLY those documents first, so by
apply time every required document is already uploaded and verified.

Profiles are keyed by (application system/country, degree level), with
course-category and home-country conditionals (portfolio for creative
courses, APS for Indian applicants to Germany, GRE/GMAT where the
Discovery record says so). This is a planning checklist, not a guarantee:
the university's official portal remains the final authority, and every
response says so.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

# doc_type -> (label, spec, apply_doc_type)
# apply_doc_type is the canonical type the Apply checklist uses, so a
# verified document here carries straight into Apply (aliases in
# apply/integrations/live.py: high_school_transcript->transcript,
# recommendation_letter->lor, english_proficiency->test_ielts).
DOC_CATALOGUE: Dict[str, Dict[str, str]] = {
    "tenth_marksheet": {"label": "10th Grade Marksheet", "spec": "Board marksheet, colour scan, all pages", "apply_doc_type": "tenth_marksheet"},
    "twelfth_marksheet": {"label": "12th Grade Marksheet", "spec": "Board marksheet, colour scan, all pages", "apply_doc_type": "twelfth_marksheet"},
    "high_school_transcript": {"label": "High School Transcript", "spec": "Official transcript with grades for every year, school stamp/seal", "apply_doc_type": "transcript"},
    "bachelor_transcript": {"label": "Bachelor's Transcript", "spec": "Official transcript, every semester, with grading scale", "apply_doc_type": "transcript"},
    "master_transcript": {"label": "Master's Transcript", "spec": "Official transcript, every semester, with grading scale", "apply_doc_type": "transcript"},
    "degree_certificate": {"label": "Degree Certificate", "spec": "Final degree certificate or provisional certificate if degree pending", "apply_doc_type": "degree_certificate"},
    "passport": {"label": "Passport", "spec": "Bio-data page, valid at least 6 months beyond course start", "apply_doc_type": "passport"},
    "english_proficiency": {"label": "English Proficiency Score (IELTS/TOEFL/PTE)", "spec": "Official score report, less than 2 years old", "apply_doc_type": "test_ielts"},
    "sop": {"label": "Statement of Purpose", "spec": "Within the university word limit, PDF", "apply_doc_type": "sop"},
    "personal_statement": {"label": "Personal Statement", "spec": "UCAS format: 4,000 characters max, one statement for all choices", "apply_doc_type": "sop"},
    "recommendation_letter": {"label": "Letter of Recommendation", "spec": "On institution letterhead, signed, with recommender contact", "apply_doc_type": "lor"},
    "cv": {"label": "CV / Resume", "spec": "1-2 pages, education + experience + skills, PDF", "apply_doc_type": "cv"},
    "financial_proof": {"label": "Financial Proof / Bank Statement", "spec": "Bank statement or sponsor letter covering first-year tuition + living", "apply_doc_type": "financial_proof"},
    "portfolio": {"label": "Portfolio", "spec": "Creative work samples in the format the course page specifies", "apply_doc_type": "portfolio"},
    "research_proposal": {"label": "Research Proposal", "spec": "Research question, method, supervisor fit, references", "apply_doc_type": "research_proposal"},
    "aps_certificate": {"label": "APS Certificate", "spec": "APS India certificate - mandatory for Indian applicants to Germany", "apply_doc_type": "aps_certificate"},
    "gre_gmat_score": {"label": "GRE / GMAT Score Report", "spec": "Official score report, less than 5 years old", "apply_doc_type": "gre_gmat_score"},
    "german_language_certificate": {"label": "German Language Certificate", "spec": "TestDaF/DSH/goethe certificate if the course is German-taught", "apply_doc_type": "german_language_certificate"},
    "id_proof": {"label": "Government ID Proof", "spec": "Aadhaar/passport/driving licence, colour scan", "apply_doc_type": "id_proof"},
    "transfer_certificate": {"label": "Transfer Certificate", "spec": "Issued by last school/college attended", "apply_doc_type": "transfer_certificate"},
    "blocked_account": {"label": "Blocked Account (Sperrkonto) Proof", "spec": "EUR 11,904 for the first year (EUR 992/month), figure dated December 2026; confirm the current amount before opening", "apply_doc_type": "financial_proof"},
    "work_experience": {"label": "Work Experience Evidence", "spec": "Employer letters/CV showing role, dates and responsibilities; most MBAs expect 2+ years", "apply_doc_type": "cv"},
}

SYSTEMS: Dict[str, Dict[str, str]] = {
    "USA": {"system": "Direct university portal / Common App", "note": "Each university has its own portal; transcripts often sent directly by your school, LORs submitted by recommenders online."},
    "United Kingdom": {"system": "UCAS (Bachelor's) / direct portal (Master's+)", "note": "Bachelor's: one UCAS application covers up to 5 choices. Master's and above apply direct to each university - UCAS does not apply."},
    "Germany": {"system": "uni-assist / direct university portal", "note": "Many universities route international applications through uni-assist; APS certificate is mandatory for Indian applicants."},
    "Canada": {"system": "Direct university portal / OUAC (Ontario Bachelor's)", "note": "Financial proof matters early for admission and the study permit. The old SDS route ended in November 2024 - check current IRCC study-permit rules."},
    "Australia": {"system": "Direct university portal / agent-assisted", "note": "Genuine Student (GS) statement and financial capacity evidence are central."},
    "Netherlands": {"system": "Studielink + university portal", "note": "Register in Studielink first, then upload documents in the university portal."},
    "France": {"system": "Campus France / direct portal", "note": "Campus France procedure applies to many programmes; documents may need certified translation."},
    "Ireland": {"system": "CAO (Bachelor's) / direct portal (Master's+)", "note": "CAO for undergraduate entry; postgraduate applications go direct to the university."},
    "New Zealand": {"system": "Direct university portal", "note": "Certified copies of academic documents are commonly required."},
    "Singapore": {"system": "Direct university portal", "note": "Highly competitive; test scores and transcripts carry heavy weight."},
    "India": {"system": "Direct institute portal", "note": "DigiLocker-issued marksheets are accepted by most institutes."},
}
_COUNTRY_ALIASES = {"United States": "USA", "US": "USA", "UK": "United Kingdom", "Great Britain": "United Kingdom"}

_CREATIVE = ("fine art", "visual art", "design", "architecture", "fashion", "music", "film", "media production", "fine arts")

#: Requirement profiles are versioned per intake cycle; bump when a
#: portal/system changes its rules so old checklists stay explainable.
PROFILE_VERSION = "2026-27.1"

#: Document compliance pre-check defaults (portal upload rules).
COMPLIANCE = {"formats": ["pdf", "jpg", "png"], "max_mb": 10,
              "colour_scan": True, "certified_translation_if_not_english": True}


def _doc(doc_type: str, required: bool = True, count: int = 1, why: str = "") -> Dict[str, Any]:
    meta = DOC_CATALOGUE[doc_type]
    return {"doc_type": doc_type, "label": meta["label"], "spec": meta["spec"],
            "apply_doc_type": meta["apply_doc_type"], "required": required,
            "count": count, "why": why, "compliance": dict(COMPLIANCE),
            # Confidence-based asks: system-pattern rules are high
            # confidence; never presented as a university guarantee.
            "confidence": "high" if required else "medium",
            "source": "country/system applying pattern"}


def _degree_key(degree_level: str) -> str:
    d = (degree_level or "").strip().lower()
    if d.startswith("bach") or d in ("bachelor", "undergraduate", "ug"):
        return "Bachelor's"
    if d.startswith("phd") or d.startswith("doctor"):
        return "PhD"
    return "Master's"


def requirements_for(country: str, degree_level: str,
                     course_category: str = "", course_name: str = "",
                     home_country: str = "", gre_gmat_note: str = "") -> Dict[str, Any]:
    """Required-document profile for one university selection."""
    country = _COUNTRY_ALIASES.get((country or "").strip(), (country or "").strip())
    degree = _degree_key(degree_level)
    system = SYSTEMS.get(country, {"system": "Direct university portal",
                                    "note": "Confirm the exact list on the official course page."})
    docs: List[Dict[str, Any]] = []

    # Academic record by degree level - a Bachelor's applicant is never
    # asked for a bachelor transcript (that made VERIFIED unreachable).
    if degree == "Bachelor's":
        docs += [_doc("tenth_marksheet", why="Secondary school record"),
                 _doc("twelfth_marksheet", why="Qualifying examination for Bachelor's entry")]
        if country in ("USA", "Canada"):
            docs.append(_doc("high_school_transcript", why="US/Canada portals ask for the full high-school transcript"))
    elif degree == "Master's":
        docs += [_doc("bachelor_transcript", why="Qualifying degree transcript"),
                 _doc("degree_certificate", why="Proof the Bachelor's degree was awarded")]
    else:  # PhD
        docs += [_doc("bachelor_transcript"), _doc("master_transcript", why="Qualifying degree transcript"),
                 _doc("degree_certificate"), _doc("research_proposal", why="Core of a PhD application")]

    docs.append(_doc("passport", required=country != "India",
                     why="Identity + visa" if country != "India" else "Optional for domestic admission"))
    if country == "India":
        docs.append(_doc("id_proof"),)
        docs.append(_doc("transfer_certificate", required=False))

    if country != "India":
        docs.append(_doc("english_proficiency", why="Language requirement for admission and visa"))

    # Statement: UCAS personal statement vs SOP elsewhere.
    if country == "United Kingdom" and degree == "Bachelor's":
        docs.append(_doc("personal_statement", why="One UCAS statement for all 5 choices"))
    else:
        docs.append(_doc("sop", why="Why this course, why this university"))

    # Recommendations by system/degree.
    if country == "United Kingdom" and degree == "Bachelor's":
        docs.append(_doc("recommendation_letter", count=1, why="One UCAS reference"))
    elif degree == "Bachelor's":
        docs.append(_doc("recommendation_letter", count=2 if country == "USA" else 1,
                         why="Teacher/counsellor recommendations"))
    else:
        docs.append(_doc("recommendation_letter", count=3 if country == "USA" else 2,
                         why="Academic/professional referees"))
        docs.append(_doc("cv", why="Education, experience, projects"))

    # Financial proof where it gates admission/visa early.
    if country in ("USA", "Canada", "Australia", "New Zealand"):
        docs.append(_doc("financial_proof", required=country != "USA",
                         why="First-year funds evidence" + (" (needed for I-20)" if country == "USA" else "")))

    # Country/system conditionals.
    if country == "Germany":
        if (home_country or "").strip().lower() in ("india", "in", ""):
            docs.append(_doc("aps_certificate", why="Mandatory for Indian applicants since Nov 2022"))
        docs.append(_doc("blocked_account",
                         why="Visa-stage funds proof: EUR 11,904/year (December 2026 figure), or scholarship/sponsor declaration"))
        docs.append(_doc("german_language_certificate", required=False,
                         why="Only if the course is German-taught"))
    if "mba" in (course_name or "").lower():
        docs.append(_doc("gre_gmat_score", required=False,
                         why="Many MBAs expect GMAT/GRE or a waiver based on experience - check the course page"))
        docs.append(_doc("work_experience",
                         why="Most MBA programmes expect 2+ years of work experience"))
    if gre_gmat_note and "required" in gre_gmat_note.lower() and "not required" not in gre_gmat_note.lower():
        docs.append(_doc("gre_gmat_score", why=f"Discovery record: {gre_gmat_note}"))
    elif country == "USA" and degree in ("Master's", "PhD"):
        docs.append(_doc("gre_gmat_score", required=False,
                         why="Many US programmes are now test-optional - check the course page"))

    cat = f"{course_category} {course_name}".lower()
    if any(k in cat for k in _CREATIVE):
        docs.append(_doc("portfolio", why="Creative courses assess work samples"))

    # De-duplicate, keep first occurrence.
    seen, unique = set(), []
    for d in docs:
        if d["doc_type"] not in seen:
            seen.add(d["doc_type"]); unique.append(d)

    system_note = system["note"]
    if country == "United Kingdom" and degree != "Bachelor's":
        system_note = ("Master's and above apply direct to each university "
                       "portal. UCAS (5 choices, one statement) is for "
                       "Bachelor's applications only.")
    return {
        "checklist_label": "Country-pattern planning checklist",
        "profile_version": PROFILE_VERSION,
        "source": "UniQ requirement profiles (country/system/degree patterns)",
        "updated_at": "2026-12-22",
        # Composable rule layers: base degree rules + portal/country system
        # + course/home-country conditionals (university overrides later).
        "rule_layers": [f"degree:{degree}", f"system:{system['system']}",
                        f"country:{country or 'Unknown'}"],
        "country": country or "Unknown",
        "degree_level": degree,
        "application_system": system["system"],
        "system_note": system_note,
        "documents": unique,
        "required_documents": [d for d in unique if d["required"]],
        "optional_documents": [d for d in unique if not d["required"]],
        "disclaimer": "Country-pattern planning checklist, not an exact list for this university. The official course page is the final authority.",
    }


def requirements_for_university_key(key: str, home_country: str = "") -> Optional[Dict[str, Any]]:
    """Resolve a Discovery key (name|||degree|||course) to its profile."""
    try:
        from src.backend.core.models import get_universities_by_keys
    except Exception:
        return None
    matches = get_universities_by_keys([key])
    if not matches:
        return None
    u = matches[0]
    profile = requirements_for(u.country, u.degree_level, u.course_category,
                               u.course_name, home_country, u.gre_gmat_note)
    profile.update({"university_name": u.name, "course_name": u.course_name,
                    "city": u.city, "official_url": u.official_url,
                    "deadlines": u.deadlines})
    return profile
