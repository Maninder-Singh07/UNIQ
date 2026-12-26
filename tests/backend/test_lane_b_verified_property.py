"""Lane B (PhD test lane): verified data integrity, eligibility,
budget and property/boundary tests.

Each test pins a defect found by auditing verified-programmes.json
against verified.py / university_service logic, or an invariant
that must hold for every record / boundary value. The headline
defects: APS + conflict conditions were appended after the
eligibility verdict and thrown away; 25 records with no published
grade floor passed the grade gate silently at any percent; a
missing German semester fee understated the per-year cost while
the total honestly said unknown.
"""
import copy
import json
import math
from pathlib import Path

import pytest

from src.backend.core import verified as v
from src.backend.services import university_service as svc

DATA = Path(v.DATA_PATH)


def student(**overrides):
    base = dict(
        target_course="Computer Science", degree_level="Master's",
        preferred_countries=[], budget_per_year_usd=10_000_000 / 86,
        home_country="India", grading_system="Percentage",
        grading_value=90, cgpa_percent=90, intake_session="Fall 2027",
        english_tests={"IELTS Academic": 8.0},
        ielts_band_scores={"listening": 8, "reading": 8,
                           "writing": 8, "speaking": 8},
        subject_credits={"computer_science": 200, "mathematics": 100,
                         "programming": 100, "thesis_project": 50},
        gre_score=330,
    )
    base.update(overrides)
    return base


def by_id(records=None):
    return {r["programme_id"]: r
            for r in (records or v.load_verified_programmes())}


@pytest.fixture(scope="module")
def strong_results():
    return v.verified_results(student())


# --- data integrity -----------------------------------------------------------

def test_header_metadata_matches_records():
    raw = json.loads(DATA.read_text(encoding="utf-8"))
    records = raw["programmes"]
    assert raw["count"] == len(records) == 133
    actual = {}
    for rec in records:
        actual[rec["country"]] = actual.get(rec["country"], 0) + 1
    assert raw["countries"] == actual
    assert sum(r["status"] == "verified" for r in records) == 126
    assert sum(r["status"] == "suspended" for r in records) == 7


def test_no_duplicate_programme_identity():
    records = v.load_verified_programmes()
    for key in (lambda r: r["programme_id"],
                lambda r: r["official_programme_url"],
                lambda r: (r["institution_name"].lower(),
                           r["programme_name"].lower())):
        seen = [key(r) for r in records]
        assert len(seen) == len(set(seen))


def test_null_load_bearing_fields_are_explicit_unknowns():
    for rec in v.load_verified_programmes():
        if rec["status"] != "verified":
            continue
        unknown_fields = {u.get("field") for u in rec["unknowns"]
                          if isinstance(u, dict)}
        for field in ("tuition_amount", "living_basis", "ielts_overall"):
            if rec.get(field) is None:
                assert field in unknown_fields, (rec["programme_id"], field)


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(tuition_amount=float("inf")),
    lambda r: r.update(tuition_amount=float("nan")),
    lambda r: r.update(tuition_amount=1_700_000),  # misplaced decimal
    lambda r: r.update(duration_months=float("inf")),
    lambda r: r.update(duration_months=0.1, duration_semesters=None),
    lambda r: r.update(duration_months=24, duration_semesters=12),
    lambda r: r.update(living_basis={"type": "x", "amount": "1500-900",
                                     "currency": "EUR",
                                     "period": "per-month"}),
    lambda r: r.update(
        official_programme_url="https://www.uni-passau.de@evil.example/x"),
    lambda r: r.update(degree="PhD"),
    lambda r: r.update(field="Underwater Basket Weaving"),
    lambda r: r.update(aps_required_india="yes"),
    lambda r: r.update(german_level_required=123),
    lambda r: r.update(intakes=[{"x": 1}]),
    lambda r: r.update(other_tests=[{"gre": 1}]),
    lambda r: r.update(subject_credit_rules=[
        {"area": 123, "ects_or_credits": "lots"}]),
    lambda r: r.update(unknowns=[{"nope": 1}]),
    lambda r: r.update(deposit_amount=None, deposit_currency="USD"),
    lambda r: r.update(tuition_amount=None, tuition_period="weekly"),
    lambda r: r.update(grade_rule={"system": "uk-class", "value": "2:2",
                                   "acceptance_rate": 50}),
])
def test_validation_rejects_lane_b_mutations(mutate):
    rec = copy.deepcopy(v.load_verified_programmes()[0])
    mutate(rec)
    assert v.validate_programme(rec)


