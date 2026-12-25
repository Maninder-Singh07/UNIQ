"""Batch 2 backend lane: body cap/422, synthesized reasons, verified
course-field weighting, PTE/backlogs wording, total-budget basis."""
import pytest
from fastapi.testclient import TestClient

from src.backend.api.middleware import MAX_BODY_BYTES
from src.backend.api.routes import app
from src.backend.core import models as m
from src.backend.core import verified as v
from src.backend.services import university_service as s

BASE = {"degreeLevel": "Master's",
        "preferredCountries": ["Germany", "United Kingdom"],
        "budgetText": "25 lakh", "homeCountry": "India",
        "gradingSystem": "Percentage", "gradingValue": "85",
        "intakeSession": "Fall 2027",
        "englishTests": {"IELTS Academic": 7.5}, "backlogs": "0"}


def verified_rows(out):
    return [r for r in out["ranked"] if "verified" in r]


# --- 1. body cap, 422 echo, payload item caps -------------------------------

def test_body_over_256kb_is_413():
    c = TestClient(app)
    r = c.post("/api/search", json={"targetCourse": "Computer Science",
                                    "extra": "x" * (MAX_BODY_BYTES + 1)})
    assert r.status_code == 413
    assert "too large" in r.text


def test_422_never_echoes_input_and_stays_small():
    c = TestClient(app)
    secret = "y" * 5000
    r = c.post("/api/search", json={"targetCourse": "Computer Science",
                                    "priorityNote": secret})
    assert r.status_code == 422
    assert secret not in r.text and "input" not in r.text
    assert len(r.content) < 2048
    assert r.json()["detail"][0]["loc"] == ["body", "priorityNote"]


@pytest.mark.parametrize("payload", [
    {"preferredCountries": ["z" * 500]},
    {"preferredCountries": ["Germany"] * 21},
    {"englishTests": {f"Test {i}": 7 for i in range(21)}},
    {"englishTests": {"k" * 100: 7}},
    {"englishTests": {"IELTS Academic": "7" * 100}},
    {"keys": ["k" * 500]},
    {"rankedKeys": ["k" * 500]},
    {"budgetText": "9" * 500},
    {"unknownExtra": "x" * 5000},
    {"unknownExtra": ["x"] * 100},
])
def test_search_payload_item_sizes_capped(payload):
    c = TestClient(app)
    r = c.post("/api/search", json={"targetCourse": "Computer Science",
                                    **payload})
    assert r.status_code == 422
    assert len(r.content) < 2048


# --- 2. synthesized legacy reasons/headlines --------------------------------

BANNED_PHRASES = ["top employers", "earn while you learn",
                  "funding available", "offers your target intake",
                  "built-in co-op", "placement looks strong",
                  "graduate placement", "starting salaries",
                  "formal co-op", "high placement rate",
                  "scholarships offered", "acceptance)"]


def test_legacy_reasons_headline_carry_no_synthesized_fact():
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "preferredCountries": ["USA"],
                    "wantsScholarship": True,
                    "priorityFocus": "Internship / co-op opportunities"})
    assert out["ranked"]
    for row in out["ranked"][:25]:
        blob = " ".join([row["headline"], *row["reasons"],
                         *row["risks"], *row["strengths"]]).lower()
        for phrase in BANNED_PHRASES:
            assert phrase not in blob, (phrase, row["university"]["name"])
        assert row["university"]["internshipSupport"] is False
        assert "rough-guidance" in row["headline"]
    # Intake reason, when present, is labelled unverified.
    intake_reasons = [r for row in out["ranked"] for r in row["reasons"]
                      if "intake pattern" in r.lower()]
    assert intake_reasons
    assert all("unverified" in r for r in intake_reasons)


def test_legacy_narrative_helpers_invent_nothing():
    student = s._student_from_payload({**BASE, "targetCourse": "Computer Science",
                                       "preferredCountries": ["USA"]})
    uni = m.strict_filter(student, allow_broader=False)[0]
    result = m.score_one(uni, student)
    blob = (m.generate_why_choose(result, student) + " "
            + " ".join(m.generate_pros_cons(uni)[0])
            + " " + " ".join(m.generate_pros_cons(uni)[1])).lower()
    for phrase in BANNED_PHRASES:
        assert phrase not in blob
    assert "not verified" in blob or "not been checked" in blob
    digest = m.generate_review_digest(uni)
    assert digest.approx_signals == 0 and digest.praised == []


