"""Free wins: readiness score, scholarship matching, SOP evidence,
one-profile-every-application + verified badge."""
from datetime import date

from fastapi.testclient import TestClient

from src.backend.api.routes import app
from src.backend.modules.free_wins.profile import (
    gpa_percent, normalize_profile, profile_completeness,
    profile_fingerprint)
from src.backend.modules.free_wins.readiness import (
    compute_readiness, evaluate_applications, verified_badge)
from src.backend.modules.free_wins.scholarships import (
    catalogue, match_scholarships)
from src.backend.modules.free_wins.sop_evidence import check_sop_evidence

TODAY = date(2026, 12, 22)

FULL_PROFILE = {
    "fullName": "Test Student",
    "targetCourse": "Data Science",
    "degreeLevel": "Master's",
    "preferredCountries": ["United Kingdom", "Germany"],
    "homeCountry": "India",
    "gradingSystem": "CGPA (10-point)",
    "gradingValue": 8.4,
    "budgetText": "30 lakh",
    "intakeSession": "Fall 2027",
    "wantsScholarship": True,
    "financialNeed": True,
    "workExperienceYears": 1,
    "englishTests": {"IELTS Academic": 6.0},
    "current_education": "BCA, CGPA 8.4/10",
    "research_or_projects": "Hostel mess app serving 1200 students; "
                            "feedback response rose from 18% to 41%",
    "work_experience": "Interned at a campus IT helpdesk for 6 months",
    "knowledge_gap": "distributed systems and statistical learning",
    "career_goals_short_term": "Data analyst role",
}


# --- profile -------------------------------------------------------------

def test_profile_normalisation_and_completeness():
    profile = normalize_profile(FULL_PROFILE)
    assert profile["target_course"] == "Data Science"
    assert gpa_percent(profile) == 79.8  # 8.4 CGPA x 9.5
    completeness = profile_completeness(profile)
    assert completeness["score"] == 100
    assert completeness["missing"] == []
    empty = profile_completeness(normalize_profile({}))
    assert empty["score"] == 0 and empty["missing"][0]["weight"] >= 12


def test_gpa_percent_rejects_mislabelled_scores():
    assert gpa_percent({"grading_system": "Percentage",
                        "grading_value": 8.4}) is None
    assert gpa_percent({"grading_system": "GPA (4-point)",
                        "grading_value": 3.5}) == 87.5


def test_fingerprint_stable_and_sensitive():
    a = profile_fingerprint(normalize_profile(FULL_PROFILE))
    b = profile_fingerprint(normalize_profile(dict(FULL_PROFILE)))
    assert a == b
    changed = dict(FULL_PROFILE, gradingValue=7.0)
    assert profile_fingerprint(normalize_profile(changed)) != a


# --- readiness -----------------------------------------------------------

def test_readiness_breakdown_two_docs_missing_ielts_half_short():
    """Claude-input example style: concrete gaps, not vague deductions."""
    result = compute_readiness(
        FULL_PROFILE,
        documents=[{"type": "passport", "status": "verified"},
                   {"type": "sop", "status": "verified"}],
        required_documents=["passport", "sop", "transcripts",
                            "financial proof"],
        sop={"score": 80, "unsupported_claims": 0},
        deadline="2027-03-01",
        english_requirement={"test": "IELTS", "required": 6.5},
        today=TODAY)
    assert 0 <= result["score"] <= 100
    assert result["components"]["documents"]["score"] == 50
    assert result["components"]["documents"]["missing"] == [
        "transcripts", "financial proof"]
    assert any("2 required documents missing: transcripts, "
               "financial proof" in b for b in result["blockers"])
    assert any("IELTS 6 is 0.5 below the 6.5 requirement" in b
               for b in result["blockers"])
    assert result["english_gap"]["short_by"] == 0.5
    assert not result["can_submit"]
    weights = sum(c["weight"] for c in result["components"].values())
    assert weights == 100