def test_load_fails_closed_on_header_drift(tmp_path):
    raw = json.loads(DATA.read_text(encoding="utf-8"))
    raw["countries"]["Germany"] += 1
    path = tmp_path / "verified-programmes.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(v.VerifiedDataError):
        v.load_verified_programmes(path)


# --- APS / conflict / deposit: conditions must reach the verdict --------------

def test_aps_conflict_deposit_conditions_reach_every_card(strong_results):
    records = by_id()
    for result in strong_results:
        rec = records[result["university"]["key"]]
        conditions = result["verified"]["conditions"]
        if rec.get("aps_required_india") is True:
            assert any("APS certificate" in c for c in conditions), rec["programme_id"]
            assert result["eligibilityStatus"] == "conditional"
        if rec.get("country") == "Germany" \
                and rec.get("aps_required_india") in (None, "unknown"):
            assert any(c.startswith("APS:") for c in conditions), rec["programme_id"]
        if rec.get("conflict_note"):
            assert any("Source conflict" in c for c in conditions), rec["programme_id"]
            assert result["eligibilityStatus"] != "eligible"
        if rec.get("deposit_amount") is not None:
            assert any(c.startswith("Deposit:") for c in conditions), rec["programme_id"]


def test_eligible_means_no_conditions_at_all(strong_results):
    for result in strong_results:
        if result["eligibilityStatus"] == "eligible":
            assert result["verified"]["conditions"] == []
            assert result["conditionalNote"] == ""


# --- grade gate ----------------------------------------------------------------

def test_grade_gate_never_silent_at_low_percent():
    # At 40% every verified record must name a grade condition or
    # an undetermined note; 25 none-published records used to pass
    # silently because india_percent_rule="unknown" is truthy.
    for rec in v.load_verified_programmes():
        if rec["status"] != "verified":
            continue
        conditions, undetermined = [], []
        v._grade_gate(rec, 40, conditions, undetermined)
        assert conditions or undetermined, rec["programme_id"]


def test_grade_multi_threshold_rules_are_variant_conditions():
    records = by_id()
    # Trier: German 1.7 named fields / 1.4 otherwise. 86% is about
    # German 1.7, which must not silently clear the 1.4 variant.
    conditions, undetermined = [], []
    v._grade_gate(records["de-trier-msc-data-science"], 86,
                  conditions, undetermined)
    assert any("varies by background" in c for c in conditions)
    # Regina: 70% overall AND 75% CS average.
    conditions, undetermined = [], []
    v._grade_gate(records["ca-regina-msc-computer-science-thesis"], 72,
                  conditions, undetermined)
    assert any("more than one part" in c for c in conditions)
    # Twente: 70-75% range.
    conditions, undetermined = [], []
    v._grade_gate(records["nl-twente-msc-computer-science"], 72,
                  conditions, undetermined)
    assert any("more than one part" in c for c in conditions)
    # Saarland: 75% and top 10% of class.
    conditions, undetermined = [], []
    v._grade_gate(records["de-saarland-msc-computer-science"], 80,
                  conditions, undetermined)
    assert any("class-rank" in c for c in conditions)


def test_honours_dot_notation_parses():
    rec = copy.deepcopy(by_id()["uk-teesside-msc-computer-science"])
    rec.update(grade_rule={"system": "honours-class", "value": "2.1",
                           "note": None},
               india_percent_rule=None)
    conditions, undetermined = [], []
    v._grade_gate(rec, 55, conditions, undetermined)
    assert any("2:1" in c for c in conditions)
    conditions, undetermined = [], []
    v._grade_gate(rec, 65, conditions, undetermined)
    assert not conditions and not undetermined


