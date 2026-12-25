"""Live-test loop lane B/C backend fixes (25 Dec 2026).

Rerank legacy-key 500, validate/search field checks, intake cap,
huge-budget message, corrections empty fields, unknown-cost
budgetStatus, York St John London campus, FAU de-duplication.
"""
from fastapi.testclient import TestClient

from src.backend.api.routes import app
from src.backend.core import verified as v
from src.backend.core.intakes import intake_error
from src.backend.services import university_service as s
from datetime import date

BASE = {
    "targetCourse": "Computer Science", "degreeLevel": "Master's",
    "preferredCountries": ["Canada"], "preferredCity": "",
    "budgetText": "40 lakh", "homeCountry": "India",
    "gradingSystem": "CGPA (10-point)", "gradingValue": "8.5",
    "intakeSession": "Fall 2027", "wantsScholarship": False,
    "workExperienceYears": "2", "backlogs": "0",
    "englishTests": {"IELTS Academic": 7.0}, "aptitudeTests": {},
    "allowBroader": False,
}

CORRIDOR = {
    "targetCourse": "Computer Science", "degreeLevel": "Master's",
    "preferredCountries": ["Germany", "United Kingdom"],
    "budgetText": "25 lakh", "budgetBasis": "total",
    "totalBudgetInr": 2500000, "homeCountry": "India",
    "gradingSystem": "CGPA (10-point)", "gradingValue": "7.2",
    "englishTests": {"IELTS Academic": 6.5},
    "intakeSession": "Fall 2027",
}


# --- rerank legacy keys (lane B High) -----------------------------------

def test_rerank_legacy_search_keys_do_not_500():
    ranked = s.search(BASE)["ranked"]
    keys = [x["university"]["key"] for x in ranked[:3]]
    assert all("|||" in k for k in keys)  # legacy composite keys
    out = s.rerank({**BASE, "rankedKeys": keys})
    assert len(out["entries"]) == 3
    assert out["unresolvedKeys"] == []
    assert {e["oldRank"] for e in out["entries"]} == {1, 2, 3}


def test_rerank_legacy_old_rank_with_unknown_key_interleaved():
    keys = ["University of Waterloo|||Master's|||Computer Science",
            "no-such-key",
            "University of Toronto|||Master's|||Computer Science"]
    out = s.rerank({**BASE, "rankedKeys": keys})
    assert out["unresolvedKeys"] == ["no-such-key"]
    by_name = {e["name"]: e for e in out["entries"]}
    assert by_name["University of Waterloo"]["oldRank"] == 1
    assert by_name["University of Toronto"]["oldRank"] == 3


def test_rerank_mixed_verified_and_legacy_keys():
    keys = ["de-rptu-kaiserslautern-msc-computer-science",
            "University of Waterloo|||Master's|||Computer Science"]
    out = s.rerank({**BASE, "preferredCountries": ["Germany"],
                    "rankedKeys": keys})
    assert len(out["entries"]) == 2
    assert out["unresolvedKeys"] == []


# --- validate + search field checks (lane B Medium) ---------------------

def test_validate_flags_impossible_fields():
    cases = [
        ({"englishTests": {"IELTS Academic": -1}}, "englishTests"),
        ({"englishTests": {"IELTS Academic": 0}}, "englishTests"),
        ({"englishTests": {"IELTS Academic": 9.5}}, "englishTests"),
        ({"englishTests": {"IELTS Academic": 100}}, "englishTests"),
        ({"englishTests": {"IELTS Academic": "abc"}}, "englishTests"),
        ({"englishTests": {"Banana Test": 7}}, "englishTests"),
        ({"backlogs": -5}, "backlogs"),
        ({"backlogs": 999}, "backlogs"),
        ({"backlogs": "2.5"}, "backlogs"),
        ({"backlogs": "abc"}, "backlogs"),
        ({"workExperienceYears": "-10"}, "workExperienceYears"),
        ({"workExperienceYears": "999"}, "workExperienceYears"),
        ({"preferredCountries": ["Atlantis"]}, "preferredCountries"),
        ({"degreeLevel": "Diploma"}, "degreeLevel"),
    ]
    for mod, field in cases:
        val = s.validate_profile({**BASE, **mod})
        assert val[field]["ok"] is False, (mod, val[field])
        assert val[field]["error"]


def test_validate_accepts_baseline_and_blank_optionals():
    val = s.validate_profile(BASE)
    for field in ("englishTests", "backlogs", "workExperienceYears",
                  "preferredCountries", "degreeLevel"):
        assert val[field]["ok"] is True, (field, val[field])
    # Blank optional fields are "not stated", not errors.
    val = s.validate_profile({**BASE, "backlogs": "",
                              "workExperienceYears": "",
                              "englishTests": {}})
    assert val["backlogs"]["ok"] and val["workExperienceYears"]["ok"]
    assert val["englishTests"]["ok"]


