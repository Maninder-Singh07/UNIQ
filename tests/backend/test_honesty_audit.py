"""Honesty audit: synthesized legacy fields must not leave the API as fact."""
import sys
sys.path.insert(0, ".")
from src.backend.services import university_service as s

PAYLOAD = {"targetCourse": "Computer Science", "degreeLevel": "Master's",
           "preferredCountries": ["Canada"], "budgetText": "30 lakh",
           "homeCountry": "India", "gradingSystem": "CGPA (10-point)",
           "gradingValue": "7.5", "englishTests": {"IELTS Academic": 6.5}}


def test_legacy_rows_carry_no_synthesized_facts():
    r = s.search(PAYLOAD)
    assert r["ranked"], "expected legacy rows for non-corridor search"
    for row in r["ranked"][:10]:
        u = row["university"]
        assert u["acceptanceRatePercent"] == 0
        assert u["avgGradSalaryUsd"] == 0
        assert u["placementRatePercent"] == 0
        assert u["scholarships"] == []
        assert u["topRecruiters"] == []
        assert u["theRank"] is None and u["nationalRank"] is None
        assert u["dataStatus"] == "rough-guidance-estimate"
        assert "Not published in UniQ" in u["eligibilityCriteria"]
        assert "fitScore" not in row and "admissionChancePercent" not in row
    assert "rough guidance" in r["verifiedNote"]


def test_detail_digest_not_invented():
    r = s.search(PAYLOAD)
    key = r["ranked"][0]["university"]["key"]
    d = s.university_detail(key, PAYLOAD)
    assert "no audited student-review data" in d["digest"]["summary"]
    assert d["digest"]["approxSignals"] == 0