def test_readiness_perfect_package_and_badge():
    result = compute_readiness(
        {**FULL_PROFILE, "englishTests": {"IELTS Academic": 7.0}},
        documents=[{"type": "passport", "status": "verified"},
                   {"type": "transcripts", "status": "verified"}],
        required_documents=["passport", "transcripts"],
        sop={"score": 85, "unsupported_claims": 0},
        deadline="2027-06-01",
        english_requirement={"test": "IELTS", "required": 6.5},
        today=TODAY)
    assert result["score"] >= 95 and result["can_submit"]
    badge = verified_badge(result)
    assert badge["level"] == "verified" and badge["unmet"] == []
    assert "not issued or endorsed by any university" in badge["note"]


def test_badge_withheld_names_unmet_criteria():
    result = compute_readiness(
        FULL_PROFILE,
        documents=[{"type": "passport", "status": "uploaded"}],
        required_documents=["passport", "transcripts"],
        sop={"score": 90, "unsupported_claims": 2},
        deadline=None, today=TODAY)
    badge = verified_badge(result)
    assert badge["level"] == "none"
    assert any("document" in u for u in badge["unmet"])
    assert any("unsupported" in u for u in badge["unmet"])
    # Unsupported SOP claims cap the SOP component however good it reads.
    assert result["components"]["sop"]["score"] == 50


def test_deadline_passed_and_unknown_inputs_score_honestly():
    past = compute_readiness(FULL_PROFILE, deadline="2026-12-01",
                             today=TODAY)
    assert past["components"]["deadline"]["score"] == 0
    assert any("Deadline passed" in b for b in past["blockers"])
    unknown = compute_readiness({}, today=TODAY)
    assert unknown["score"] < 20
    assert unknown["components"]["documents"]["score"] == 0
    assert unknown["components"]["sop"]["score"] == 0


def test_one_profile_every_application_same_fingerprint():
    out = evaluate_applications(FULL_PROFILE, [
        {"id": "a1", "university": "Uni A", "deadline": "2027-06-01",
         "documents": [{"type": "passport", "status": "verified"}],
         "required_documents": ["passport"],
         "sop": {"score": 80, "unsupported_claims": 0}},
        {"id": "a2", "university": "Uni B", "deadline": "2026-12-25",
         "documents": [], "required_documents": ["passport"],
         "sop": None},
    ], today=TODAY)
    prints = {a["readiness"]["profile_fingerprint"]
              for a in out["applications"]}
    assert prints == {out["profile_fingerprint"]}
    assert out["applications"][0]["rank"] == 1
    assert out["applications"][1]["rank"] == 2
    assert out["profile_completeness"]["score"] == 100


# --- scholarships --------------------------------------------------------

def test_scholarship_matching_country_degree_gpa_need():
    out = match_scholarships(FULL_PROFILE)
    names = [m["name"] for m in out["matches"]]
    assert "Chevening Scholarship" in names
    assert "DAAD Scholarships" in names
    # Hard gates: no PhD-only or wrong-country schemes leak through.
    assert "Vanier Canada Graduate Scholarships" not in names
    assert all("United Kingdom" in m["destination_countries"]
               or "Germany" in m["destination_countries"]
               or any("EU" in c for c in m["destination_countries"])
               for m in out["matches"])
    top = out["matches"][0]
    assert top["match_score"] >= out["matches"][-1]["match_score"]
    assert top["reasons"] and top["source_url"].startswith("https://")
    assert "not official cutoffs" in out["source_note"]
    assert any("official country list" in g
               for m in out["matches"] for g in m["gaps"])


def test_scholarship_low_gpa_flagged_not_hidden():
    weak = {**FULL_PROFILE, "gradingValue": 6.0}  # ~57%
    out = match_scholarships(weak)
    chevening = next(m for m in out["matches"]
                     if m["name"] == "Chevening Scholarship")
    assert any("below the indicative" in g for g in chevening["gaps"])


def test_scholarship_catalogue_honesty():
    cat = catalogue()
    assert cat["count"] >= 15
    for sch in cat["scholarships"]:
        assert sch["source_url"].startswith("https://")
        assert "amount" not in sch and "deadline" not in sch


