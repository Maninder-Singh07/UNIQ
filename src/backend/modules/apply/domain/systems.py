"""Per-country / per-system application requirement profiles (Applying Agent v2).

Why this exists: every university system asks for different things.
UCAS (UK) wants ONE 4,000-character personal statement + ONE reference for
up to 5 choices; Common App (US) wants a 250-650 word essay, activities
list, counsellor + teacher recommendations and per-college supplements;
uni-assist (Germany) wants certified/translated documents, APS certificate
for Indian qualifications, PDF <=10 MB, and 4-6 weeks of document checking
before the university even sees the file; Canada/Australia are direct-to-
institution with financial proof (GIC / 12-month funds) at visa stage.

This module is deterministic data + pure functions (no LLM, offline):
  * SYSTEM_PROFILES      - requirement profile per application system
  * resolve_system()     - country (+ degree) -> system profile
  * map_fields()         - student profile -> portal-ready field values
                           (date formats differ per country!)
  * check_documents()    - document specification checker (format/size/pages)
  * deadline_info()      - parse deadline, countdown, submit-by date
                           (deadline minus system lead time)
  * build_packet()       - copy-ready application packet (dict + markdown)

Hard rules unchanged: UniQ never submits, never handles portal
credentials/OTP/payment. The packet is for the student to paste/upload
into the official portal themselves. Figures (fees, fund amounts) are
typical values for guidance only - always confirm on the official portal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from datetime import date, datetime, timedelta
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PortalField:
    canonical: str          # key in StudentProfile.as_field_lookup()
    portal_label: str       # what the portal calls it
    format_hint: str = ""
    required: bool = True
    guidance: str = ""


@dataclass(frozen=True)
class DocSpec:
    doc_type: str
    label: str
    formats: tuple = ("pdf",)
    max_mb: float = 10.0
    max_pages: Optional[int] = None
    mandatory: bool = True
    stage: str = "application"   # application | visa (visa never blocks packet)
    notes: str = ""


@dataclass(frozen=True)
class SystemProfile:
    key: str
    name: str
    countries: tuple
    portal_name: str
    portal_url: str
    max_choices: Optional[int]
    fee_note: str
    essay_label: str
    essay_limit: str               # human readable
    essay_max_words: Optional[int] = None
    essay_max_chars: Optional[int] = None
    references: str = ""
    tests: str = ""
    financial: str = ""
    typical_deadlines: str = ""
    lead_time_weeks: int = 2       # submit this early (document checking etc.)
    fields: tuple = ()
    documents: tuple = ()
    quirks: tuple = ()
    # Requirement Knowledge Graph versioning: profiles are versioned per
    # intake so last year's rules never silently apply to this year's cycle.
    version: str = "2027-intake-v1"
    effective_intake: str = "2027"
    # RequirementSet provenance: where rules came from + when last verified.
    # portal_url doubles as source; verified_at is the research date.
    source_url: str = ""
    verified_at: str = "2026-12-22"


def _f(canonical, label, fmt="", guidance=""):
    return PortalField(canonical, label, fmt, True, guidance)


_COMMON_FIELDS = (
    _f("full_name", "Full legal name", "Exactly as on passport"),
    _f("email", "Email address", "Checked daily - decisions land here"),
    _f("phone", "Phone", "With country code, e.g. +91 ..."),
    _f("date_of_birth", "Date of birth"),
    _f("nationality", "Nationality / citizenship"),
    _f("address", "Home / permanent address", "With PIN/ZIP code"),
    _f("highest_qualification", "Highest qualification"),
    _f("gpa", "Overall GPA / percentage", "As printed on marksheet"),
)

_PDF10 = ("pdf",)

SYSTEM_PROFILES: dict[str, SystemProfile] = {}


def _add(p: SystemProfile) -> None:
    SYSTEM_PROFILES[p.key] = p


_add(SystemProfile(
    key="us_common_app", name="United States - Common App / direct",
    countries=("USA", "United States"),
    portal_name="Common App (or college's own portal)",
    portal_url="https://www.commonapp.org/",
    max_choices=20,
    fee_note="Per-college application fee (often $50-90); fee waivers exist, ask each college.",
    essay_label="Personal essay", essay_limit="250-650 words",
    essay_max_words=650,
    references="Counsellor recommendation + 1-2 teacher recommendations, sent by the school through the portal - you invite them, you never upload these yourself.",
    tests="SAT/ACT optional at many colleges, required at some; TOEFL/IELTS/Duolingo for English. Scores are sent officially by the testing agency, not uploaded.",
    financial="Proof of funds for 1 year (tuition + living) is needed for the I-20 / F-1 visa stage, after admission.",
    typical_deadlines="Early Action/Decision Nov 1-15; Regular Decision Jan 1-15 (per college).",
    lead_time_weeks=3,
    fields=_COMMON_FIELDS + (
        _f("first_name", "First (given) name"),
        _f("last_name", "Last (family) name"),
        PortalField("activities", "Activities list (up to 10)", "Role, hours/week, weeks/year", False,
                    "Common App format: position + organisation, max 150 chars description."),
        PortalField("honours", "Honours (up to 5)", "", False),
    ),
    documents=(
        DocSpec("transcript", "School transcript", _PDF10, 10, None, True, "application",
                "Sent by your school/counsellor through the portal, not uploaded by you at most colleges."),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Personal essay (250-650 words)", ("pdf", "docx", "txt"), 5, 2),
        DocSpec("lor", "Teacher recommendation(s)", _PDF10, 10, None, True, "application",
                "Recommender submits directly via portal invite link."),
        DocSpec("test_ielts", "English test score (TOEFL/IELTS/Duolingo)", _PDF10, 10, None, True,
                "application", "Official score send from testing agency; upload is only a copy."),
        DocSpec("financial_proof", "Proof of funds (1 year)", _PDF10, 10, None, True, "visa",
                "Bank statement / loan sanction for I-20 + F-1 visa, after admission."),
    ),
    quirks=(
        "Each college adds its own supplemental questions/essays on top of the main essay.",
        "Date format on US portals is MM/DD/YYYY.",
        "Activities/honours are structured lists, not a CV upload.",
    ),
))

_add(SystemProfile(
    key="uk_ucas", name="United Kingdom - UCAS (undergraduate) / direct (postgraduate)",
    countries=("United Kingdom", "UK"),
    portal_name="UCAS Hub (UG) / university portal (PG)",
    portal_url="https://www.ucas.com/",
    max_choices=5,
    fee_note="One UCAS fee covers up to 5 choices (GBP 34.50 for 2027 entry). PG direct applications may charge per university.",
    essay_label="Personal statement", essay_limit="4,000 characters total (3 set questions from 2026 entry)",
    essay_max_chars=4000,
    references="Exactly ONE reference (teacher/adviser, not family/friend), submitted through UCAS. PG direct usually asks 1-2 references.",
    tests="IELTS/PTE/TOEFL for English; some courses need UCAT/LNAT/ESAT etc. Predicted grades are entered by your school.",
    financial="Visa stage: tuition + living costs held 28 days (London higher than outside London), CAS issued by university after offer + deposit.",
    typical_deadlines="15 Oct (Oxford/Cambridge, medicine/dentistry/vet); mid-Jan equal consideration for most UG; PG deadlines per university.",
    lead_time_weeks=3,
    fields=_COMMON_FIELDS + (
        PortalField("predicted_grades", "Predicted grades", "Entered/confirmed by school", False),
        PortalField("qualifications_history", "Full qualifications history", "Every qualification since secondary school, incl. pending", True,
                    "UCAS requires ALL qualifications, even failed/pending ones."),
    ),
    documents=(
        DocSpec("transcript", "Transcripts / certificates", _PDF10, 10, None, True, "application",
                "UG via UCAS: grades entered in form; certificates usually checked after offer. PG: upload now."),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Personal statement (max 4,000 characters)", ("txt",), 1, 1, True, "application",
                "Typed/pasted into UCAS - no formatting, no separate file. One statement for all 5 choices."),
        DocSpec("lor", "Reference (one)", ("txt",), 1, 1, True, "application",
                "Referee submits through UCAS; you cannot upload it yourself."),
        DocSpec("test_ielts", "English test (IELTS/PTE/TOEFL)", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds (28-day rule)", _PDF10, 10, None, True, "visa",
                "For Student visa after CAS; funds held 28 consecutive days."),
    ),
    quirks=(
        "One personal statement must fit all 5 choices - do not name a single university in it.",
        "Date format on UK portals is DD/MM/YYYY.",
        "No more than 4 choices in medicine/dentistry/vet; Oxford and Cambridge cannot both be chosen.",
    ),
))

_add(SystemProfile(
    key="de_uni_assist", name="Germany - uni-assist / direct",
    countries=("Germany",),
    portal_name="uni-assist My assist (many universities) or university portal (direct)",
    portal_url="https://www.uni-assist.de/",
    max_choices=None,
    fee_note="uni-assist handling fee about EUR 75 first course + EUR 30 each additional, per semester. Public tuition usually zero/low.",
    essay_label="Motivation letter", essay_limit="Usually 1-2 pages, tailored per university/course",
    essay_max_words=1000,
    references="Usually not required for Bachelor; Master may ask 1-2 academic references.",
    tests="English-taught: IELTS ~6.0-7.0 / TOEFL 80-95. German-taught: TestDaF/DSH. Some courses use TestAS.",
    financial="Visa stage: blocked account (Sperrkonto) EUR 11,904 for first year (EUR 992/month, December 2026 figure), or scholarship/sponsor declaration.",
    typical_deadlines="Winter semester often 15 July; summer semester often 15 Jan - but each university/course sets its own.",
    lead_time_weeks=8,
    fields=_COMMON_FIELDS + (
        PortalField("aps_certificate", "APS certificate number", "", True,
                    "Indian qualifications almost always need APS verification BEFORE admission; start 2-4 months early."),
        PortalField("cv_gapless", "CV with no gaps", "Month/year for every period since school", True,
                    "uni-assist/universities may ask a signed, dated, gapless CV."),
    ),
    documents=(
        DocSpec("transcript", "School-leaving certificate + transcripts (certified)", _PDF10, 10, None, True,
                "application", "Official copies with signature/stamp; sworn translation if not English/German. PDF max 10 MB each."),
        DocSpec("twelfth_marksheet", "Class 12 certificate + marksheet", _PDF10, 10),
        DocSpec("aps_certificate", "APS certificate", _PDF10, 10, None, True, "application",
                "Mandatory for most Indian qualifications; semester-wise marksheets needed for degree holders."),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Motivation letter (name university + course at top)", _PDF10, 10, 2),
        DocSpec("cv", "Signed, dated CV (no gaps)", _PDF10, 10, 3),
        DocSpec("test_ielts", "Language certificate (IELTS/TOEFL or TestDaF/DSH)", _PDF10, 10),
        DocSpec("financial_proof", "Blocked account confirmation", _PDF10, 10, None, True, "visa",
                "EUR 11,904 first year (December 2026 figure); needed for national student visa, after admission."),
    ),
    quirks=(
        "uni-assist checks documents 4-6 weeks BEFORE the university sees them - submit 8 weeks before deadline.",
        "Motivation letter must name the exact university and course at the top so it can be matched.",
        "Uncertified or unofficially translated documents are rejected without review.",
        "Date format on German portals is DD.MM.YYYY.",
    ),
))

_add(SystemProfile(
    key="ca_direct", name="Canada - direct / OUAC (Ontario)",
    countries=("Canada",),
    portal_name="University portal / OUAC / ontariocolleges.ca",
    portal_url="https://www.ouac.on.ca/",
    max_choices=None,
    fee_note="Per-university application fee; OUAC charges base fee + per-choice fees.",
    essay_label="Statement of Purpose / supplementary application", essay_limit="Varies; often short-answer supplements per university",
    essay_max_words=1000,
    references="Often optional for Bachelor; Master usually 2 academic references via portal invite.",
    tests="IELTS 6.0-6.5 typical; the old SDS route ended in November 2024, so check current IRCC rules. Some programs ask SAT - check program page.",
    financial="Study permit: first-year tuition + living costs (about CAD 23,448 from Sep 2026 for one applicant) + travel; GIC is one accepted proof. LOA from a DLI + PAL/TAL where required.",
    typical_deadlines="Fall intake often Jan-Mar; supplements may close earlier than the main application.",
    lead_time_weeks=4,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Transcripts (all years)", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Statement of Purpose / study plan", _PDF10, 10, 2),
        DocSpec("lor", "Reference(s) if program asks", _PDF10, 10, None, False),
        DocSpec("test_ielts", "English test (IELTS/PTE/TOEFL)", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds / GIC", _PDF10, 10, None, True, "visa",
                "For study permit after LOA; GIC + tuition proof is the cleanest route."),
    ),
    quirks=(
        "No single national portal - route depends on province/institution.",
        "Supplementary applications (essays/video interviews) often have earlier deadlines than the main form.",
        "Study permit needs LOA from a Designated Learning Institution (DLI).",
    ),
))

_add(SystemProfile(
    key="au_direct", name="Australia - direct to institution",
    countries=("Australia",),
    portal_name="University portal (direct) / agent portal",
    portal_url="https://www.studyaustralia.gov.au/",
    max_choices=None,
    fee_note="Application fee varies; many universities waive it for direct international applications - check.",
    essay_label="Genuine Student (GS) statement", essay_limit="Structured answers in visa form; SOP for admission varies",
    essay_max_words=1000,
    references="Usually not required for Bachelor/coursework Master; research degrees ask academic referees.",
    tests="IELTS 6.0-6.5 typical (PTE/TOEFL accepted); evidence level by country decides how much proof is asked.",
    financial="Visa stage: 12 months living costs (about AUD 29,710) + tuition + travel, OSHC health cover, CoE from CRICOS course.",
    typical_deadlines="Semester 1 (Feb) often Oct-Dec; Semester 2 (Jul) often Apr-Jun; rolling at many universities.",
    lead_time_weeks=4,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Transcripts + completion certificates", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Statement of Purpose / GS answers", _PDF10, 10, 2),
        DocSpec("test_ielts", "English test (IELTS/PTE/TOEFL)", _PDF10, 10),
        DocSpec("financial_proof", "Financial evidence (12 months) + OSHC", _PDF10, 10, None, True, "visa",
                "Needed for Subclass 500 visa after CoE; source of funds is checked closely."),
    ),
    quirks=(
        "Genuine Student requirement replaced GTE (Mar 2024) - answers must show real study intent and course progression.",
        "CoE (Confirmation of Enrolment) comes only after offer acceptance + deposit + OSHC.",
    ),
))

_add(SystemProfile(
    key="nl_studielink", name="Netherlands - Studielink + university portal",
    countries=("Netherlands",),
    portal_name="Studielink, then university portal (MyInfo/Osiris)",
    portal_url="https://www.studielink.nl/",
    max_choices=4,
    fee_note="Studielink free; some programs charge handling fee. Numerus fixus programs: max 2 applications, deadline 15 Jan.",
    essay_label="Motivation letter", essay_limit="500-1,000 words, per university",
    essay_max_words=1000,
    references="Sometimes 1-2, program dependent.",
    tests="IELTS 6.0-6.5 typical; numerus fixus may add selection tests.",
    financial="Visa/residence: proof of funds about EUR 13,000/year via university (they apply for MVV/residence for you).",
    typical_deadlines="1 Apr for many Bachelor; 15 Jan numerus fixus; Master often 1 Apr-1 May.",
    lead_time_weeks=4,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Diploma + transcript (official translation if needed)", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Motivation letter", _PDF10, 10, 2),
        DocSpec("cv", "CV", _PDF10, 10, 3, False),
        DocSpec("test_ielts", "English test (IELTS/TOEFL)", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds (via university)", _PDF10, 10, None, True, "visa"),
    ),
    quirks=("Two-step: Studielink registration first, documents in the university's own portal after.",
            "Numerus fixus = fixed-seat selection programs with early deadline."),
))

_add(SystemProfile(
    key="ie_direct", name="Ireland - CAO (EU) / direct (non-EU)",
    countries=("Ireland",),
    portal_name="University portal (non-EU direct); CAO mainly for EU/Irish applicants",
    portal_url="https://www.cao.ie/",
    max_choices=None,
    fee_note="Per-university fee for direct applications.",
    essay_label="Personal statement / SOP", essay_limit="Varies by university",
    essay_max_words=1000,
    references="Master: usually 2 academic references.",
    tests="IELTS 6.0-6.5 typical.",
    financial="Visa: tuition paid/proof + living funds (about EUR 10,000) shown with 6-month history.",
    typical_deadlines="Fall intake often Jan-May, rolling at many institutions.",
    lead_time_weeks=4,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Transcripts + certificates", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Personal statement / SOP", _PDF10, 10, 2),
        DocSpec("lor", "Reference(s) for Master", _PDF10, 10, None, False),
        DocSpec("test_ielts", "English test (IELTS/PTE/TOEFL)", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds", _PDF10, 10, None, True, "visa"),
    ),
    quirks=("Non-EU students normally apply directly to the university, not through CAO.",),
))

_add(SystemProfile(
    key="nz_direct", name="New Zealand - direct to institution",
    countries=("New Zealand",),
    portal_name="University portal (direct)",
    portal_url="https://www.studywithnewzealand.govt.nz/",
    max_choices=None,
    fee_note="Often no application fee for international direct applications.",
    essay_label="Statement of Purpose", essay_limit="Varies; often 500-1,000 words",
    essay_max_words=1000,
    references="Master/research: academic referees.",
    tests="IELTS 6.0-6.5 typical (PTE/TOEFL accepted).",
    financial="Visa: living costs about NZD 20,000/year + tuition; Offer of Place needed first.",
    typical_deadlines="Semester 1 (Feb) often Nov-Dec; Semester 2 (Jul) often May.",
    lead_time_weeks=4,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Transcripts + certificates (certified copies)", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Statement of Purpose", _PDF10, 10, 2),
        DocSpec("test_ielts", "English test (IELTS/PTE/TOEFL)", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds", _PDF10, 10, None, True, "visa"),
    ),
    quirks=("Certified copies are commonly required - plain scans may be rejected.",),
))

_add(SystemProfile(
    key="sg_direct", name="Singapore - direct to university",
    countries=("Singapore",),
    portal_name="University portal (direct, e.g. NUS/NTU/SMU)",
    portal_url="https://www.nus.edu.sg/",
    max_choices=None,
    fee_note="Per-university application fee (about SGD 10-50).",
    essay_label="Personal statement / essays", essay_limit="Short essays, strict word limits per question",
    essay_max_words=500,
    references="Referee reports via portal invite for many programs.",
    tests="IELTS/TOEFL; SAT/ACT often expected for Bachelor international applicants.",
    financial="Student Pass via ICA after IPA letter; proof of funds may be asked.",
    typical_deadlines="Bachelor often Nov-Mar; Master rounds vary by program.",
    lead_time_weeks=4,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Transcripts + certificates", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Personal statement / essays", _PDF10, 10, 2),
        DocSpec("lor", "Referee report(s)", _PDF10, 10, None, False),
        DocSpec("test_ielts", "English test (IELTS/TOEFL) + SAT/ACT if asked", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds (if asked)", _PDF10, 10, None, False, "visa"),
    ),
    quirks=("Highly competitive; essays are short with strict limits - every word counts.",),
))

_add(SystemProfile(
    key="fr_campus_france", name="France - Campus France / direct",
    countries=("France",),
    portal_name="Etudes en France (Campus France) for many programs; direct for some Master/Grandes Ecoles",
    portal_url="https://www.campusfrance.org/en",
    max_choices=7,
    fee_note="Campus France procedure fee + per-institution fees vary.",
    essay_label="Motivation letter / projet d'etudes", essay_limit="Usually 1 page, in French or English per program",
    essay_max_words=700,
    references="Master: academic references often asked.",
    tests="English-taught: IELTS/TOEFL. French-taught: DELF/DALF B2-C1.",
    financial="Visa: about EUR 615/month living proof (blocked/attestation) + tuition.",
    typical_deadlines="Etudes en France campaign roughly Oct-Mar for September intake.",
    lead_time_weeks=6,
    fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Diplomas + transcripts (sworn translation if needed)", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Motivation letter / study project", _PDF10, 10, 2),
        DocSpec("cv", "CV", _PDF10, 10, 3, False),
        DocSpec("test_ielts", "Language certificate (IELTS/TOEFL or DELF/DALF)", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds", _PDF10, 10, None, True, "visa"),
    ),
    quirks=("Campus France interview is part of the procedure for many countries, incl. India.",
            "Sworn translations required for documents not in French/English."),
))

GENERIC = SystemProfile(
    key="generic_direct", name="Direct to university (generic)",
    countries=(), portal_name="University's own application portal",
    portal_url="", max_choices=None,
    fee_note="Check the university page for application fee.",
    essay_label="Statement of Purpose", essay_limit="Varies - check program page",
    essay_max_words=1000,
    references="Check program page (often 1-2 academic references).",
    tests="English test (IELTS/TOEFL/PTE) unless exempt.",
    financial="Proof of funds usually needed at visa stage after offer.",
    typical_deadlines="Per university/program - confirm on official page.",
    lead_time_weeks=4, fields=_COMMON_FIELDS,
    documents=(
        DocSpec("transcript", "Transcripts + certificates", _PDF10, 10),
        DocSpec("passport", "Passport bio page", ("pdf", "jpg", "png"), 5),
        DocSpec("sop", "Statement of Purpose", _PDF10, 10, 2),
        DocSpec("lor", "Letter(s) of Recommendation", _PDF10, 10, None, False),
        DocSpec("test_ielts", "English test score report", _PDF10, 10),
        DocSpec("financial_proof", "Proof of funds", _PDF10, 10, None, True, "visa"),
    ),
    quirks=("Always confirm the exact list on the official program page - it overrides this generic profile.",),
)
SYSTEM_PROFILES[GENERIC.key] = GENERIC

_COUNTRY_TO_KEY = {}
for _p in SYSTEM_PROFILES.values():
    for _c in _p.countries:
        _COUNTRY_TO_KEY[_c.lower()] = _p.key


def resolve_system(country: Optional[str]) -> SystemProfile:
    if country:
        key = _COUNTRY_TO_KEY.get(str(country).strip().lower())
        if key:
            return SYSTEM_PROFILES[key]
    return GENERIC


# ---------------------------------------------------------------------------
# Field mapping: profile -> portal-ready values (formats differ per country)
# ---------------------------------------------------------------------------

def _format_dob(raw: Any, system_key: str) -> Optional[str]:
    if not raw:
        return None
    text = str(raw).strip()
    parsed = None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            break
        except ValueError:
            continue
    if parsed is None:
        return text  # unknown format: pass through, guidance warns student
    if system_key == "us_common_app":
        return parsed.strftime("%m/%d/%Y")
    if system_key == "de_uni_assist":
        return parsed.strftime("%d.%m.%Y")
    return parsed.strftime("%d/%m/%Y")


def map_fields(profile, system: SystemProfile) -> list[dict]:
    """Portal-ready field values with per-system formatting + missing flags."""
    lookup = profile.as_field_lookup()
    out = []
    for f in system.fields:
        value = lookup.get(f.canonical)
        if f.canonical == "date_of_birth":
            value = _format_dob(value, system.key)
        out.append({
            "canonical": f.canonical, "portal_label": f.portal_label,
            "source_url": system.source_url or system.portal_url,
            "last_checked": system.verified_at,
            "value": value, "present": value not in (None, ""),
            "required": f.required, "format_hint": f.format_hint,
            "guidance": f.guidance or None,
            "confidence": assess_confidence(f.canonical, value),
        })
    return out


# ---------------------------------------------------------------------------
# Document specification checker
# ---------------------------------------------------------------------------

def check_documents(system: SystemProfile, provided: list[dict], strict_metadata: bool = False) -> list[dict]:
    """Check provided document metadata against this system's specs.

    provided: [{doc_type, filename, size_bytes|size_mb, pages, format}]
    Returns one verdict per required spec + warnings for unknown types.
    """
    by_type: dict[str, dict] = {}
    for d in provided or []:
        if not isinstance(d, dict) or not d.get("doc_type"):
            continue
        key = str(d["doc_type"]).strip().lower()
        # duplicate types: keep the worst (first) entry, never hide a bad file
        by_type.setdefault(key, d)
    verdicts = []
    for spec in system.documents:
        doc = by_type.get(spec.doc_type)
        issues: list[str] = []
        if doc is None:
            verdicts.append({
                "doc_type": spec.doc_type, "label": spec.label,
                "stage": spec.stage, "mandatory": spec.mandatory,
                "status": "missing" if spec.mandatory else "optional_missing",
                "issues": [], "spec": _spec_dict(spec),
                "guidance": spec.notes or None,
                "source_url": system.source_url or system.portal_url,
                "last_checked": system.verified_at,
            })
            continue
        filename = str(doc.get("filename") or "")
        fmt = filename.rsplit(".", 1)[-1].lower() if "." in filename else str(doc.get("format") or "").lower().lstrip(".")
        if not fmt and strict_metadata:
            issues.append("File format unknown - upload a real file so it can be checked.")
        elif fmt and fmt not in spec.formats:
            issues.append(f"Format .{fmt} not accepted here - use {'/'.join(spec.formats).upper()}.")
        try:
            size_mb = doc.get("size_mb")
            if size_mb is None and doc.get("size_bytes") is not None:
                size_mb = float(doc["size_bytes"]) / (1024 * 1024)
            size_mb = float(size_mb) if size_mb is not None else None
        except (TypeError, ValueError):
            size_mb = None; issues.append("File size could not be read.")
        if size_mb is None and strict_metadata:
            issues.append("File size unknown - upload a real file so it can be checked.")
        elif size_mb is not None and size_mb <= 0:
            issues.append("File is empty (0 MB).")
        elif size_mb is not None and size_mb > spec.max_mb:
            issues.append(f"File is {size_mb:.2f} MB - limit is {spec.max_mb:g} MB. Compress the PDF.")
        try:
            pages = int(doc["pages"]) if doc.get("pages") is not None else None
        except (TypeError, ValueError):
            pages = None; issues.append("Page count could not be read.")
        if pages is not None and pages <= 0:
            issues.append("Document has no pages.")
        elif pages is not None and spec.max_pages and pages > spec.max_pages:
            issues.append(f"{pages} pages - this system expects at most {spec.max_pages}.")
        verdicts.append({
            "doc_type": spec.doc_type, "label": spec.label,
            "stage": spec.stage, "mandatory": spec.mandatory,
            "status": "fix_needed" if issues else "ok",
            "issues": issues, "spec": _spec_dict(spec),
            "guidance": spec.notes or None,
            "source_url": system.source_url or system.portal_url,
            "last_checked": system.verified_at,
        })
    known = {s.doc_type for s in system.documents}
    for doc_type in by_type:
        if doc_type not in known:
            verdicts.append({
                "doc_type": doc_type, "label": doc_type.replace("_", " ").title(),
                "stage": "application", "mandatory": False, "status": "not_required_here",
                "issues": [f"{system.portal_name} does not ask for this - do not upload extra documents unless the program page says so."],
                "spec": None, "guidance": None,
            })
    return verdicts


def _spec_dict(spec: DocSpec) -> dict:
    return {"formats": list(spec.formats), "max_mb": spec.max_mb,
            "max_pages": spec.max_pages, "notes": spec.notes or None}


# ---------------------------------------------------------------------------
# Deadline tracker
# ---------------------------------------------------------------------------

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def parse_deadline(raw: Optional[str], today: Optional[date] = None) -> Optional[date]:
    """Best-effort parse: ISO, '15 Jan 2027', 'Jan 15, 2027', '15/01/2027'.
    Range strings like 'Fall: Dec-Mar' return None (guidance shown instead)."""
    if not raw:
        return None
    text = str(raw).strip()
    today = today or date.today()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y",
                "%b %d, %Y", "%B %d, %Y", "%d %b", "%d %B"):
        try:
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        if "%Y" not in fmt:  # no year: next occurrence
            parsed = parsed.replace(year=today.year)
            if parsed < today:
                parsed = parsed.replace(year=today.year + 1)
        return parsed
    low = text.lower()
    candidates: list[date] = []
    def _add(year, month, day):
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            pass
    for m in re.finditer(r"(?<!\d)(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:\s+(\d{4}))?", low):
        day, mon = int(m.group(1)), _MONTHS[m.group(2)]
        if m.group(3):
            _add(int(m.group(3)), mon, day)
        else:
            _add(today.year, mon, day); _add(today.year + 1, mon, day)
    for m in re.finditer(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?!\d)(?:,?\s+(\d{4}))?", low):
        mon, day = _MONTHS[m.group(1)], int(m.group(2))
        if m.group(3):
            _add(int(m.group(3)), mon, day)
        else:
            _add(today.year, mon, day); _add(today.year + 1, mon, day)
    if not candidates:
        return None
    future = sorted(c for c in candidates if c >= today)
    return future[0] if future else max(candidates)


def deadline_info(system: SystemProfile, raw_deadline: Optional[str],
                  today: Optional[date] = None) -> dict:
    today = today or date.today()
    parsed = parse_deadline(raw_deadline, today)
    info = {
        "raw": raw_deadline, "typical": system.typical_deadlines,
        "lead_time_weeks": system.lead_time_weeks,
        "version": system.version, "effective_intake": system.effective_intake,
        "source_url": system.source_url or system.portal_url,
        "verified_at": system.verified_at,
        "date": None, "days_left": None, "submit_by": None,
        "urgency": "unknown",
        "guidance": None,
    }
    if parsed is None:
        info["guidance"] = (
            f"Exact deadline not confirmed - typical for {system.name}: "
            f"{system.typical_deadlines} Confirm on the official program page, "
            f"then submit at least {system.lead_time_weeks} weeks early."
        )
        return info
    days_left = (parsed - today).days
    submit_by = parsed - timedelta(weeks=system.lead_time_weeks)
    info.update({
        "date": parsed.isoformat(), "days_left": days_left,
        "submit_by": submit_by.isoformat(),
    })
    if days_left < 0:
        info["urgency"] = "passed"
        info["guidance"] = "This deadline has passed - check the next intake on the official page."
    elif today >= submit_by:
        info["urgency"] = "urgent"
        info["guidance"] = (
            f"Inside the {system.lead_time_weeks}-week safety window for {system.portal_name} - "
            "finish and submit now; document checking/references take time."
        )
    elif days_left <= 60:
        info["urgency"] = "soon"
        info["guidance"] = f"Submit by {submit_by.isoformat()} to leave {system.lead_time_weeks} weeks for checking."
    else:
        info["urgency"] = "comfortable"
        info["guidance"] = f"Comfortable - aim to submit by {submit_by.isoformat()}."
    return info


# ---------------------------------------------------------------------------
# Essay limit check + application packet export
# ---------------------------------------------------------------------------

def essay_check(system: SystemProfile, text: Optional[str]) -> dict:
    text = (text or "").strip()
    words = len(text.split()) if text else 0
    chars = len(text)
    issues = []
    if not text:
        issues.append(f"{system.essay_label} not written yet ({system.essay_limit}).")
    if system.essay_max_words and words > system.essay_max_words:
        issues.append(f"{words} words - limit is {system.essay_max_words}. Cut {words - system.essay_max_words} words.")
    if system.essay_max_chars and chars > system.essay_max_chars:
        issues.append(f"{chars} characters - limit is {system.essay_max_chars} including spaces. Cut {chars - system.essay_max_chars} characters.")
    return {"label": system.essay_label, "limit": system.essay_limit,
            "words": words, "chars": chars, "ok": not issues, "issues": issues}


def build_packet(record, profile, requirements, documents) -> dict:
    """Copy-ready packet: every answer formatted for THIS portal."""
    country = (requirements.extras or {}).get("country")
    system = compose_system(resolve_system(country), requirements.university_name)
    fields = map_fields(profile, system)
    provided = [{
        "doc_type": d.doc_type, "filename": d.filename,
        "format": (d.filename.rsplit(".", 1)[-1] if d.filename and "." in d.filename else None),
        "size_mb": getattr(d, "size_mb", None),
        "size_bytes": getattr(d, "size_bytes", None),
        "pages": getattr(d, "pages", None),
    } for d in documents]
    doc_verdicts = check_documents(system, provided)
    dl = deadline_info(system, requirements.deadline or record.deadline)
    essay = essay_check(system, profile.sop_text)
    missing = [f["portal_label"] for f in fields if f["required"] and not f["present"]]
    missing += [v["label"] for v in doc_verdicts
                if v["status"] in ("missing", "fix_needed") and v["stage"] == "application" and v["mandatory"]]
    packet = {
        "university": requirements.university_name,
        "program": record.program or requirements.program,
        "system": system_summary(system),
        "deadline": dl,
        "fields": fields,
        "essay": {**essay, "text": profile.sop_text},
        "documents": doc_verdicts,
        "missing_for_submission": missing,
        "conditional_gates": conditional_gates(profile, system, requirements.university_name),
        "disclaimer": DISCLAIMER, "portal_terms": PORTAL_TERMS_NOTE,
        "provenance": {"source_url": system.source_url or system.portal_url,
                       "last_checked": system.verified_at,
                       "stale": rules_stale(system),
                       "note": "Every field/document requirement carries "
                               "source_url + last_checked; re-verify quarterly."},
        "question_queue": question_loop(profile, system),
        "transformers": transform_profile(profile, system),
        "ready_to_submit": not missing and essay["ok"] and dl["urgency"] != "passed",
        "submit_instructions": [
            f"Open the official portal: {requirements.application_url or system.portal_url}",
            "Create your own account there - never share its password/OTP with anyone, including UniQ.",
            "Copy each field below into the portal exactly as shown.",
            "Upload documents matching the format/size spec for this system.",
            f"Pay the fee yourself ({system.fee_note})",
            "Submit yourself, save the confirmation id, then mark it submitted in UniQ.",
        ],
    }
    packet["markdown"] = _packet_markdown(packet, system)
    return packet


def _packet_markdown(packet: dict, system: SystemProfile) -> str:
    lines = [
        f"# Application packet - {packet['university']}",
        f"Program: {packet['program'] or '-'}",
        f"System: {system.name} via {system.portal_name}",
        f"Deadline: {packet['deadline']['date'] or packet['deadline']['typical']}"
        + (f" ({packet['deadline']['days_left']} days left, submit by {packet['deadline']['submit_by']})"
           if packet['deadline']['date'] else ""),
        "", "## Copy these into the portal",
    ]
    for f in packet["fields"]:
        value = f["value"] if f["present"] else "MISSING - fill this first"
        lines.append(f"- {f['portal_label']}: {value}")
    lines += ["", f"## {packet['essay']['label']} ({packet['essay']['limit']})",
              f"Words: {packet['essay']['words']} | Characters: {packet['essay']['chars']}"
              + ("" if packet["essay"]["ok"] else " | ISSUES: " + "; ".join(packet["essay"]["issues"])),
              "", packet["essay"]["text"] or "(not written yet)",
              "", "## Documents for this system"]
    for v in packet["documents"]:
        spec = v["spec"] or {}
        spec_text = (f"{'/'.join(spec.get('formats', [])).upper()}, max {spec.get('max_mb')} MB"
                     if spec else "")
        lines.append(f"- [{v['status']}] {v['label']} ({v['stage']}) {spec_text}"
                     + (f" - {v['guidance']}" if v["guidance"] else "")
                     + ((" Issues: " + "; ".join(v["issues"])) if v["issues"] else ""))
    lines += ["", "## Before you submit"]
    lines += [f"{i}. {step}" for i, step in enumerate(packet["submit_instructions"], 1)]
    if system.quirks:
        lines += ["", "## Watch out (this system)"] + [f"- {q}" for q in system.quirks]
    lines += ["", "## Important", f"- {DISCLAIMER}", f"- {PORTAL_TERMS_NOTE}"]
    return "\n".join(lines)


# System doc_type -> verify pipeline doc_type (document_types.json vocabulary).
# None = prepare/upload in Apply stage; verify pipeline cannot check it yet.
VERIFY_DOC_TYPE = {
    "transcript": "bachelor_transcript",
    "tenth_marksheet": "tenth_marksheet",
    "twelfth_marksheet": "twelfth_marksheet",
    "passport": "passport",
    "id_proof": "id_proof",
    "sop": "sop",
    "lor": "recommendation_letter",
    "test_ielts": "english_proficiency",
    "transfer_certificate": "transfer_certificate",
    "aps_certificate": None,
    "cv": None,
    "financial_proof": None,
}


def required_documents_for(requirements) -> dict:
    """ONLY the documents this university's applying system will ask for.

    verify_first = application-stage documents to verify before applying,
    so the applying stage is smooth (docs already uploaded/verified).
    later = visa-stage documents, shown for awareness, never blocking.
    """
    system = compose_system(resolve_system((requirements.extras or {}).get("country")),
                            requirements.university_name)
    verify_first, later = [], []
    for spec in system.documents:
        item = {
            "doc_type": spec.doc_type,
            "verify_doc_type": VERIFY_DOC_TYPE.get(spec.doc_type),
            "label": spec.label, "mandatory": spec.mandatory,
            "stage": spec.stage, "spec": _spec_dict(spec),
            "guidance": spec.notes or None,
        }
        (verify_first if spec.stage == "application" else later).append(item)
    return {
        "university_id": requirements.university_id,
        "university_name": requirements.university_name,
        "system": system_summary(system),
        "verify_first": verify_first,
        "later_visa_stage": later,
    }


def system_summary(system: SystemProfile) -> dict:
    return {
        "key": system.key, "name": system.name,
        "countries": list(system.countries),
        "portal_name": system.portal_name, "portal_url": system.portal_url,
        "max_choices": system.max_choices, "fee_note": system.fee_note,
        "essay_label": system.essay_label, "essay_limit": system.essay_limit,
        "references": system.references, "tests": system.tests,
        "financial": system.financial,
        "typical_deadlines": system.typical_deadlines,
        "lead_time_weeks": system.lead_time_weeks,
        "version": system.version, "effective_intake": system.effective_intake,
        "source_url": system.source_url or system.portal_url,
        "verified_at": system.verified_at,
        "quirks": list(system.quirks),
        "fields": [{"canonical": f.canonical, "portal_label": f.portal_label,
                    "required": f.required, "format_hint": f.format_hint,
                    "guidance": f.guidance or None,
                    "source_url": system.source_url or system.portal_url,
                    "last_checked": system.verified_at} for f in system.fields],
        "documents": [{"doc_type": d.doc_type, "label": d.label, "stage": d.stage,
                       "mandatory": d.mandatory, **_spec_dict(d),
                       "source_url": system.source_url or system.portal_url,
                       "last_checked": system.verified_at}
                      for d in system.documents],
    }


# ---------------------------------------------------------------------------
# v2.1 (Gemini design input): composable rules, transformers, conditional
# gates, pre-flight verifier.
#
# Requirement Knowledge Graph, composable rule sets:
#   base portal profile  +  country rules (in profile)  +  university
#   overrides (below)  =  effective requirements for one application.
# Canonical profile is answered once (StudentProfile) and reused everywhere;
# transformers convert it into each system's scale/format.
# ---------------------------------------------------------------------------

# University-specific overrides on top of the system profile. Keyed by
# university name substring (lowercase). Each override can add documents,
# add fields, tighten essay limits, and add quirks. This is where a single
# university asking for something extra lives - without forking the profile.
UNIVERSITY_OVERRIDES: dict[str, dict] = {
    "massachusetts institute of technology": {
        "extra_documents": [DocSpec("lor", "Two teacher evaluations (maths/science + humanities)",
                                    _PDF10, 10, None, True, "application",
                                    "MIT asks for two teacher evaluations, submitted by teachers.")],
        "quirks": ["MIT uses its own application, not Common App; short-answer essays, strict limits."],
    },
    "oxford": {
        "quirks": ["Oxford: 15 Oct deadline, admissions test for most courses, written work may be required."],
        "extra_documents": [DocSpec("written_work", "Written work (if course asks)", _PDF10, 10, None,
                                    False, "application", "Submitted via Oxford portal after UCAS application.")],
    },
    "cambridge": {
        "quirks": ["Cambridge: 15 Oct deadline + My Cambridge Application supplementary form after UCAS."],
    },
    "technical university of munich": {
        "quirks": ["TUM applies direct via TUMonline, not uni-assist; document upload specs differ per program."],
    },
}


def compose_system(system: SystemProfile, university_name: Optional[str]) -> SystemProfile:
    """Base portal + country profile + university override = effective rules."""
    if not university_name:
        return system
    name = university_name.lower()
    override = next((v for k, v in UNIVERSITY_OVERRIDES.items() if k in name), None)
    if not override:
        return system
    from dataclasses import replace
    documents = list(system.documents)
    known = {d.doc_type for d in documents}
    for doc in override.get("extra_documents", []):
        if doc.doc_type not in known:
            documents.append(doc)
    return replace(
        system,
        documents=tuple(documents),
        quirks=tuple(system.quirks) + tuple(override.get("quirks", [])),
        version=system.version + "+uni-override",
    )


# --- Field transformers: canonical profile -> each system's scale ----------

def cgpa_to_german_grade(cgpa: float, scale_max: float = 10.0,
                         pass_min: float = 4.0) -> Optional[float]:
    """Modified Bavarian formula used by uni-assist/German universities.

    German grade = 1 + 3 * (Nmax - Nd) / (Nmax - Nmin)
    1.0 = best, 4.0 = minimum pass. E.g. CGPA 8.0/10 (pass 4) -> 2.0.
    """
    if cgpa is None or scale_max <= pass_min or cgpa < pass_min or cgpa > scale_max:
        return None
    return round(1 + 3 * (scale_max - cgpa) / (scale_max - pass_min), 2)


def percentage_to_gpa4(percentage: float) -> Optional[float]:
    """Rough Indian percentage -> US 4.0 GPA indication (not official WES)."""
    if percentage is None or not (0 <= percentage <= 100):
        return None
    for floor, gpa in ((90, 4.0), (80, 3.7), (70, 3.3), (60, 3.0),
                       (55, 2.7), (50, 2.3), (40, 2.0)):
        if percentage >= floor:
            return gpa
    return 0.0


def transform_profile(profile, system: SystemProfile) -> list[dict]:
    """System-specific conversions of canonical answers, shown to student."""
    out = []
    gpa = profile.gpa
    if system.key == "de_uni_assist" and gpa is not None:
        german = cgpa_to_german_grade(float(gpa)) if float(gpa) <= 10 else None
        if german is not None:
            out.append({"field": "gpa", "from": f"CGPA {gpa}/10",
                        "to": f"German grade {german} (modified Bavarian formula)",
                        "note": "uni-assist converts your grade this way; 1.0 best, 4.0 pass.", "requires_confirmation": True, "silent": False})
    if system.key == "us_common_app" and gpa is not None and float(gpa) > 4:
        pct = float(gpa) * 9.5 if float(gpa) <= 10 else float(gpa)
        out.append({"field": "gpa", "from": f"{gpa}",
                    "to": f"about {percentage_to_gpa4(pct)} on US 4.0 scale",
                    "note": "Indication only - report your original scale on the portal; colleges convert officially.", "requires_confirmation": True, "silent": False})
    return out


# --- Hidden conditional gates ------------------------------------------------

def conditional_gates(profile, system: SystemProfile,
                      university_name: Optional[str] = None) -> list[dict]:
    """Gates that only appear for some students/programs - surface early."""
    gates = []
    nationality = (profile.nationality or "").strip().lower()
    if system.key == "de_uni_assist" and nationality in ("indian", "india"):
        gates.append({"gate": "aps_certificate", "severity": "blocking",
                      "message": "Indian qualification: APS certificate required before admission. Start 2-4 months early - this is the longest pole."})
    if system.key == "uk_ucas":
        gates.append({"gate": "ucas_choices", "severity": "info",
                      "message": "Max 5 choices; max 4 in medicine/dentistry/vet; Oxford and Cambridge cannot both be chosen. One 4,000-character statement for all."})
    if system.key == "us_common_app":
        gates.append({"gate": "supplements", "severity": "info",
                      "message": "Each college adds supplemental essays/questions - budget time per college, they decide close cases."})
    if system.key == "ca_direct":
        gates.append({"gate": "pal_tal", "severity": "info",
                      "message": "Study permit may need PAL/TAL with LOA (Master/PhD at public universities exempt) - confirm after offer."})
    if system.key == "au_direct":
        gates.append({"gate": "genuine_student", "severity": "info",
                      "message": "Genuine Student answers + fund source are checked closely; keep course progression logical."})
    if university_name and "oxford" in university_name.lower():
        gates.append({"gate": "admissions_test", "severity": "blocking",
                      "message": "Oxford admissions test registration closes before the 15 Oct deadline - register early."})
    return gates


# --- Pre-flight verifier: green / amber / red before portal submission -----

def preflight_check(record, profile, requirements, documents) -> dict:
    """One screen: is this packet safe to submit on the official portal?"""
    system = compose_system(
        resolve_system((requirements.extras or {}).get("country")),
        requirements.university_name)
    packet = build_packet(record, profile, requirements, documents)
    items = []

    def add(name, status, detail):
        items.append({"name": name, "status": status, "detail": detail})

    missing_fields = [f["portal_label"] for f in packet["fields"]
                      if f["required"] and not f["present"]]
    add("Profile fields", "red" if missing_fields else "green",
        ("Missing: " + ", ".join(missing_fields)) if missing_fields
        else "All portal fields filled from your profile.")
    doc_issues = [v for v in packet["documents"]
                  if v["stage"] == "application" and v["status"] in ("missing", "fix_needed")]
    add("Documents (this system)", "red" if doc_issues else "green",
        "; ".join(f"{v['label']}: {v['status']}" for v in doc_issues)
        or "Every document this system asks for is present and in spec.")
    add(f"{system.essay_label} limit", "green" if packet["essay"]["ok"] else "amber",
        "; ".join(packet["essay"]["issues"]) or f"Fits {system.essay_limit}.")
    dl = packet["deadline"]
    add("Deadline", {"urgent": "amber", "passed": "red", "unknown": "amber"}.get(
        dl["urgency"], "green"), dl["guidance"] or dl["typical"])
    _doc_ok = {v["doc_type"] for v in packet["documents"] if v["status"] == "ok"}
    for gate in conditional_gates(profile, system, requirements.university_name):
        _satisfied = gate["gate"] == "aps_certificate" and "aps_certificate" in _doc_ok
        add(f"Gate: {gate['gate']}",
            "green" if _satisfied else ("amber" if gate["severity"] == "blocking" else "green"),
            gate["message"] + (" APS document present and in spec." if _satisfied else ""))
    confirm = [f["portal_label"] for f in packet["fields"]
               if f["confidence"]["action"] in ("confirm", "explicit_confirm")]
    add("Autofill confidence", "green",
        ("Filled from your profile - glance-check before submitting: " + ", ".join(confirm)) if confirm
        else "Every field high-confidence autofill from reusable profile.")
    if rules_stale(system):
        add("Requirement freshness", "amber",
            f"Rules last verified {system.verified_at} - stale, autofill blocked "
            "until re-verified against the official program page.")
    add("Acceptance disclaimer", "green", DISCLAIMER)
    visa = [v["label"] for v in packet["documents"] if v["stage"] == "visa"]
    if visa:
        add("Visa stage (later)", "green",
            "After offer: " + ", ".join(visa) + " - does not block applying.")
    overall = ("red" if any(i["status"] == "red" for i in items)
               else "amber" if any(i["status"] == "amber" for i in items)
               else "green")
    return {
        "overall": overall, "system": system.key, "version": system.version,
        "items": items, "transformers": transform_profile(profile, system),
        "ready_to_submit": overall != "red" and packet["ready_to_submit"],
    }


# ---------------------------------------------------------------------------
# v2.2 (ChatGPT design input): confidence engine.
# Collect once, reuse everywhere, ask only when necessary.
#   high    -> autofill silently (present + well-formed)
#   medium  -> autofill but ask student to confirm (ambiguous format/scale)
#   low     -> ask (missing; NEVER hallucinate a value)
#   sensitive -> explicit confirm even when present (identity fields)
# ---------------------------------------------------------------------------

SENSITIVE_FIELDS = {"date_of_birth", "nationality", "passport_number"}


def assess_confidence(canonical: str, value: Any) -> dict:
    if value in (None, ""):
        return {"level": "low", "action": "ask",
                "reason": "Not in profile - ask once, then reuse everywhere. Never guessed."}
    if canonical in SENSITIVE_FIELDS:
        return {"level": "sensitive", "action": "explicit_confirm",
                "reason": "Identity field - student confirms exactly as on passport/ID."}
    text = str(value).strip()
    if canonical == "email" and "@" not in text:
        return {"level": "medium", "action": "confirm", "reason": "Email looks incomplete."}
    if canonical == "phone" and not text.startswith("+"):
        return {"level": "medium", "action": "confirm",
                "reason": "No country code - confirm before portal use."}
    if canonical == "full_name" and len(text.split()) < 2:
        return {"level": "medium", "action": "confirm",
                "reason": "Single-word name - portals usually need first + last name."}
    if canonical == "gpa":
        return {"level": "medium", "action": "confirm",
                "reason": "Confirm the scale (CGPA/10, percentage, 4.0) - conversion differs per system."}
    return {"level": "high", "action": "autofill",
            "reason": "Collected once, reused everywhere."}


# ---------------------------------------------------------------------------
# v2.3 (Claude design input): plain-code resolver, stale-rule guard,
# no silent mark conversion, acceptance disclaimer, copy-paste fallback.
# Requirements identity = university + programme + intake + level +
# nationality. Resolver is deterministic code - no LLM decides requirements.
# ---------------------------------------------------------------------------

STALE_RULE_DAYS = 180
DISCLAIMER = ("Passed UniQ checks do not guarantee university acceptance. "
              "The university alone decides admission; confirm every "
              "requirement on the official program page before submitting.")
PORTAL_TERMS_NOTE = ("UniQ never automates portal login/submission (portal terms "
                     "forbid credential sharing/automated submission). "
                     "Copy-paste guide below is the supported path.")


def rules_stale(system: SystemProfile, today: Optional[date] = None) -> bool:
    try:
        verified = datetime.strptime(system.verified_at, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return True
    return ((today or date.today()) - verified).days > STALE_RULE_DAYS


def resolve_requirement_set(requirements, profile,
                            intake: Optional[str] = None,
                            level: Optional[str] = None) -> dict:
    """Deterministic resolver: identity + versioned sourced rules + gates."""
    system = compose_system(
        resolve_system((requirements.extras or {}).get("country")),
        requirements.university_name)
    stale = rules_stale(system)
    return {
        "identity": {
            "university": requirements.university_name,
            "programme": requirements.program,
            "intake": intake or system.effective_intake,
            "level": level,
            "nationality": profile.nationality,
        },
        "system": system_summary(system),
        "stale": stale,
        "autofill_blocked": stale,
        "conditional_gates": conditional_gates(
            profile, system, requirements.university_name),
        "disclaimer": DISCLAIMER,
        "portal_terms": PORTAL_TERMS_NOTE,
    }


def question_loop(profile, system: SystemProfile) -> list[dict]:
    """Missing = required - confirmed, ordered by blocking power.

    One simple question at a time in the UI; this is the ordered queue.
    Sensitive/identity first (they block everything), then required fields.
    """
    fields = map_fields(profile, system)
    queue = []
    for f in fields:
        if f["required"] and f["confidence"]["action"] == "ask":
            queue.append({"field": f["canonical"], "label": f["portal_label"],
                          "blocking": True,
                          "question": f"What is your {f['portal_label'].lower()}?"})
    for f in fields:
        if f["confidence"]["action"] in ("confirm", "explicit_confirm"):
            queue.append({"field": f["canonical"], "label": f["portal_label"],
                          "blocking": False,
                          "question": f"Confirm your {f['portal_label'].lower()}: {f['value']}"})
    return queue


# ---------------------------------------------------------------------------
# v2.4: extension export + deadline calendar (.ics). Free, offline wins:
# the Chrome extension (tools/extension) fills the official portal form
# from this export on the student's click and never submits; the .ics puts
# submit-by + deadline into any calendar app. No portal API exists for
# third-party submission (partner/counsellor integrations only), so this
# human-in-the-loop path is the supported one.
# ---------------------------------------------------------------------------

def build_extension_packet(packet: dict) -> dict:
    """Slim, fill-only export of build_packet() for tools/extension.

    Drops missing/low-confidence fields (never guessed), flags identity
    fields sensitive (extension fills them only after explicit tick),
    and excludes documents/markdown/disclaimers the filler must not see.
    """
    entries = []
    for f in packet.get("fields") or []:
        action = (f.get("confidence") or {}).get("action")
        if not f.get("present") or action == "ask":
            continue
        entries.append({
            "canonical": f["canonical"],
            "label": f["portal_label"],
            "value": str(f["value"]),
            "sensitive": action == "explicit_confirm"
                         or f["canonical"] in SENSITIVE_FIELDS,
        })
    essay = packet.get("essay") or {}
    if essay.get("text"):
        entries.append({"canonical": "sop",
                        "label": essay.get("label") or "Personal statement",
                        "value": essay["text"], "sensitive": False})
    system = packet.get("system") or {}
    return {
        "schema": "uniq.packet.v1",
        "university": packet.get("university"),
        "program": packet.get("program"),
        "system": system.get("key") if isinstance(system, dict) else system,
        "entries": entries,
        "note": "Fill-only. UniQ never submits; review every field and "
                "submit yourself on the official portal.",
    }


def _ics_escape(text: str) -> str:
    return (str(text).replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def deadline_ics(packet: dict, today: Optional[date] = None) -> Optional[str]:
    """RFC 5545 calendar with submit-by + deadline all-day events.

    Returns None when the deadline is unconfirmed - a guessed calendar
    date is worse than none (typical-deadline guidance stays in packet).
    """
    dl = packet.get("deadline") or {}
    if not dl.get("date"):
        return None
    uni = packet.get("university") or "University"
    program = packet.get("program") or ""
    stamp = (today or date.today()).strftime("%Y%m%dT000000Z")
    events = []
    for uid_suffix, day, summary, desc in (
        ("submit-by", dl.get("submit_by"),
         f"Submit by: {uni} application",
         f"UniQ safety date ({dl.get('lead_time_weeks')} weeks before "
         f"deadline for document checking/references). {program}"),
        ("deadline", dl.get("date"),
         f"Deadline: {uni} application",
         f"Official deadline - confirm on the program page. {program}"),
    ):
        if not day:
            continue
        ymd = str(day).replace("-", "")
        events += [
            "BEGIN:VEVENT",
            f"UID:uniq-{uid_suffix}-{ymd}-{abs(hash((uni, program))) % 10**8}@uniq",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{ymd}",
            f"SUMMARY:{_ics_escape(summary)}",
            f"DESCRIPTION:{_ics_escape(desc)}",
            "BEGIN:VALARM", "TRIGGER:-P7D", "ACTION:DISPLAY",
            f"DESCRIPTION:{_ics_escape(summary)}", "END:VALARM",
            "END:VEVENT",
        ]
    if not events:
        return None
    return "\r\n".join(
        ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//UniQ//Apply//EN",
         *events, "END:VCALENDAR", ""])