def test_impossible_percent_is_unknown_not_a_pass():
    rec = by_id()["uk-teesside-msc-computer-science"]
    for bad in (150, float("inf"), float("nan"), -5):
        result = v.evaluate_programme(
            rec, student(cgpa_percent=0, grading_value=bad))
        assert result["eligibilityStatus"] != "eligible", bad


# --- costs and budget -----------------------------------------------------------

def test_cost_invariants_for_every_verified_record():
    for rec in v.load_verified_programmes():
        if rec["status"] != "verified":
            continue
        costs = v.programme_costs(rec)
        total, per_year = costs["totalProgrammeInr"], costs["perYearInr"]
        if total is not None and per_year is not None \
                and costs["durationYears"]:
            assert abs(per_year * costs["durationYears"] - total) \
                <= max(2, 0.01 * total), rec["programme_id"]
        if rec["country"] == "Germany" \
                and rec.get("tuition_amount") is not None \
                and rec.get("semester_fee_amount") is None:
            # Missing semester fee: per-year must be unknown too,
            # never an understated "within budget" figure.
            assert total is None and per_year is None, rec["programme_id"]


def test_unknown_cost_is_budget_unknown_never_within():
    records = by_id()
    for pid in ("de-goettingen-msc-applied-computer-science",
                "de-saarland-msc-computer-science",
                "ca-unb-mcsc-computer-science-coursework"):
        result = v.evaluate_programme(records[pid], student())
        assert result["budgetStatus"] == "unknown", pid


def test_budget_boundaries_exact_and_stretch_edge():
    rec = by_id()["uk-teesside-msc-computer-science"]
    costs = v.programme_costs(rec)
    per_year, total = costs["perYearInr"], costs["totalProgrammeInr"]
    # Yearly: a rupee budget round-trips through USD in the service
    # layer; exactly-equal must be "within", not float-error stretch.
    exact = v.evaluate_programme(
        rec, student(budget_per_year_usd=per_year / 86))
    assert exact["budgetStatus"] == "within"
    stretch_edge = v.evaluate_programme(
        rec, student(budget_per_year_usd=(per_year / 1.15) / 86))
    assert stretch_edge["budgetStatus"] == "stretch"
    over = v.evaluate_programme(
        rec, student(budget_per_year_usd=(per_year / 1.15 - 10_000) / 86))
    assert over["budgetStatus"] == "over"
    # Total basis boundaries.
    assert v.evaluate_programme(rec, student(
        budget_basis="total", total_budget_inr=total))["budgetStatus"] == "within"
    assert v.evaluate_programme(rec, student(
        budget_basis="total",
        total_budget_inr=total / 1.15))["budgetStatus"] == "stretch"
    assert v.evaluate_programme(rec, student(
        budget_basis="total",
        total_budget_inr=total / 1.15 - 10_000))["budgetStatus"] == "over"


def test_budget_status_monotonic_in_budget():
    rec = by_id()["uk-teesside-msc-computer-science"]
    order = {"within": 0, "stretch": 1, "over": 2, "unknown": 3}
    ranks = [order[v.evaluate_programme(
        rec, student(budget_per_year_usd=lakh * 100_000 / 86))["budgetStatus"]]
        for lakh in range(5, 80, 5)]
    assert ranks == sorted(ranks, reverse=True)


@pytest.mark.parametrize("bad_budget", [float("inf"), float("nan"), -100])
def test_non_finite_budget_never_within(bad_budget):
    rec = by_id()["uk-teesside-msc-computer-science"]
    result = v.evaluate_programme(
        rec, student(budget_per_year_usd=bad_budget))
    assert result["budgetStatus"] != "within"
    result = v.evaluate_programme(rec, student(
        budget_basis="total", total_budget_inr=bad_budget))
    assert result["budgetStatus"] != "within"


# --- English proof ---------------------------------------------------------------

