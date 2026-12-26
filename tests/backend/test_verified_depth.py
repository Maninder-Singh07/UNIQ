"""Verified-depth backend: validation, gates, budget-first ranking."""
import copy

import pytest

from src.backend.core import verified as v
from src.backend.core.models import StudentProfile
from src.backend.services import university_service as svc

SUSPENDED = {
    "de-tu-berlin-msc-computer-science",
    "de-tum-msc-informatics",
    "uk-hull-msc-advanced-computer-science",
    "uk-uwe-bristol-msc-information-technology",
    "uk-kingston-msc-information-systems",
}
VERIFIED_KEYS = {
    "programmeId", "status", "checkedOn", "sourceUrl", "confidence",
    "confidenceReason", "unknowns", "conditions", "tuitionDisplay",
    "livingDisplay", "totalProgrammeDisplay", "totalProgrammeInr",
    "perYearInr", "rateNote", "language", "germanLevel",
    "conversionCourse", "gradeRule", "ieltsOverall", "otherTests",
    "intakes", "applicationRoute", "apsRequired", "durationLabel",
    "applicationWindow", "nextRecheckDue",
    # Batch 2 additions.
    "courseMatch", "courseMatchNote", "programmeField", "budgetBasis",
    # Batch 3 additions.
    "stale", "staleNote", "staleReason",
}


def student(**overrides):
    base = dict(
        target_course="Computer Science", degree_level="Master's",
        preferred_countries=["Germany", "United Kingdom"],
        budget_per_year_usd=2_500_000 / 86, home_country="India",
        grading_system="Percentage", grading_value=75, cgpa_percent=75,
        intake_session="Fall 2027",
        english_tests={"IELTS Academic": 7.0},
    )
    base.update(overrides)
    return StudentProfile(**base)


def by_id(results):
    return {r["university"]["key"]: r for r in results}


# --- data + validation -------------------------------------------------------

def test_data_loads_74_with_64_verified_10_suspended():
    records = v.load_verified_programmes()
    assert len(records) == 133
    assert sum(r["status"] == "verified" for r in records) == 126
    assert SUSPENDED <= {r["programme_id"] for r in records
            if r["status"] == "suspended"}
    assert v.validate_programmes(records) == []


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(official_programme_url="https://www.mastersportal.com/x"),
    lambda r: r.update(official_programme_url="http://uni.example.ac.uk/x"),
    lambda r: r.update(status="live"),
    lambda r: r.update(tuition_currency="USD"),
    lambda r: r.update(ielts_overall=6.3),
    lambda r: r.update(ielts_overall=9.5),
    lambda r: r.update(ielts_subscore_min=7.0),  # above overall 6.0
    lambda r: r.update(acceptance_rate_percent=42),
    lambda r: r.update(avg_grad_salary_usd=50000),
    lambda r: r.update(scholarships=["Invented Scholarship"]),
    lambda r: r.update(sources=[]),
    lambda r: r.update(last_verified_on="25 Dec 2026"),
])
def test_validation_rejects_bad_records(mutate):
    rec = copy.deepcopy(v.load_verified_programmes()[0])  # Passau, IELTS 6.0
    mutate(rec)
    assert v.validate_programme(rec)


def test_validation_rejects_duplicate_ids():
    records = v.load_verified_programmes()
    assert v.validate_programmes(records + [records[0]])


def test_suspended_excluded_from_ranking():
    results = v.verified_results(student())
    assert len(results) == 60  # Germany 30 + UK 30 usable
    assert not (SUSPENDED & set(by_id(results)))
    assert all(r["verified"]["status"] == "verified" for r in results)


# --- corridor ----------------------------------------------------------------

@pytest.mark.parametrize("overrides", [
    {"degree_level": "Bachelor's"},
    {"degree_level": "PhD"},
    {"target_course": "MBA"},
    {"preferred_countries": ["USA"]},
])
def test_corridor_only(overrides):
    assert v.verified_results(student(**overrides)) == []


def test_corridor_country_filter_and_empty_countries():
    germany = v.verified_results(student(preferred_countries=["Germany"]))
    assert len(germany) == 30
    assert all(r["university"]["country"] == "Germany" for r in germany)
    assert len(v.verified_results(student(preferred_countries=[]))) == 126
    assert len(v.verified_results(
        student(target_course="Artificial Intelligence"))) == 60


# --- hard gates ---------------------------------------------------------------

def test_missing_ielts_is_missing_and_conditional():
    results = by_id(v.verified_results(student(english_tests={})))
    passau = results["de-passau-msc-computer-science"]
    assert passau["englishStatus"] == "missing"
    assert passau["eligibilityStatus"] == "conditional"
    assert any("IELTS 6" in c for c in passau["verified"]["conditions"])


def test_below_ielts_floor_is_conditional_never_eligible():
    results = by_id(v.verified_results(
        student(english_tests={"IELTS Academic": 6.0})))
    bonn = results["de-bonn-msc-computer-science"]  # IELTS 7.0
    assert bonn["englishStatus"] == "below"
    assert bonn["eligibilityStatus"] == "conditional"


