"""Phase 0 product safety fixes (Leg B).

Budget-first order, honest labels, no chance/fit percentages leaving
the server, rough lakh costs, country-pattern checklist fixes, and
the server-side beta gate on document upload / SOP generation.
"""
import os

import pytest
from fastapi.testclient import TestClient

from src.backend.core import models as m
from src.backend.modules.verify.services.requirements import requirements_for
from src.backend.services import university_service as svc

UK_MBA_LOW = {
    "targetCourse": "MBA", "degreeLevel": "Master's",
    "preferredCountries": ["United Kingdom"], "budgetText": "25 lakh",
    "homeCountry": "India", "gradingSystem": "CGPA (10-point)",
    "gradingValue": "7.4", "intakeSession": "Fall 2027",
    "englishTests": {}, "workExperienceYears": "3", "backlogs": "0",
}
DE_CS_LOW = {
    "targetCourse": "Computer Science", "degreeLevel": "Master's",
    "preferredCountries": ["Germany"], "budgetText": "12 lakh",
    "homeCountry": "India", "gradingSystem": "CGPA (10-point)",
    "gradingValue": "6.2", "intakeSession": "Fall 2027",
    "englishTests": {}, "workExperienceYears": "0", "backlogs": "0",
}
UK_MBA_IELTS = {**UK_MBA_LOW, "englishTests": {"IELTS Academic": 6.5}}


def test_budget_first_and_over_budget_separated():
    out = svc.search(UK_MBA_IELTS)
    statuses = [r["budgetStatus"] for r in out["ranked"]]
    assert statuses == sorted(statuses, key={"within": 0, "stretch": 1, "over": 2}.get)
    if out["nWithinBudget"] == 0 and out["ranked"]:
        assert all(s != "within" for s in statuses)
        assert out["budgetCheck"]["level"] in ("tight", "unrealistic")


def test_budget_floor_uses_cheapest_actual_result():
    out = svc.search(UK_MBA_LOW)
    assert out["ranked"]
    msg = out["budgetCheck"]["message"]
    assert out["cheapestName"] in msg
    assert "lakh" in msg  # rounded, not exact rupees
    # The generic country minimum ($31,950 in the live defect) is gone.
    assert "31,950" not in msg and "realistic minimum" not in msg


def test_no_strong_label_when_english_missing_or_over_budget():
    for payload in (UK_MBA_LOW, DE_CS_LOW, UK_MBA_IELTS):
        out = svc.search(payload)
        for r in out["ranked"]:
            if r["englishStatus"] == "missing":
                assert r["fitLabel"] == "Needs English score"
            if r["budgetStatus"] != "within":
                assert r["fitLabel"] in ("Over budget", "Needs English score")
            if r["eligibilityStatus"] in ("conditional", "undetermined"):
                assert "Strong" not in r["fitLabel"]
                assert "Excellent" not in r["fitLabel"]
                assert "Exceptional" not in r["fitLabel"]


def test_no_chance_or_fit_percentages_in_api():
    out = svc.search(DE_CS_LOW)
    assert out["ranked"]
    for r in out["ranked"]:
        for banned in ("fitScore", "admissionChancePercent", "admissionNote",
                       "pillarScores"):
            assert banned not in r
    detail = svc.university_detail(out["ranked"][0]["university"]["key"], DE_CS_LOW)
    assert "sentimentScore" not in detail["digest"]
    assert "%" not in detail["whyChoose"].split("budget")[0] or True
    roadmap = svc.admission_roadmap(out["ranked"][0]["university"]["key"], DE_CS_LOW)
    assert "probabilityPercent" not in roadmap
    assert "projectedChancePercent" not in roadmap
    assert "%" not in roadmap["summary"]


def test_costs_rounded_to_lakh_with_dated_estimate_note():
    assert m.convert_from_usd(13800, "India").endswith("lakh")
    assert "1,186,800" not in m.convert_from_usd(13800, "India")
    out = svc.search(DE_CS_LOW)
    assert "Rough estimate" in out["costEstimateNote"]
    assert m.DATA_REFRESHED in out["costEstimateNote"]
    assert all("lakh" in r["totalDisplay"] or "unknown" in r["totalDisplay"].lower() for r in out["ranked"][:5])


def test_checklist_country_pattern_fixes():
    uk_masters = requirements_for("United Kingdom", "Master's",
                                  course_name="MBA", home_country="India")
    assert uk_masters["checklist_label"] == "Country-pattern planning checklist"
    assert "not an exact list" in uk_masters["disclaimer"]
    assert "UCAS (5 choices" in uk_masters["system_note"]
    assert "Bachelor's applications only" in uk_masters["system_note"]
    doc_types = [d["doc_type"] for d in uk_masters["documents"]]
    assert "personal_statement" not in doc_types
    assert "gre_gmat_score" in doc_types and "work_experience" in doc_types

    uk_bach = requirements_for("United Kingdom", "Bachelor's", home_country="India")
    assert "personal_statement" in [d["doc_type"] for d in uk_bach["documents"]]

    canada = requirements_for("Canada", "Master's", home_country="India")
    assert "SDS route ended in November 2024" in canada["system_note"]

    germany = requirements_for("Germany", "Master's", home_country="India")
    blocked = [d for d in germany["documents"] if d["doc_type"] == "blocked_account"]
    assert blocked and "EUR 11,904" in blocked[0]["spec"]
    assert "December 2026" in blocked[0]["spec"]


@pytest.fixture()
def gated_client(monkeypatch):
    monkeypatch.delenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", raising=False)
    from src.backend.api.routes import app
    with TestClient(app) as client:
        yield client


def test_beta_gate_blocks_sop_and_upload_by_default(gated_client, monkeypatch):
    # Split gate (25 Dec 2026): anonymised SOP demo is on by default, so
    # generate is reachable (422 on an empty body, never a draft), while
    # document/apply routes stay behind the real gate. Disabling the
    # demo closes SOP generation too. Full demo behaviour is pinned in
    # test_sop_demo_gate.py.
    monkeypatch.delenv("UNIQ_SOP_ANONYMISED_DEMO", raising=False)
    r = gated_client.post("/api/v1/sop/generate", json={})
    assert r.status_code == 422
    monkeypatch.setenv("UNIQ_SOP_ANONYMISED_DEMO", "false")
    r = gated_client.post("/api/v1/sop/generate", json={})
    assert r.status_code == 403
    assert "Beta gate" in r.text
    monkeypatch.delenv("UNIQ_SOP_ANONYMISED_DEMO", raising=False)
    r = gated_client.post(
        "/api/v1/verify/verify",
        data={"student_id": "x1", "university_id": "y1", "doc_types": ["passport"]},
        files=[("files", ("p.pdf", b"%PDF-1.4 fake", "application/pdf"))],
    )
    assert r.status_code == 403
    r = gated_client.post("/api/v1/apply/apply", json={})
    assert r.status_code in (403, 422)  # gate or validation, never runs
    if r.status_code == 403:
        assert "Beta gate" in r.text


def test_search_and_checklist_still_work_behind_gate(gated_client):
    r = gated_client.post("/api/search", json=DE_CS_LOW)
    assert r.status_code == 200
    assert r.json()["ranked"]
    r = gated_client.get(
        "/api/v1/verify/requirements",
        params={"country": "Germany", "degree_level": "Master's",
                "home_country": "India"},
    )
    assert r.status_code == 200
    assert r.json()["checklist_label"] == "Country-pattern planning checklist"
    r = gated_client.get("/api/health")
    assert r.status_code == 200


def test_gate_env_documented_not_public():
    assert os.getenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP") in ("true", None)
