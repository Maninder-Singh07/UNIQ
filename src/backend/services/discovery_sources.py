"""Registry of university-discovery / application data sources + reality.

Researched 2026-12-22 (docs/research/apply-discovery-2026-12-22.md).
Purpose: stop future work re-litigating "just integrate the Common App /
UCAS / QS API" - for most of these there is no public API to integrate.
``status``: live = client implemented; free_next = free, build next;
partner = commercial/partner agreement required; none = no third-party
submission path exists, human-in-the-loop (packet + extension) is it.
"""

from __future__ import annotations

DATA_SOURCES = [
    {
        "key": "college_scorecard", "name": "College Scorecard (US Dept. of Education)",
        "kind": "discovery", "countries": ["USA"], "status": "live",
        "access": "Free api.data.gov key (~1,000 req/hr); DEMO_KEY for eval only (~30/hr shared).",
        "licence": "US government data; attribute the source.",
        "gives": "6,200+ US institutions: admission rate, SAT, tuition, net price, completion, earnings, debt.",
        "client": "src/backend/services/college_scorecard.py",
    },
    {
        "key": "daad", "name": "DAAD International Programmes (Germany)",
        "kind": "discovery", "countries": ["Germany"], "status": "free_next",
        "access": "Public JSON (Solr) endpoint used by community tools; no key. Undocumented - treat as best-effort, cache hard, link back.",
        "licence": "No published API licence found; personal/educational use in community projects. Confirm before commercial use.",
        "gives": "English-taught programmes: university, city, tuition, duration, language requirements (detail pages).",
        "client": None,
    },
    {
        "key": "hesa", "name": "HESA open data (UK)",
        "kind": "discovery", "countries": ["United Kingdom"], "status": "free_next",
        "access": "Open data tables/CSV downloads, no key. No live course/deadline API; annual releases.",
        "licence": "CC BY 4.0 (attribute HESA).",
        "gives": "Provider enrolments, international share, finance, Graduate Outcomes - enrichment, not course search.",
        "client": None,
    },
    {
        "key": "discover_uni", "name": "Discover Uni (UK regulators)",
        "kind": "discovery", "countries": ["United Kingdom"], "status": "free_next",
        "access": "Course-level satisfaction/continuation/earnings; check current data-download terms before ingesting.",
        "licence": "Verify per dataset.",
        "gives": "UK course outcomes to enrich UCAS-route shortlists.",
        "client": None,
    },
    {
        "key": "ror", "name": "ROR (Research Organization Registry)",
        "kind": "identity", "countries": ["global"], "status": "live",
        "access": "Free, no auth (2,000 req/5min/IP). api.ror.org/v2.",
        "licence": "CC0.",
        "gives": "Stable institution ID + name/country/website - the join key across Scorecard/HESA/DAAD/local rows.",
        "client": "src/backend/services/institution_identity.py",
    },
    {
        "key": "openalex", "name": "OpenAlex institutions",
        "kind": "discovery", "countries": ["global"], "status": "live",
        "access": "Free, no auth for basic use (shared keyless budget; free key raises it, OPENALEX_API_KEY env).",
        "licence": "CC0.",
        "gives": "Institution research output (works/citations) keyed by ROR - research-strength enrichment, not admissions data.",
        "client": "src/backend/services/institution_identity.py",
    },
    {
        "key": "studyportals", "name": "Studyportals",
        "kind": "discovery", "countries": ["global"], "status": "partner",
        "access": "Partner/commercial data feeds; no free public API found. Scraping is against the spirit/terms - do not build on it.",
        "licence": "Commercial.",
        "gives": "Global programme catalogue with deadlines/fees (the thing everyone wants).",
        "client": None,
    },
    {
        "key": "qs", "name": "QS World University Rankings / TopUniversities",
        "kind": "rankings", "countries": ["global"], "status": "partner",
        "access": "No free official API; third-party resellers charge per call. Rankings are QS IP - licence before display at scale.",
        "licence": "Commercial / QS terms.",
        "gives": "Rank bands + indicator scores.",
        "client": None,
    },
    {
        "key": "common_app", "name": "Common App (US)",
        "kind": "submission", "countries": ["USA"], "status": "none",
        "access": "Integration platform is for vetted college-counselling software partners (account matching, status exchange) - not public, not applicant submission. Recommenders: no school API, partner platforms only.",
        "licence": "Partner agreement.",
        "gives": "Nothing a student-facing tool can call today. Packet + extension fill is the path.",
        "client": None,
    },
    {
        "key": "ucas", "name": "UCAS (UK undergraduate)",
        "kind": "submission", "countries": ["United Kingdom"], "status": "none",
        "access": "Adviser/centre tools and data services for institutions; no public applicant-submission API. Applicant submits in UCAS Hub.",
        "licence": "Partner/institution.",
        "gives": "Published key dates (see deadline sources). Packet + extension fill is the path.",
        "client": None,
    },
    {
        "key": "uni_assist", "name": "uni-assist (Germany)",
        "kind": "submission", "countries": ["Germany"], "status": "none",
        "access": "Explicitly does not cooperate with commercial placement agencies; applicant registers and uploads in My assist.",
        "licence": "n/a",
        "gives": "Per-course deadlines on its site. Packet + extension fill is the path.",
        "client": None,
    },
]

# Deadline truth hierarchy: official cycle pages first, programme page wins.
DEADLINE_SOURCES = [
    {"system": "uk_ucas", "source": "UCAS dates & deadlines page (per entry cycle)",
     "note": "2027 entry: 15 Oct 2026 18:00 UK (Oxbridge/medicine/dentistry/vet), "
             "13 Jan 2027 18:00 UK equal consideration for most UG, 30 Jun 2027 late, "
             "23 Sep 2027 final. Re-verify each cycle; never hardcode beyond one intake."},
    {"system": "us_common_app", "source": "Each college's admissions page / Common App requirements grid",
     "note": "No single deadline: EA/ED Nov, RD Jan typical. Per-college only."},
    {"system": "de_uni_assist", "source": "uni-assist course page + university programme page",
     "note": "Winter often 15 Jul, summer 15 Jan, but course-specific; add 8-week lead."},
    {"system": "generic_direct", "source": "Official programme page",
     "note": "Aggregator deadlines (Studyportals etc.) are leads, not truth - confirm officially."},
]


def sources_by_status(status: str) -> list[dict]:
    return [s for s in DATA_SOURCES if s["status"] == status]
