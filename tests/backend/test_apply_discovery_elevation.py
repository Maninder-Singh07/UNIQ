"""Apply/discovery elevation: extension export, .ics, College Scorecard
client (mocked opener, no network), discovery-source registry."""
import json
from datetime import date

import pytest

from src.backend.modules.apply.core.schemas import (
    ApplicationRecord, StudentProfile, UniversityRequirements,
)
from src.backend.modules.apply.domain.systems import (
    build_extension_packet, build_packet, deadline_ics,
)
from src.backend.services import college_scorecard as sc
from src.backend.services.discovery_sources import DATA_SOURCES, sources_by_status

PROFILE = StudentProfile(
    student_id="ext-test", full_name="Asha Example",
    email="asha@example.com", phone="+91 9000000000",
    date_of_birth="2005-06-18", nationality="Indian",
    highest_qualification="BCA (2027)", gpa=8.4, sop_text="My essay.",
)  # address deliberately missing -> low confidence


def _packet(country="USA", deadline="2027-01-15"):
    req = UniversityRequirements(
        university_id="u1", university_name="Test University",
        program="MS Computer Science", deadline=deadline,
        extras={"country": country})
    record = ApplicationRecord(student_id=PROFILE.student_id, university_id="u1",
                               university_name="Test University")
    return build_packet(record, PROFILE, req, [])


def test_extension_packet_drops_missing_and_flags_sensitive():
    ext = build_extension_packet(_packet())
    assert ext["schema"] == "uniq.packet.v1"
    assert ext["system"] == "us_common_app"
    by = {e["canonical"]: e for e in ext["entries"]}
    assert "address" not in by                      # missing -> never guessed
    assert by["date_of_birth"]["value"] == "06/18/2005"  # US portal format
    assert by["date_of_birth"]["sensitive"] is True
    assert by["nationality"]["sensitive"] is True
    assert by["email"]["sensitive"] is False
    assert by["sop"]["value"] == "My essay."
    assert "markdown" not in ext and "documents" not in ext


def test_deadline_ics_submit_by_and_deadline():
    ics = deadline_ics(_packet(), today=date(2026, 12, 22))
    assert ics.startswith("BEGIN:VCALENDAR")
    assert "DTSTART;VALUE=DATE:20270115" in ics      # deadline
    assert "DTSTART;VALUE=DATE:20261225" in ics      # 3 weeks earlier (US lead)
    assert "TRIGGER:-P7D" in ics
    assert deadline_ics(_packet(deadline=None)) is None  # never guess a date


SCORECARD_PAYLOAD = {
    "metadata": {"total": 1, "page": 0, "per_page": 20},
    "results": [{
        "id": 166027, "school.name": "Harvard University",
        "school.city": "Cambridge", "school.state": "MA",
        "school.school_url": "www.harvard.edu",
        "latest.student.size": 21000,
        "latest.admissions.admission_rate.overall": 0.04,
        "latest.cost.tuition.out_of_state": 59000,
        "latest.earnings.10_yrs_after_entry.median": None,
    }],
}


def _opener(status, payload):
    seen = {}

    def open_(url, timeout):
        seen["url"] = url
        return status, json.dumps(payload).encode()
    return open_, seen


def test_scorecard_no_key_uses_demo_with_warning_and_fields():
    opener, seen = _opener(200, SCORECARD_PAYLOAD)
    out = sc.search_schools(name="Harvard", opener=opener, use_cache=False)
    assert out["demo"] is True and "DEMO_KEY" in out["warning"]
    assert "api_key=DEMO_KEY" in seen["url"]
    assert "fields=" in seen["url"] and "school.name" in seen["url"]
    row = out["results"][0]
    assert row["name"] == "Harvard University"
    assert row["url"] == "https://www.harvard.edu"
    assert row["median_earnings_10yr_usd"] is None   # suppressed stays None
    assert row["source"] == "college_scorecard"


def test_scorecard_env_key_not_demo_and_never_leaked(monkeypatch):
    monkeypatch.setenv("COLLEGE_SCORECARD_API_KEY", "secret-key-123")
    opener, _ = _opener(403, {"error": {"code": "API_KEY_INVALID"}})
    with pytest.raises(sc.ScorecardError) as err:
        sc.search_schools(opener=opener, use_cache=False)
    assert err.value.code == "api_key_rejected"
    assert "secret-key-123" not in err.value.message
    assert "secret-key-123" not in json.dumps(err.value.as_dict())


