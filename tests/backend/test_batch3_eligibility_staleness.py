"""Batch 3: band/credit inputs clear named gates; staleness downgrades."""
import copy
from datetime import date

from src.backend.core import verified as v
from src.backend.core.models import StudentProfile
from src.backend.services import university_service as svc


def student(**overrides):
    base = dict(
        target_course="Computer Science", degree_level="Master's",
        preferred_countries=["Germany", "United Kingdom"],
        budget_per_year_usd=2_500_000 / 86, home_country="India",
        grading_system="Percentage", grading_value=85, cgpa_percent=85,
        intake_session="Fall 2027",
        english_tests={"IELTS Academic": 7.5},
    )
    base.update(overrides)
    return StudentProfile(**base)


def rec_with(**overrides):
    rec = copy.deepcopy(next(
        r for r in v.load_verified_programmes() if r["status"] == "verified"))
    rec.update(overrides)
    return rec


BANDS = {"listening": 7.0, "reading": 7.0, "writing": 6.5, "speaking": 7.0}


def test_bands_clear_subscore_minimum():
    rec = rec_with(ielts_overall=6.5, ielts_subscore_min=6.0,
                   subject_credit_rules=[], german_level_required="none",
                   language_of_instruction="english", other_tests=[],
                   background_required="computing", conversion_course=False)
    out = v.evaluate_programme(rec, student(ielts_band_scores=BANDS))
    assert not any("subscore" in c.lower() for c in out["verified"]["conditions"])


def test_band_below_minimum_named_and_partial_asks_missing():
    rec = rec_with(ielts_overall=6.5, ielts_subscore_min=6.0)
    low = v.evaluate_programme(rec, student(
        ielts_band_scores={**BANDS, "writing": 5.5}))
    assert any("writing 5.5" in c for c in low["verified"]["conditions"])
    partial = v.evaluate_programme(rec, student(
        ielts_band_scores={"listening": 7.0}))
    assert any("reading" in c and "subscore" in c.lower()
               for c in partial["verified"]["conditions"])


def test_credits_clear_only_mapped_rules():
    rec = rec_with(subject_credit_rules=[
        {"area": "mathematics", "ects_or_credits": 18, "note": "CP"}])
    out = v.evaluate_programme(rec, student(subject_credits={"mathematics": 24}))
    assert not any("Subject-credit" in c for c in out["verified"]["conditions"])
    below = v.evaluate_programme(rec, student(subject_credits={"mathematics": 10}))
    assert any("below the published minimum" in c
               for c in below["verified"]["conditions"])
    unmapped = rec_with(subject_credit_rules=[
        {"area": "guide areas", "ects_or_credits": None, "note": "minima"}])
    out2 = v.evaluate_programme(unmapped, student(
        subject_credits={"mathematics": 99, "computer_science": 99}))
    assert any("Subject-credit" in c for c in out2["verified"]["conditions"])


def test_stale_record_downgraded_not_eligible():
    rec = rec_with(next_recheck_due="2026-01-01", last_verified_on="2025-12-01", ielts_subscore_min=None,
                   subject_credit_rules=[], german_level_required="none",
                   language_of_instruction="english", other_tests=[],
                   background_required="computing", conversion_course=False,
                   grade_rule={"system": "none-published", "value": None},
                   india_percent_rule=None)
    fresh = v.evaluate_programme(rec, student(), today=date(2025, 12, 31))
    assert fresh["verified"]["stale"] is False
    stale = v.evaluate_programme(rec, student(), today=date(2026, 6, 1))
    assert stale["verified"]["stale"] is True
    assert stale["eligibilityStatus"] != "eligible"
    assert any("Recheck overdue" in c for c in stale["verified"]["conditions"])
    assert v.is_stale({"next_recheck_due": None}) is True
    assert v.is_stale({"next_recheck_due": "not-a-date"}) is True


def test_eligible_state_reachable_strong_profile():
    results = v.verified_results(student(
        ielts_band_scores=BANDS,
        subject_credits={"computer_science": 120, "mathematics": 40,
                         "programming": 60, "thesis_project": 20}))
    assert any(r["eligibilityStatus"] == "eligible" for r in results)


def test_payload_bands_and_credits_plumbed_and_sanitised():
    payload = {
        "targetCourse": "Computer Science", "degreeLevel": "Master's",
        "preferredCountries": ["Germany"], "budgetText": "25 lakh",
        "homeCountry": "India", "gradingSystem": "Percentage",
        "gradingValue": "85", "intakeSession": "Fall 2027",
        "englishTests": {"IELTS Academic": 7.5},
        "ieltsBandScores": {**BANDS, "writing": "6.5", "bogus": 9, "reading": 99},
        "subjectCredits": {"mathematics": "24", "evil": 500, "programming": 9999},
    }
    profile = svc._student_from_payload(payload)
    assert profile.ielts_band_scores == {
        "listening": 7.0, "writing": 6.5, "speaking": 7.0}
    assert profile.subject_credits == {"mathematics": 24.0}


def test_gate_open_without_auth_storage_consent_refuses_boot(monkeypatch):
    from src.backend.config.settings import Settings
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "x" * 48)
    monkeypatch.setenv("UNIQ_API_KEY", "test-key")
    monkeypatch.setenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", "true")
    for name in ("UNIQ_JWKS_URL", "UNIQ_JWT_AUDIENCE", "UNIQ_JWT_ISSUER",
                 "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY",
                 "UNIQ_CONSENT_NOTICE_VERSION"):
        monkeypatch.delenv(name, raising=False)
    try:
        Settings().validate_production()
        raise AssertionError("gate-open boot should refuse")
    except RuntimeError as exc:
        assert "UNIQ_JWKS_URL" in str(exc)


def test_require_user_id_and_ownership_fail_closed(monkeypatch):
    from fastapi import HTTPException
    from src.backend.core import security
    monkeypatch.delenv("UNIQ_JWKS_URL", raising=False)
    for call in (lambda: security.require_user_id(None),
                 lambda: security.check_ownership("student-a", None),
                 lambda: security.check_ownership("student-a", "student-b")):
        try:
            call()
            raise AssertionError("should fail closed")
        except HTTPException as exc:
            assert exc.status_code in (401, 403)
    security.check_ownership("student-a", "student-a")  # exact owner passes


def test_demo_applicants_and_scholarship_match_beta_gated(monkeypatch):
    from fastapi.testclient import TestClient
    from src.backend.api.routes import app
    monkeypatch.delenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", raising=False)
    monkeypatch.delenv("UNIQ_API_KEY", raising=False)
    monkeypatch.delenv("SOP_API_KEY", raising=False)
    c = TestClient(app)
    assert c.get("/api/v1/verify/applications").status_code == 403
    assert c.post("/api/v1/scholarships/match",
                  json={"profile": {}}).status_code == 403