def test_unknown_ielts_floor_is_undetermined_or_conditional_named():
    results = by_id(v.verified_results(student()))
    greenwich = results["uk-greenwich-msc-computer-science"]
    assert greenwich["eligibilityStatus"] in ("undetermined", "conditional")
    assert any("IELTS floor not published" in c
               for c in greenwich["verified"]["conditions"])
    assert greenwich["englishStatus"] == "missing"
    assert greenwich["university"]["ieltsRequired"] == 0


def test_subscore_requirement_is_named_condition():
    results = by_id(v.verified_results(student()))
    chester = results["uk-chester-msc-advanced-computer-science"]
    assert chester["englishStatus"] == "met"
    assert chester["eligibilityStatus"] == "conditional"
    assert any("subscores" in c and "5.5" in c
               for c in chester["verified"]["conditions"])


def test_german_and_mixed_language_gates():
    results = by_id(v.verified_results(student()))
    assert any("German A1" in c for c in
               results["de-passau-msc-computer-science"]["verified"]["conditions"])
    chemnitz = results["de-tu-chemnitz-msc-web-engineering"]
    assert any("German A1/A2" in c for c in chemnitz["verified"]["conditions"])
    wuerzburg = results["de-wuerzburg-msc-computer-science"]
    assert any("mixed" in c.lower() for c in wuerzburg["verified"]["conditions"])


def test_grade_gates_german_and_uk_india_percent():
    low = by_id(v.verified_results(student(cgpa_percent=50, grading_value=50)))
    passau = low["de-passau-msc-computer-science"]  # German 2.7 or better
    assert passau["eligibilityStatus"] == "conditional"
    assert any(c.startswith("Grade:") for c in passau["verified"]["conditions"])
    chester = low["uk-chester-msc-advanced-computer-science"]  # India 55-65%
    assert any(c.startswith("Grade:") for c in chester["verified"]["conditions"])
    # Approx conversion is documented and monotonic.
    assert v.german_grade_approx(100) == 1.0
    assert v.german_grade_approx(70) == 2.5
    assert v.german_grade_approx(40) == 4.0


def test_credit_rules_and_conversion_are_named_conditions():
    results = by_id(v.verified_results(student()))
    assert any("Subject-credit check" in c and "110" in c for c in
               results["de-passau-msc-computer-science"]["verified"]["conditions"])
    man_met = results["uk-manchester-metropolitan-msc-computer-science"]
    assert man_met["verified"]["conversionCourse"] is True
    assert any("Conversion course" in c for c in man_met["verified"]["conditions"])
    assert man_met["eligibilityStatus"] == "conditional"


def test_gre_gate_condition_unless_gre_score_present():
    without = by_id(v.verified_results(student()))
    rwth = without["de-rwth-aachen-msc-software-systems-engineering"]
    assert any("GRE" in c for c in rwth["verified"]["conditions"])
    with_gre = by_id(v.verified_results(student(gre_score=320)))
    rwth2 = with_gre["de-rwth-aachen-msc-software-systems-engineering"]
    assert not any(c.startswith("Test condition: GRE")
                   for c in rwth2["verified"]["conditions"])


def test_eligible_only_when_every_gate_clears():
    rec = copy.deepcopy(v.load_verified_programmes()[0])
    rec.update(german_level_required="none", subject_credit_rules=[],
               other_tests=[], unknowns=[], conflict_note=None,
               aps_required_india=False,
               grade_rule={"system": "india-percent", "value": "50%",
                                           "note": None})
    result = v.evaluate_programme(rec, student())
    assert result["eligibilityStatus"] == "eligible"
    assert result["verified"]["conditions"] == []


# --- costs + ranking ------------------------------------------------------------

def test_costs_use_planning_rates_99_and_119():
    results = by_id(v.verified_results(student()))
    passau = results["de-passau-msc-computer-science"]["verified"]
    # (0 tuition + 134*4 semester fees + 11904*2 living) * Rs 99
    assert passau["totalProgrammeInr"] == round((134 * 4 + 11904 * 2) * 99)
    assert passau["perYearInr"] == round((134 * 2 + 11904) * 99)
    chester = results["uk-chester-msc-advanced-computer-science"]["verified"]
    # GBP 16,000 tuition + 9-month visa proof normalised to a year, x Rs 119
    assert chester["totalProgrammeInr"] == round((16000 + 10827 / 9 * 12) * 119)
    assert "EUR 1 = Rs 99" in passau["rateNote"]
    assert "GBP 1 = Rs 119" in passau["rateNote"]
    assert "24-25 Dec 2026" in passau["rateNote"]
    assert "CAD 1 = Rs 65" in passau["rateNote"]
    assert "AUD 1 = Rs 60" in passau["rateNote"]