def test_scorecard_429_demo_guidance_and_param_caps():
    opener, _ = _opener(429, {})
    with pytest.raises(sc.ScorecardError) as err:
        sc.search_schools(opener=opener, use_cache=False)
    assert err.value.code == "rate_limited"
    assert "api.data.gov/signup" in err.value.message
    params = sc.build_params(per_page=500, fields=["id", "latest"])  # latest dropped
    assert params["per_page"] == "100"
    assert params["fields"] == "id"


def test_scorecard_cache_avoids_second_call():
    calls = {"n": 0}

    def opener(url, timeout):
        calls["n"] += 1
        return 200, json.dumps(SCORECARD_PAYLOAD).encode()
    sc._CACHE.clear()
    sc.search_schools(name="Cache U", opener=opener)
    second = sc.search_schools(name="Cache U", opener=opener)
    assert calls["n"] == 1 and second["cached"] is True
    sc._CACHE.clear()


def test_discovery_registry_reality():
    keys = {s["key"]: s for s in DATA_SOURCES}
    assert keys["college_scorecard"]["status"] == "live"
    for portal in ("common_app", "ucas", "uni_assist"):
        assert keys[portal]["status"] == "none"      # no submission API
    assert {s["key"] for s in sources_by_status("partner")} >= {"qs", "studyportals"}


def test_every_requirement_carries_source_and_last_checked():
    packet = _packet()
    assert packet["provenance"]["last_checked"]
    assert packet["provenance"]["source_url"].startswith("http")
    for f in packet["fields"]:
        assert f["source_url"] and f["last_checked"]
    for d in packet["documents"]:
        assert d["source_url"] and d["last_checked"]
    from src.backend.modules.apply.domain.systems import resolve_system, system_summary
    summary = system_summary(resolve_system("Germany"))
    assert all(f["last_checked"] for f in summary["fields"])
    assert all(d["source_url"] for d in summary["documents"])


def test_ror_and_openalex_normalize_mocked():
    from src.backend.services import institution_identity as ii
    ror_payload = {"items": [{
        "id": "https://ror.org/042nb2s44",
        "names": [{"value": "Massachusetts Institute of Technology",
                   "types": ["ror_display"]}],
        "types": ["education"],
        "locations": [{"geonames_details": {"country_code": "US",
                                            "name": "Cambridge"}}],
        "links": [{"type": "website", "value": "https://mit.edu"}]}]}
    rows = ii.search_ror("MIT", opener=lambda url: (200, json.dumps(ror_payload).encode()))
    assert rows[0]["ror_id"].endswith("042nb2s44")
    assert rows[0]["country_code"] == "US" and rows[0]["website"] == "https://mit.edu"

    oa_payload = {"results": [{
        "id": "https://openalex.org/I63966007", "ror": "https://ror.org/042nb2s44",
        "display_name": "MIT", "country_code": "US", "type": "education",
        "works_count": 1000, "cited_by_count": 2000,
        "homepage_url": "https://mit.edu"}]}
    rows = ii.search_openalex("MIT", opener=lambda url: (200, json.dumps(oa_payload).encode()))
    assert rows[0]["ror_id"].endswith("042nb2s44") and rows[0]["works_count"] == 1000
    with pytest.raises(ii.IdentityError):
        ii.search_ror("x", opener=lambda url: (429, b"{}"))


def test_freshness_queue_quarterly(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "fresh", "scripts/check_requirements_freshness.py")
    fresh = importlib.util.module_from_spec(spec); spec.loader.exec_module(fresh)
    queue = fresh.system_queue(date(2026, 12, 22), 90)
    assert len(queue) >= 11 and all(not r["stale"] for r in queue)
    stale = fresh.system_queue(date(2027, 6, 1), 90)
    assert all(r["stale"] for r in stale)
    csv_file = tmp_path / "top.csv"
    csv_file.write_text("name,country,programme_url,last_checked\n"
                        "Old U,USA,https://example.edu,2026-01-01\n"
                        "New U,UK,https://example.ac.uk,2026-12-20\n"
                        "Never U,DE,https://example.de,\n")
    rows = fresh.university_queue(str(csv_file), date(2026, 12, 22), 90, 200)
    assert [r["name"] for r in rows] == ["Never U", "Old U", "New U"]
    assert rows[0]["stale"] and not rows[2]["stale"]