def test_search_blocks_non_numeric_ielts_and_extreme_work():
    for mod in ({"englishTests": {"IELTS Academic": "abc"}},
                {"englishTests": {"IELTS Academic": 0}},
                {"workExperienceYears": "999"},
                {"workExperienceYears": "-10"},
                {"backlogs": "2.5"}):
        out = s.search({**BASE, **mod})
        assert out["ranked"] == [] and out["nRanked"] == 0, mod
        assert out["courseNote"], mod
    # Blank backlogs / "2 years" still rank (legacy tolerant shapes).
    assert s.search({**BASE, "backlogs": ""})["nRanked"] > 0
    assert s.search({**BASE,
                     "workExperienceYears": "2 years"})["nRanked"] > 0


# --- intake cap + huge budget (lane B Low) ------------------------------

def test_intake_far_future_capped_to_offered_window():
    assert intake_error("Fall 2099", date(2026, 12, 25))
    assert intake_error("Fall 2027", date(2026, 12, 25)) is None
    assert intake_error("Spring 2029", date(2026, 12, 25)) is None
    out = s.search({**BASE, "intakeSession": "Fall 2099"})
    assert out["ranked"] == []
    assert "from the list" in out["courseNote"]
    val = s.validate_profile({**BASE, "intakeSession": "Fall 2099"})
    assert val["intake"]["ok"] is False


def test_huge_budget_search_message_points_the_right_way():
    out = s.search({**BASE, "budgetText": "999999999 lakh"})
    assert out["ranked"] == []
    assert "over $2M/year" in out["courseNote"]
    assert "more than zero" not in out["courseNote"]
    assert "over $2M/year" in out["budgetCheck"]["message"]


# --- corrections empty fields (lane B Low) ------------------------------

def test_corrections_reject_empty_and_whitespace_fields():
    client = TestClient(app)
    url = "/api/corrections"
    good = {"programmeId": "de-passau-msc-computer-science",
            "category": "fee", "message": "x" * 20}
    for mod in ({"programmeId": ""}, {"programmeId": "   "},
                {"category": ""}, {"category": "  "},
                {"message": " " * 10}, {"message": "  short  "}):
        r = client.post(url, json={**good, **mod})
        assert r.status_code == 422, (mod, r.status_code, r.text)


# --- unknown cost + York + FAU (lane C H2/H3/H6) ------------------------

def test_unknown_cost_budget_status_is_unknown_not_stretch():
    out = s.search(CORRIDOR)
    # Fully unknown cost (no total and no per-year figure). A
    # programme with a known per-year cost but unconfirmed
    # duration still gets a labelled assumed-duration verdict.
    unknown = [x for x in out["ranked"]
               if x.get("verified")
               and x["verified"]["totalProgrammeInr"] is None
               and x["verified"]["perYearInr"] is None]
    assert unknown, "expected unknown-cost verified programmes"
    for x in unknown:
        assert x["budgetStatus"] == "unknown", x["university"]["name"]
        assert "budget not checked" in x["budgetNote"].lower()
    # Yearly basis agrees.
    yearly = {k: val for k, val in CORRIDOR.items()
              if k not in ("budgetBasis", "totalBudgetInr")}
    out = s.search({**yearly, "budgetText": "12.5 lakh"})
    for x in out["ranked"]:
        if x.get("verified") and x["verified"]["perYearInr"] is None:
            assert x["budgetStatus"] == "unknown"


def test_york_st_john_london_campus_uses_london_living_rate():
    # The verified record is the London campus (East India Dock),
    # not York: conflict_note says "London campus not York", city
    # is London, so the London visa-proof rate is correct and
    # must not be "fixed" to the non-London rate.
    recs = {r["programme_id"]: r for r in v.load_verified_programmes()}
    york = recs["uk-york-st-john-msc-computer-science"]
    assert york["city"] == "London"
    assert "London campus" in york["campus"]
    assert york["living_basis"]["london"] is True
    assert york["living_basis"]["amount"] == 14130
    chester = recs["uk-chester-msc-advanced-computer-science"]
    assert chester["living_basis"]["london"] is False
    assert chester["living_basis"]["amount"] == 10827


def test_fau_legacy_duplicate_removed_but_university_of_york_kept():
    out = s.search(CORRIDOR)
    names = [x["university"]["name"] for x in out["ranked"]]
    assert any(n.startswith("FAU Erlangen") for n in names)
    assert not any(
        n == "Friedrich-Alexander-Universität Erlangen-Nürnberg"
        for n in names)
    # Distinct institutions with similar names both survive.
    assert "University of York" in names
    assert "York St John University" in names


def test_intake_matching_spring_flags_september_only():
    spring = s.search({**CORRIDOR, "intakeSession": "Spring 2028"})["ranked"]
    flagged = [r for r in spring if any("Intake:" in c for c in (r.get("verified") or {}).get("conditions", []))]
    assert flagged, "Spring 2028 must flag winter/September-only programmes"
    fall = s.search(CORRIDOR)["ranked"]
    fall_flagged = [r for r in fall if any("no Fall 2027 start" in c for c in (r.get("verified") or {}).get("conditions", []))]
    assert len(fall_flagged) < len(flagged)