# --- 3. verified course-field filter/weighting ------------------------------

def test_verified_lists_differ_by_course_and_label_adjacent():
    lists = {}
    for course in ("Computer Science", "Data Science", "Cybersecurity",
                   "Artificial Intelligence"):
        out = s.search({**BASE, "targetCourse": course})
        rows = verified_rows(out)
        lists[course] = [r["university"]["key"] for r in rows]
        assert out["verifiedCount"] == 44
        assert out["verifiedExactCount"] + out["verifiedAdjacentCount"] == 44
        for row in rows:
            assert row["courseMatch"] in ("exact", "adjacent")
            assert row["verified"]["courseMatch"] == row["courseMatch"]
            if row["courseMatch"] == "adjacent":
                assert "Adjacent course" in row["courseMatchNote"]
                assert course in row["courseMatchNote"]
    assert len({tuple(v) for v in lists.values()}) == 4
    # The one exact programme leads its budget group, not Cyber for DS.
    ds = verified_rows(s.search({**BASE, "targetCourse": "Data Science"}))
    assert ds[0]["university"]["key"] == \
        "de-ovgu-magdeburg-msc-data-knowledge-engineering"
    assert ds[0]["courseMatch"] == "exact"
    cyber = verified_rows(s.search({**BASE, "targetCourse": "Cybersecurity"}))
    assert cyber[0]["university"]["key"] == "de-btu-cottbus-msc-cyber-security"
    cs = verified_rows(s.search({**BASE, "targetCourse": "Computer Science"}))
    assert cs[0]["courseMatch"] == "exact"
    assert sum(r["courseMatch"] == "exact" for r in cs) == 33


def test_canonical_field_normalises_data_variants():
    recs = {r["programme_id"]: r for r in v.load_verified_programmes()}
    assert v.canonical_field(
        recs["uk-hertfordshire-msc-computer-science"]) == "Computer Science"
    assert v.canonical_field(
        recs["uk-sheffield-hallam-msc-artificial-intelligence"]) == \
        "Artificial Intelligence"
    assert v.course_match(recs["de-btu-cottbus-msc-cyber-security"],
                          "Data Science")[0] == "adjacent"


# --- 4. PTE alias, backlogs, conditional wording ----------------------------

@pytest.mark.parametrize("alias", ["PTE", "PTE Academic", "Pearson PTE"])
def test_pte_only_profile_is_english_proof_not_missing(alias):
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "englishTests": {alias: 76}})
    rows = {r["university"]["key"]: r for r in verified_rows(out)}
    bonn = rows["de-bonn-msc-computer-science"]  # names PTE 76 officially
    assert bonn["englishStatus"] == "met"
    assert "PTE 76" in bonn["englishDetail"]
    assert not any("no IELTS" in c for c in bonn["verified"]["conditions"])
    passau = rows["de-passau-msc-computer-science"]  # PTE not named
    assert passau["englishStatus"] == "met"
    assert any("PTE acceptance is not named" in c
               for c in passau["verified"]["conditions"])
    assert passau["eligibilityStatus"] == "conditional"
    assert passau["fitLabel"] == "Verified, conditions to meet"
    assert "PTE acceptance is not named" in passau["conditionalNote"]


def test_pte_below_named_threshold_and_below_floor():
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "englishTests": {"PTE": 65}})  # about IELTS 7.0
    rows = {r["university"]["key"]: r for r in verified_rows(out)}
    bonn = rows["de-bonn-msc-computer-science"]  # floor 7.0, names PTE 76
    assert any("names PTE 76" in c for c in bonn["verified"]["conditions"])
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "englishTests": {"PTE": 50}})  # about IELTS 6.0
    rows = {r["university"]["key"]: r for r in verified_rows(out)}
    assert rows["de-bonn-msc-computer-science"]["englishStatus"] == "below"


@pytest.mark.parametrize("score", [9, 91, 99, "99"])
def test_pte_out_of_range_rejected(score):
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "englishTests": {"PTE": score}})
    assert out["ranked"] == []
    assert "PTE Academic score must be between 10 and 90" in out["courseNote"]