# --- SOP evidence --------------------------------------------------------

SOP = (
    "My hostel mess app served 1200 students and feedback response "
    "rose from 18% to 41%. "
    "I won the National Robotics Championship in 2024 with my team. "
    "I aim to specialise in distributed systems during my master's. "
    "At the University of Melbourne, the Master of Data Science fits "
    "the gap my mess app exposed."
)


def test_sop_evidence_maps_supported_and_flags_unsupported():
    out = check_sop_evidence(
        SOP, FULL_PROFILE,
        target={"university_name": "University of Melbourne",
                "course_name": "Master of Data Science"})
    by_status = {}
    for claim in out["claims"]:
        by_status.setdefault(claim["status"], []).append(claim)
    supported = by_status["supported"][0]
    assert "1200" in supported["claim"]
    assert any(e["fact_id"] == "research_or_projects"
               for e in supported["evidence"])
    assert any("Robotics" in c for c in out["unsupported_claims"])
    assert by_status["opinion"], "aspirational sentence must not be flagged"
    assert 0 < out["summary"]["evidence_coverage_percent"] < 100
    assert "not that the claim was independently verified" in out["note"]


def test_sop_evidence_contradiction_merged_from_reader_checks():
    out = check_sop_evidence(
        "I completed my BCA with a CGPA of 9.9/10 at my college.",
        FULL_PROFILE,
        target={"university_name": "University of Melbourne",
                "course_name": "Master of Data Science"})
    assert out["summary"]["contradictions"], out["summary"]


def test_sop_evidence_empty_and_clean():
    empty = check_sop_evidence("", FULL_PROFILE)
    assert empty["claims"] == []
    clean = check_sop_evidence(
        "The mess app served 1200 students across the hostel.",
        FULL_PROFILE)
    assert clean["summary"]["unsupported"] == 0


# --- API -----------------------------------------------------------------

client = TestClient(app)


def test_api_endpoints():
    r = client.get("/api/v1/free-wins/health")
    assert r.status_code == 200

    r = client.post("/api/v1/readiness", json={
        "profile": FULL_PROFILE,
        "documents": [{"type": "passport", "status": "verified"}],
        "required_documents": ["passport", "transcripts", "financial proof"],
        "sop": {"score": 80, "unsupported_claims": 0},
        "deadline": "2027-03-01",
        "english_requirement": {"test": "IELTS", "required": 6.5},
        "today": "2026-12-22"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert any("2 required documents missing" in b
               for b in body["blockers"])
    assert body["badge"]["level"] in ("none", "ready", "verified")

    r = client.post("/api/v1/applications/evaluate", json={
        "profile": FULL_PROFILE, "today": "2026-12-22",
        "applications": [{"id": "a1", "deadline": "2027-06-01",
                          "documents": [],
                          "required_documents": ["passport"]}]})
    assert r.status_code == 200, r.text
    assert r.json()["applications"][0]["application_id"] == "a1"

    r = client.post("/api/v1/scholarships/match",
                    json={"profile": FULL_PROFILE, "limit": 5})
    assert r.status_code == 200, r.text
    assert 0 < len(r.json()["matches"]) <= 5

    r = client.get("/api/v1/scholarships")
    assert r.status_code == 200 and r.json()["count"] >= 15

    r = client.post("/api/v1/sop/evidence-check", json={
        "sop_text": SOP, "profile": FULL_PROFILE,
        "target": {"university_name": "University of Melbourne",
                   "course_name": "Master of Data Science"}})
    assert r.status_code == 200, r.text
    assert r.json()["unsupported_claims"]


def test_api_validation_rejects_bad_types():
    r = client.post("/api/v1/readiness",
                    json={"sop": {"score": 500}})
    assert r.status_code == 422
    r = client.post("/api/v1/sop/evidence-check",
                    json={"sop_text": "x" * 30001})
    assert r.status_code == 422