def test_living_range_uses_midpoint_with_note():
    results = by_id(v.verified_results(student()))
    paderborn = results["de-paderborn-msc-computer-science"]["verified"]
    assert "midpoint" in paderborn["livingDisplay"]
    assert paderborn["totalProgrammeInr"] is not None


def test_unknown_cost_is_none_shown_unknown_and_sorted_last():
    results = v.verified_results(student())
    saarland = by_id(results)["de-saarland-msc-computer-science"]
    assert saarland["verified"]["totalProgrammeInr"] is None
    assert saarland["verified"]["perYearInr"] is None
    assert "unknown" in saarland["verified"]["totalProgrammeDisplay"].lower()
    assert saarland["budgetStatus"] != "within"
    # Within the same eligibility group, unknown totals come after known.
    unknown_rows = [r for r in results if r["budgetStatus"] == "unknown"]
    assert unknown_rows
    assert all(r["verified"]["totalProgrammeInr"] is None for r in unknown_rows)


def test_budget_first_order_within_eligibility():
    results = v.verified_results(student())
    order = {"eligible": 0, "conditional": 1, "undetermined": 2}
    assert [order[r["eligibilityStatus"]] for r in results] == sorted(
        order[r["eligibilityStatus"]] for r in results)
    conditional = [r for r in results if r["eligibilityStatus"] == "conditional"]
    budget_order = {"within": 0, "stretch": 1, "over": 2}
    ranks = [3 if r["verified"]["perYearInr"] is None
             else budget_order[r["budgetStatus"]] for r in conditional]
    assert ranks == sorted(ranks)
    # Exact-course programmes lead each budget group (batch 2 course
    # weighting); totals ascend inside the exact and adjacent groups.
    within_rows = [r for r in conditional if r["budgetStatus"] == "within"]
    assert [r["courseMatch"] for r in within_rows] == sorted(
        (r["courseMatch"] for r in within_rows),
        key=lambda m: 0 if m == "exact" else 1)
    for kind in ("exact", "adjacent"):
        totals = [r["verified"]["totalProgrammeInr"] for r in within_rows
                  if r["courseMatch"] == kind
                  and r["verified"]["totalProgrammeInr"] is not None]
        assert totals == sorted(totals)
    # Germany verified totals fit a Rs 25 lakh/year budget; UK do not.
    assert all(r["university"]["country"] == "Germany"
               for r in conditional if r["budgetStatus"] == "within")


def test_no_chance_or_fit_fields_anywhere():
    for result in v.verified_results(student()):
        assert set(result["verified"]) == VERIFIED_KEYS
        blob = str(result).lower()
        for banned in ("fitscore", "admissionchance", "chancepercent",
                       "pillar"):
            assert banned not in blob
        uni = result["university"]
        assert uni["qsRank"] is None
        assert uni["acceptanceRatePercent"] == 0
        assert uni["avgGradSalaryUsd"] == 0
        assert uni["placementRatePercent"] == 0
        assert uni["key"] == result["verified"]["programmeId"]
        assert uni["officialUrl"] == result["verified"]["sourceUrl"]


# --- service integration ---------------------------------------------------------

PAYLOAD = {
    "targetCourse": "Computer Science", "degreeLevel": "Master's",
    "preferredCountries": ["Germany", "United Kingdom"],
    "budgetText": "25 lakh", "homeCountry": "India",
    "gradingSystem": "Percentage", "gradingValue": "75",
    "intakeSession": "Fall 2027",
    "englishTests": {"IELTS Academic": 7.0},
    "workExperienceYears": "0", "backlogs": "0",
}


def test_search_prepends_verified_then_legacy():
    out = svc.search(PAYLOAD)
    assert out["verifiedCount"] == 60
    assert "verified programmes" in out["verifiedNote"]
    assert all("verified" in r for r in out["ranked"][:60])
    assert all("verified" not in r for r in out["ranked"][60:])
    assert not (SUSPENDED & {r["university"]["key"] for r in out["ranked"][:60]})
    assert out["nRanked"] >= 44


def test_search_outside_corridor_has_no_verified():
    out = svc.search({**PAYLOAD, "targetCourse": "MBA",
                      "preferredCountries": ["United Kingdom"]})
    assert out["verifiedCount"] == 0
    assert "France and Italy only" in out["verifiedNote"]
    assert all("verified" not in r for r in out["ranked"])


def test_verified_detail_roadmap_compare_and_suspended_hidden():
    key = "de-passau-msc-computer-science"
    detail = svc.university_detail(key, PAYLOAD)
    assert detail["result"]["verified"]["programmeId"] == key
    assert "_budgetRank" not in detail["result"]
    assert "sentimentScore" not in detail["digest"]
    roadmap = svc.admission_roadmap(key, PAYLOAD)
    assert roadmap["items"] and "%" not in roadmap["summary"]
    compared = svc.compare({**PAYLOAD, "keys": [key]})
    assert compared["results"][0]["verified"]["programmeId"] == key
    assert svc.university_detail("de-tum-msc-informatics", PAYLOAD) is None