def test_backlogs_conditional_note_never_hard_reject():
    clean = verified_rows(s.search({**BASE, "targetCourse": "Computer Science"}))
    assert not any("Backlogs:" in c for r in clean
                   for c in r["verified"]["conditions"])
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "backlogs": "3"})
    rows = verified_rows(out)
    assert rows and all(
        any("Backlogs: you reported 3" in c
            and "does not publish a backlog rule" in c
            and "not a rejection" in c
            for c in r["verified"]["conditions"]) for r in rows)
    assert all(r["eligibilityStatus"] == "conditional" for r in rows)
    # Legacy rows: conditional note too, never excluded for backlogs.
    legacy = s.search({**BASE, "targetCourse": "Computer Science",
                       "preferredCountries": ["USA"], "backlogs": 5})
    assert legacy["ranked"]
    assert all(r["eligibilityStatus"] != "eligible"
               for r in legacy["ranked"][:10])
    assert any("Backlogs:" in r["conditionalNote"]
               for r in legacy["ranked"][:10])


# --- 5. total-budget basis ----------------------------------------------------

def test_total_budget_compares_whole_programme_cost():
    yearly = verified_rows(s.search(
        {**BASE, "targetCourse": "Computer Science",
         "budgetText": "15 lakh"}))
    assert yearly[0]["budgetStatus"] == "within"  # ~Rs 11.6L/yr Germany
    out = s.search({**BASE, "targetCourse": "Computer Science",
                    "budgetText": "15 lakh", "budgetBasis": "total",
                    "totalBudgetInr": 1_500_000})
    rows = verified_rows(out)
    assert out["budgetBasis"] == "total"
    assert out["totalBudgetInr"] == 1_500_000
    assert "Budget basis: total" in out["budgetBasisNote"]
    germany = [r for r in rows if r["university"]["country"] == "Germany"
               and r["verified"]["totalProgrammeInr"]]
    assert germany and all(r["budgetStatus"] == "over" for r in germany)
    assert all("total budget" in r["budgetNote"] for r in germany)
    assert all(r["budgetBasis"] == "total" for r in rows)


def test_total_budget_from_budget_text_and_unknown_duration_assumption():
    out = s.search({**BASE, "targetCourse": "Artificial Intelligence",
                    "budgetText": "30 lakh", "budgetBasis": "total"})
    assert out["totalBudgetInr"] == 3_000_000
    rows = {r["university"]["key"]: r for r in verified_rows(out)}
    # Sheffield Hallam: duration/total unknown -> 2-year assumption labelled.
    sheffield = rows["uk-sheffield-hallam-msc-artificial-intelligence"]
    assert "2-year duration is assumed" in sheffield["budgetNote"]
    # Known-duration Germany AI programme: no assumption label.
    bremen = rows["de-bremen-msc-artificial-intelligence-intelligent-systems"]
    assert "assumed" not in bremen["budgetNote"]
    assert bremen["budgetStatus"] == "within"  # total under Rs 30L


@pytest.mark.parametrize("payload,note", [
    ({"budgetBasis": "monthly"}, "must be 'yearly' or 'total'"),
    ({"budgetBasis": "total", "totalBudgetInr": 100}, "between Rs 50,000"),
    ({"budgetBasis": "total", "totalBudgetInr": 999_000_000},
     "between Rs 50,000"),
    ({"budgetBasis": "total", "totalBudgetInr": -5, "budgetText": ""},
     "total budget"),
])
def test_total_budget_validation(payload, note):
    out = s.search({**BASE, "targetCourse": "Computer Science", **payload})
    assert out["ranked"] == []
    assert note in out["courseNote"]


def test_yearly_default_backward_compatible_and_validate_basis():
    out = s.search({**BASE, "targetCourse": "Computer Science"})
    assert out["budgetBasis"] == "yearly" and out["totalBudgetInr"] is None
    assert "Budget basis: yearly" in out["budgetBasisNote"]
    val = s.validate_profile({"budgetText": "25 lakh",
                              "budgetBasis": "total",
                              "homeCountry": "India"})
    assert val["budget"]["ok"] and val["budget"]["basis"] == "total"
    assert val["budget"]["totalBudgetInr"] == 2_500_000
    assert "total for the whole course" in val["budget"]["note"]
    val = s.validate_profile({"budgetText": 2500000, "homeCountry": "India",
                              "gradingSystem": "Percentage",
                              "gradingValue": 75})
    assert val["budget"]["ok"] and val["academic"]["ok"]
