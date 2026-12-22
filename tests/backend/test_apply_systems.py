"""Applying Agent v2: per-country system profiles.

Three different systems end-to-end (US Common App, UK UCAS, Germany
uni-assist) + Canada/Australia profiles, field mapping formats, document
spec checker, deadline countdown/submit-by, packet export.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from src.backend.core.models import UNIVERSITY_DB, profile_key
from src.backend.main import app
from src.backend.modules.apply.core.schemas import (
    ApplicationRecord, DocumentRecord, RequiredDocument, StudentProfile,
    UniversityRequirements,
)
from src.backend.modules.apply.domain.agent import ApplyingAgent
from src.backend.modules.apply.domain.systems import (
    SYSTEM_PROFILES, build_packet, check_documents, deadline_info,
    essay_check, map_fields, parse_deadline, resolve_system,
)

PROFILE = StudentProfile(
    student_id="LIVE-v2-student", full_name="Maninder Singh",
    email="student@example.com", phone="+91 9000000000",
    date_of_birth="2005-06-18", nationality="Indian",
    address="Rohini, Delhi 110089", highest_qualification="BCA (2027)",
    gpa=7.98, sop_text=" ".join(["word"] * 500),
)


def _requirements(country, deadline=None):
    return UniversityRequirements(
        university_id="generic-test", university_name="Test University",
        program="MS Computer Science", application_url="https://example.edu/apply",
        deadline=deadline,
        required_documents=[RequiredDocument(doc_type=dt) for dt in
                            ("transcript", "passport", "sop", "lor", "test_ielts")],
        application_fields=["full_name", "email", "phone", "date_of_birth",
                            "nationality", "address", "highest_qualification", "gpa"],
        extras={"country": country},
    )


def _plan(country, deadline=None, documents=()):
    record = ApplicationRecord(student_id=PROFILE.student_id,
                               university_id="generic-test",
                               university_name="Test University")
    ApplyingAgent().plan(record, PROFILE, _requirements(country, deadline),
                         list(documents))
    return record


# --- system resolution -------------------------------------------------------

def test_all_discovery_countries_have_a_system():
    for country in {u.country for u in UNIVERSITY_DB}:
        assert resolve_system(country).key != "generic_direct", country


def test_us_common_app_journey():
    record = _plan("USA", deadline="2027-01-15")
    assert record.application_system["key"] == "us_common_app"
    assert record.application_system["max_choices"] == 20
    # visa-stage funds shown but never block the application packet
    fin = [c for c in record.checklist if c.key == "sysdoc:financial_proof"]
    assert fin and fin[0].state == "blocked"
    assert record.next_action.kind == "upload_document"  # docs, not funds
    fields = {f["canonical"]: f for f in map_fields(PROFILE, resolve_system("USA"))}
    assert fields["date_of_birth"]["value"] == "06/18/2005"  # MM/DD/YYYY
    assert essay_check(resolve_system("USA"), PROFILE.sop_text)["ok"]  # 500 <= 650


def test_uk_ucas_journey():
    record = _plan("United Kingdom")
    assert record.application_system["key"] == "uk_ucas"
    assert record.application_system["max_choices"] == 5
    fields = {f["canonical"]: f for f in map_fields(PROFILE, resolve_system("United Kingdom"))}
    assert fields["date_of_birth"]["value"] == "18/06/2005"  # DD/MM/YYYY
    # long statement fits no UCAS limit: 4,000 characters total
    long_text = " ".join(["word"] * 900)
    check = essay_check(resolve_system("United Kingdom"), long_text)
    assert not check["ok"] and "4000" in check["issues"][0]
    # and the planner flags an over-limit SOP already on the profile
    record2 = ApplicationRecord(student_id=PROFILE.student_id,
                                university_id="generic-test",
                                university_name="Test University")
    long_profile = PROFILE.model_copy(update={"sop_text": long_text}) \
        if hasattr(PROFILE, "model_copy") else PROFILE
    if long_profile is not PROFILE:
        ApplyingAgent().plan(record2, long_profile,
                             _requirements("United Kingdom"), [])
        assert any(c.key == "essay_limit" for c in record2.checklist)


def test_germany_uni_assist_journey():
    record = _plan("Germany")
    assert record.application_system["key"] == "de_uni_assist"
    keys = {c.key for c in record.checklist}
    assert "sysdoc:aps_certificate" in keys and "sysdoc:cv" in keys
    fields = {f["canonical"]: f for f in map_fields(PROFILE, resolve_system("Germany"))}
    assert fields["date_of_birth"]["value"] == "18.06.2005"  # DD.MM.YYYY
    # APS guidance is specific, with lead time warning
    aps = [c for c in record.checklist if c.key == "sysdoc:aps_certificate"][0]
    assert "APS" in (aps.guidance or "")
    assert record.deadline_info["lead_time_weeks"] == 8


def test_canada_australia_profiles():
    ca, au = resolve_system("Canada"), resolve_system("Australia")
    assert "GIC" in ca.financial and "LOA" in ca.financial
    assert "OSHC" in au.financial and "CoE" in au.financial
    assert "Genuine Student" in au.essay_label


# --- document spec checker ---------------------------------------------------

def test_document_spec_checker():
    de = resolve_system("Germany")
    verdicts = {v["doc_type"]: v for v in check_documents(de, [
        {"doc_type": "transcript", "filename": "marks.docx", "size_mb": 2},
        {"doc_type": "passport", "filename": "passport.pdf", "size_mb": 12},
        {"doc_type": "sop", "filename": "motivation.pdf", "size_mb": 1, "pages": 5},
        {"doc_type": "random_extra", "filename": "x.pdf"},
    ])}
    assert verdicts["transcript"]["status"] == "fix_needed"      # docx not accepted
    assert verdicts["passport"]["status"] == "fix_needed"        # 12 MB > 5 MB
    assert verdicts["sop"]["status"] == "fix_needed"             # 5 pages > 2
    assert verdicts["aps_certificate"]["status"] == "missing"
    assert verdicts["financial_proof"]["stage"] == "visa"
    assert verdicts["random_extra"]["status"] == "not_required_here"
    ok = {v["doc_type"]: v for v in check_documents(de, [
        {"doc_type": "transcript", "filename": "marks.pdf", "size_bytes": 2 * 1024 * 1024},
    ])}
    assert ok["transcript"]["status"] == "ok"


# --- deadline tracker --------------------------------------------------------

def test_deadline_parsing_and_countdown():
    today = date(2026, 12, 22)
    assert parse_deadline("2027-01-15", today) == date(2027, 1, 15)
    assert parse_deadline("15 Jan 2027", today) == date(2027, 1, 15)
    assert parse_deadline("January 15, 2027", today) == date(2027, 1, 15)
    assert parse_deadline("Fall: Dec-Mar", today) is None
    info = deadline_info(resolve_system("Germany"), "2027-07-15", today)
    assert info["days_left"] == (date(2027, 7, 15) - today).days
    assert info["submit_by"] == (date(2027, 7, 15) - timedelta(weeks=8)).isoformat()
    urgent = deadline_info(resolve_system("Germany"),
                           (today + timedelta(days=20)).isoformat(), today)
    assert urgent["urgency"] == "urgent"  # inside 8-week uni-assist window
    unknown = deadline_info(resolve_system("USA"), "Fall: Dec-Mar", today)
    assert unknown["urgency"] == "unknown" and "Confirm" in unknown["guidance"]


# --- packet export -----------------------------------------------------------

def test_packet_export_three_systems():
    for country, dob in (("USA", "06/18/2005"), ("United Kingdom", "18/06/2005"),
                         ("Germany", "18.06.2005")):
        record = _plan(country, deadline="2027-01-15")
        packet = build_packet(record, PROFILE, _requirements(country, "2027-01-15"),
                              [DocumentRecord(doc_type="passport",
                                              filename="passport.pdf",
                                              status="verified")])
        assert dob in packet["markdown"]
        assert "never share its password" in packet["markdown"]
        assert packet["deadline"]["days_left"] is not None
        assert packet["missing_for_submission"]  # transcript etc. still missing
        assert packet["ready_to_submit"] is False


# --- API ---------------------------------------------------------------------

@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_systems_and_packet_api(client):
    systems = client.get("/api/v1/apply/systems")
    assert systems.status_code == 200
    keys = {s["key"] for s in systems.json()}
    assert {"us_common_app", "uk_ucas", "de_uni_assist", "ca_direct",
            "au_direct"} <= keys
    assert client.get("/api/v1/apply/systems/de_uni_assist").json()["lead_time_weeks"] == 8
    assert client.get("/api/v1/apply/systems/nope").status_code == 404

    # real German university from Discovery -> readiness carries system profile
    german = next(u for u in UNIVERSITY_DB if u.country == "Germany")
    gid = f"generic-{profile_key(german)}"
    r = client.get(f"/api/v1/apply/readiness/LIVE-v2-student/{gid}")
    assert r.status_code == 200, r.text
    assert r.json()["application_system"]["key"] == "de_uni_assist"
    assert r.json()["deadline_info"]["lead_time_weeks"] == 8

    r = client.post("/api/v1/apply/apply",
                    json={"student_id": "LIVE-v2-student", "university_id": gid})
    assert r.status_code in (202, 409), r.text
    app_id = (r.json().get("application_id")
              or r.json()["detail"]["existing_application_id"])
    packet = client.get(f"/api/v1/apply/applications/{app_id}/packet")
    assert packet.status_code == 200, packet.text
    body = packet.json()
    assert body["system"]["key"] == "de_uni_assist"
    assert "APS" in body["markdown"]
    check = client.post(f"/api/v1/apply/applications/{app_id}/document-check",
                        json={"documents": [{"doc_type": "transcript",
                                             "filename": "m.docx", "size_mb": 1}]})
    assert check.status_code == 200
    verdicts = {v["doc_type"]: v for v in check.json()["verdicts"]}
    assert verdicts["transcript"]["status"] == "fix_needed"


def test_required_documents_only_system_docs(client):
    """Verify stage list = ONLY what that university's system asks for."""
    german = next(u for u in UNIVERSITY_DB if u.country == "Germany")
    r = client.get(f"/api/v1/apply/required-documents/generic-{profile_key(german)}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["system"]["key"] == "de_uni_assist"
    verify_types = [d["doc_type"] for d in body["verify_first"]]
    assert "aps_certificate" in verify_types and "cv" in verify_types
    assert "financial_proof" not in verify_types  # visa stage, later
    assert [d["doc_type"] for d in body["later_visa_stage"]] == ["financial_proof"]
    # verifiable docs carry verify-pipeline vocabulary
    by_type = {d["doc_type"]: d for d in body["verify_first"]}
    assert by_type["transcript"]["verify_doc_type"] == "bachelor_transcript"
    assert by_type["test_ielts"]["verify_doc_type"] == "english_proficiency"
    assert by_type["aps_certificate"]["verify_doc_type"] is None  # prepare/upload in apply

    us = next(u for u in UNIVERSITY_DB if u.country == "USA")
    r = client.get(f"/api/v1/apply/required-documents/generic-{profile_key(us)}")
    body = r.json()
    assert body["system"]["key"] == "us_common_app"
    assert "aps_certificate" not in [d["doc_type"] for d in body["verify_first"]]


# --- v2.1: composable rules, transformers, gates, pre-flight -----------------

def test_bavarian_transformer_and_gates():
    from src.backend.modules.apply.domain.systems import (
        cgpa_to_german_grade, conditional_gates, percentage_to_gpa4,
        transform_profile)
    assert cgpa_to_german_grade(10.0) == 1.0
    assert cgpa_to_german_grade(8.0) == 2.0
    assert cgpa_to_german_grade(4.0) == 4.0
    assert cgpa_to_german_grade(3.0) is None
    assert percentage_to_gpa4(86) == 3.7
    de = resolve_system("Germany")
    gates = conditional_gates(PROFILE, de)
    assert any(g["gate"] == "aps_certificate" and g["severity"] == "blocking"
               for g in gates)  # Indian nationality
    transformed = transform_profile(PROFILE, de)
    assert transformed and "Bavarian" in transformed[0]["to"]
    assert "2.01" in transformed[0]["to"]  # CGPA 7.98 -> German 2.01


def test_composable_university_override_and_versioning():
    from src.backend.modules.apply.domain.systems import compose_system
    base = resolve_system("USA")
    mit = compose_system(base, "Massachusetts Institute of Technology")
    assert mit.version.endswith("+uni-override")
    assert any("own application" in q for q in mit.quirks)
    assert compose_system(base, "Random University").version == base.version
    assert base.effective_intake == "2027" and "2027" in base.version


def test_preflight_green_amber_red():
    from src.backend.modules.apply.domain.systems import preflight_check
    record = _plan("Germany", deadline="2027-07-15")
    result = preflight_check(record, PROFILE, _requirements("Germany", "2027-07-15"), [])
    assert result["overall"] == "red"  # documents missing
    assert any(i["name"].startswith("Gate: aps") for i in result["items"])
    assert result["transformers"]
    docs = [DocumentRecord(doc_type=dt, filename=f"{dt}.pdf", status="verified")
            for dt in ("transcript", "passport", "sop", "lor", "test_ielts",
                       "twelfth_marksheet", "aps_certificate", "cv")]
    # profile lacks APS number + gapless CV fields -> still red on fields
    result2 = preflight_check(record, PROFILE, _requirements("Germany", "2027-07-15"), docs)
    doc_item = [i for i in result2["items"] if i["name"].startswith("Documents")][0]
    assert doc_item["status"] == "green"


def test_confidence_engine_never_hallucinates():
    from src.backend.modules.apply.domain.systems import assess_confidence
    assert assess_confidence("email", "a@b.com")["action"] == "autofill"
    assert assess_confidence("email", None) == {
        "level": "low", "action": "ask",
        "reason": "Not in profile - ask once, then reuse everywhere. Never guessed."}
    assert assess_confidence("date_of_birth", "2005-06-18")["action"] == "explicit_confirm"
    assert assess_confidence("phone", "9000000000")["action"] == "confirm"
    assert assess_confidence("gpa", 7.98)["action"] == "confirm"
    fields = {f["canonical"]: f for f in map_fields(PROFILE, resolve_system("Germany"))}
    assert fields["aps_certificate"]["value"] is None  # never invented
    assert fields["aps_certificate"]["confidence"]["action"] == "ask"
    summary = resolve_system("Germany")
    from src.backend.modules.apply.domain.systems import system_summary
    s = system_summary(summary)
    assert s["source_url"] and s["verified_at"] and s["version"]


def test_resolver_stale_guard_and_disclaimer():
    from dataclasses import replace as dc_replace
    from src.backend.modules.apply.domain.systems import (
        question_loop, resolve_requirement_set, rules_stale)
    resolved = resolve_requirement_set(_requirements("Germany"), PROFILE,
                                       intake="2027", level="Master")
    assert resolved["identity"] == {
        "university": "Test University", "programme": "MS Computer Science",
        "intake": "2027", "level": "Master", "nationality": "Indian"}
    assert resolved["stale"] is False and resolved["autofill_blocked"] is False
    assert "do not guarantee" in resolved["disclaimer"]
    old = dc_replace(resolve_system("Germany"), verified_at="2025-01-01")
    assert rules_stale(old) is True
    queue = question_loop(PROFILE, resolve_system("Germany"))
    assert queue[0]["blocking"] is True and queue[0]["field"] == "aps_certificate"
    assert any(q["field"] == "date_of_birth" and not q["blocking"] for q in queue)
    packet = build_packet(_plan("Germany"), PROFILE, _requirements("Germany"), [])
    assert "do not guarantee" in packet["markdown"]
    assert packet["transformers"][0]["silent"] is False
