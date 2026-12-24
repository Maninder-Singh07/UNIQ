"""Batch 4: credits allowlist, band half-steps, PTE/TOEFL wording,
staleness split, eligible wording."""
from datetime import date

import pytest
from pydantic import ValidationError

from src.backend.api.routes import ProfilePayload
from src.backend.core.models import StudentProfile
from src.backend.core.verified import (
    evaluate_programme, load_verified_programmes, stale_reason)


def _rec(**over):
    rec = dict(load_verified_programmes()[0])
    rec.update(over)
    return rec


def _student(**over):
    base = {"target_course": "Computer Science", "cgpa_percent": 85,
            "grading_system": "Percentage", "grading_value": 85,
            "english_tests": {"IELTS": 7.5},
            "ielts_band_scores": {"listening": 7.5, "reading": 7.5,
                                  "writing": 7.0, "speaking": 7.5},
            "subject_credits": {}, "backlogs": 0,
            "budget_basis": "yearly", "budget_per_year_usd": 100000,
            "intake_session": "Fall 2027", "degree_level": "Master's",
            "home_country": "India", "preferred_countries": ["Germany"]}
    base.update(over)
    return StudentProfile(**base)


def test_credits_allowlist_rejects_unknown_key():
    with pytest.raises(ValidationError):
        ProfilePayload(subjectCredits={"alchemy": 30})
    ok = ProfilePayload(subjectCredits={"mathematics": 30})
    assert ok.subjectCredits == {"mathematics": 30}


def test_band_half_steps_enforced_at_api():
    with pytest.raises(ValidationError):
        ProfilePayload(ieltsBandScores={"writing": 6.53})
    with pytest.raises(ValidationError):
        ProfilePayload(ieltsBandScores={"dancing": 6.5})
    assert ProfilePayload(
        ieltsBandScores={"writing": 6.5}).ieltsBandScores == {"writing": 6.5}


def test_non_half_step_band_not_proof():
    rec = _rec(ielts_overall=6.5, ielts_subscore_min=6.0,
               subject_credit_rules=[], german_level_required="none",
               language_of_instruction="english", background_required="any",
               conversion_course=False, other_tests=[],
               next_recheck_due="2099-01-01", last_verified_on="2026-12-01")
    stu = _student(ielts_band_scores={"listening": 6.53, "reading": 7.0,
                                      "writing": 7.0, "speaking": 7.0})
    out = evaluate_programme(rec, stu, today=date(2026, 12, 25))
    assert any("subscores" in c for c in out["verified"]["conditions"])


def test_toefl_wording_not_no_score():
    rec = _rec(ielts_overall=6.5, ielts_subscore_min=None,
               subject_credit_rules=[], german_level_required="none",
               language_of_instruction="english", background_required="any",
               conversion_course=False, other_tests=[],
               next_recheck_due="2099-01-01", last_verified_on="2026-12-01")
    stu = _student(english_tests={"TOEFL iBT": 100}, ielts_band_scores={})
    out = evaluate_programme(rec, stu, today=date(2026, 12, 25))
    text = " ".join(out["verified"]["conditions"])
    assert "TOEFL" in text and "no IELTS" not in text
    assert "not named on the official page" in text


def test_missing_english_wording_names_all_three():
    rec = _rec(ielts_overall=6.5, subject_credit_rules=[],
               german_level_required="none",
               language_of_instruction="english", background_required="any",
               conversion_course=False, other_tests=[],
               next_recheck_due="2099-01-01", last_verified_on="2026-12-01")
    out = evaluate_programme(rec, _student(english_tests={}),
                             today=date(2026, 12, 25))
    assert any("no IELTS, PTE or TOEFL" in c
               for c in out["verified"]["conditions"])


def test_staleness_split():
    today = date(2026, 12, 25)
    assert stale_reason({"next_recheck_due": "2026-01-01",
                         "last_verified_on": "2025-12-01"}, today) == "overdue"
    assert stale_reason({"last_verified_on": "2026-12-01"},
                        today) == "missing_date"
    assert stale_reason({"next_recheck_due": "soon",
                         "last_verified_on": "2026-12-01"},
                        today) == "invalid_date"
    assert stale_reason({"next_recheck_due": "2099-01-01",
                         "last_verified_on": "2099-01-01"},
                        today) == "invalid_date"
    assert stale_reason({"next_recheck_due": "2099-01-01",
                         "last_verified_on": "2026-12-01"}, today) is None


def test_eligible_wording_scoped_to_checked_rules():
    rec = _rec(ielts_overall=6.5, ielts_subscore_min=6.0,
               subject_credit_rules=[], german_level_required="none",
               language_of_instruction="english", background_required="any",
               conversion_course=False, other_tests=[],
               next_recheck_due="2099-01-01", last_verified_on="2026-12-01",
               intakes=["winter"], backlog_rule="unknown")
    out = evaluate_programme(rec, _student(), today=date(2026, 12, 25))
    if out["eligibilityStatus"] == "eligible":
        assert out["fitLabel"].startswith(
            "Verified eligible on checked rules")