def test_named_toefl_score_decides_over_equivalent_table():
    # Mannheim names TOEFL iBT >=72 beside an IELTS 6.0 floor; 72
    # converts to about IELTS 5.5 in the equivalent table.
    rec = by_id()["de-mannheim-msc-data-science"]
    result = v.evaluate_programme(
        rec, student(english_tests={"TOEFL iBT": 72},
                     ielts_band_scores={}))
    assert result["englishStatus"] == "met"
    assert "named TOEFL" in result["englishDetail"]


def test_other_english_proof_is_acknowledged_not_missing():
    rec = by_id()["uk-teesside-msc-computer-science"]
    result = v.evaluate_programme(
        rec, student(english_tests={"Duolingo English Test": 140},
                     ielts_band_scores={}))
    assert result["englishStatus"] == "missing"
    assert any("Duolingo" in c and "not confirmed" in c
               for c in result["verified"]["conditions"])
    assert not any("no IELTS, PTE or TOEFL score" in c
                   for c in result["verified"]["conditions"])
    assert result["fitLabel"] != "Needs English score"


def test_acceptance_regex_does_not_cross_entries():
    rec = {"other_tests": ["Pearson GSE >=76",
                           "MOI accepted only for listed countries"]}
    assert v._pte_acceptance(rec) == (None, False)
    rec = {"other_tests": ["PTE accepted"]}
    assert v._pte_acceptance(rec) == (None, True)


def test_ielts_monotonic_eligibility():
    rec = by_id()["de-bonn-msc-computer-science"]  # IELTS 7.0 floor
    statuses = [v.evaluate_programme(
        rec, student(english_tests={"IELTS Academic": score},
                     ielts_band_scores={}))["englishStatus"]
        for score in (5.5, 6.0, 6.5, 7.0, 7.5)]
    assert statuses == ["below", "below", "below", "met", "met"]


# --- GRE / other tests -------------------------------------------------------------

def test_invalid_gre_total_clears_nothing():
    rec = by_id()["de-saarland-msc-computer-science"]
    for gre in (0, 1, 200, 259, 341, 9999):
        conditions = []
        v._other_tests_gate(rec, {"gre_score": gre}, 90, conditions)
        assert any("GRE" in c for c in conditions), gre
    conditions = []
    v._other_tests_gate(rec, {"gre_score": 320}, 90, conditions)
    assert not conditions


def test_gre_section_minima_and_entrance_exemption_stay_named():
    records = by_id()
    # Bamberg 153V/164Q/4.0AW: a 330 total hides the section split.
    conditions = []
    v._other_tests_gate(records["de-bamberg-msc-international-software-systems-science"],
                        {"gre_score": 330}, 80, conditions)
    assert any("section scores" in c for c in conditions)
    # Darmstadt entrance exam with GRE exemption V155/Q165/AW3.5.
    conditions = []
    v._other_tests_gate(records["de-tu-darmstadt-msc-computer-science"],
                        {"gre_score": 330}, 90, conditions)
    assert any("Entrance condition" in c for c in conditions)


def test_grade_exemption_and_encouraged_gre_are_not_conditions():
    records = by_id()
    conditions = []
    v._other_tests_gate(records["de-paderborn-msc-computer-science"],
                        {"gre_score": 0}, 95, conditions)
    assert not conditions  # grade better than 1.8 exempts GRE/dMAT
    conditions = []
    v._other_tests_gate(records["ca-memorial-msc-computer-science-course"],
                        {"gre_score": 0}, 90, conditions)
    assert not conditions  # strongly encouraged, not required


def test_gate_only_rule_not_cleared_by_gre():
    rec = copy.deepcopy(by_id()["de-saarland-msc-computer-science"])
    rec["other_tests"] = ["Indian GATE score required"]
    conditions = []
    v._other_tests_gate(rec, {"gre_score": 330}, 90, conditions)
    assert conditions


# --- degree, intake, corridor -------------------------------------------------------

@pytest.mark.parametrize("degree", ["Bachelor's", "PhD", "Diploma"])
def test_wrong_degree_level_never_eligible(degree):
    rec = by_id()["uk-teesside-msc-computer-science"]
    result = v.evaluate_programme(rec, student(degree_level=degree))
    assert result["eligibilityStatus"] == "conditional"
    assert any(c.startswith("Degree level:") for c in
               result["verified"]["conditions"])


def test_intake_autumn_and_teaching_periods_match():
    records = by_id()
    german = records["de-passau-msc-computer-science"]  # winter/summer
    for intake in ("Autumn 2027", "Fall 2027"):
        result = v.evaluate_programme(german, student(intake_session=intake))
        assert not any(c.startswith("Intake:") for c in
                       result["verified"]["conditions"]), intake
    australian = records["au-tasmania-master-information-technology-and-systems"]
    result = v.evaluate_programme(australian,
                                  student(intake_session="Spring 2027"))
    assert not any(c.startswith("Intake:") for c in
                   result["verified"]["conditions"])
    result = v.evaluate_programme(german,
                                  student(intake_session="whenever"))
    assert any(c.startswith("Intake:") for c in
               result["verified"]["conditions"])


def test_corridor_aliases_canonicalise():
    assert v.is_corridor(student(degree_level="masters",
                                 target_course="computer science",
                                 preferred_countries=["germany"]))
    assert not v.is_corridor(student(degree_level="PhD"))
    germany = v.corridor_programmes(student(preferred_countries=["UK"]))
    assert germany and all(r["country"] == "United Kingdom"
                           for r in germany)


def test_ranking_is_permutation_invariant():
    records = v.load_verified_programmes()
    forward = [r["university"]["key"] for r in v.verified_results(
        student(preferred_countries=["Germany"]), programmes=records)]
    reversed_order = [r["university"]["key"] for r in v.verified_results(
        student(preferred_countries=["Germany"]),
        programmes=list(reversed(records)))]
    assert forward == reversed_order


def test_percent_monotonic_eligibility():
    # Leeds Beckett: second-class floor, no deposit/conflict, so a
    # rising percent moves conditional -> eligible and never back.
    rec = by_id()["uk-leeds-beckett-msc-advanced-computer-science"]
    order = {"eligible": 0, "undetermined": 1, "conditional": 2}
    ranks = [order[v.evaluate_programme(
        rec, student(cgpa_percent=pct, grading_value=pct))["eligibilityStatus"]]
        for pct in range(30, 101, 5)]
    assert ranks == sorted(ranks, reverse=True)
    assert ranks[0] == 2 and ranks[-1] == 0


# --- service layer --------------------------------------------------------------------

PAYLOAD = {
    "targetCourse": "Computer Science", "degreeLevel": "Master's",
    "preferredCountries": [], "budgetText": "25 lakh",
    "homeCountry": "India", "gradingSystem": "Percentage",
    "gradingValue": "90", "intakeSession": "Fall 2027",
    "englishTests": {"IELTS Academic": 8.0},
    "ieltsBandScores": {"listening": 8, "reading": 8,
                        "writing": 8, "speaking": 8},
}


def test_flat_gre_score_is_range_validated():
    for gre in (1, 200, 9999):
        profile = svc._student_from_payload({**PAYLOAD, "greScore": gre})
        assert profile.gre_score == 0, gre
    profile = svc._student_from_payload({**PAYLOAD, "greScore": 320})
    assert profile.gre_score == 320


def test_search_returns_every_verified_programme():
    out = svc.search(PAYLOAD)
    shown_verified = [r for r in out["ranked"] if "verified" in r]
    assert out["verifiedCount"] == 126
    assert len(shown_verified) == out["verifiedCount"]


def test_detail_wrong_degree_and_bad_grade_not_eligible():
    key = "uk-teesside-msc-computer-science"
    detail = svc.university_detail(key, {**PAYLOAD, "degreeLevel": "PhD"})
    assert detail["result"]["eligibilityStatus"] != "eligible"
    detail = svc.university_detail(key, {**PAYLOAD, "gradingValue": "150"})
    assert detail["result"]["eligibilityStatus"] != "eligible"
