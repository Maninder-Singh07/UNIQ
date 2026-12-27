"""Lane 2: privacy-safe first-party analytics.

Proves: only allowlisted aggregate events record; PII-shaped or
extra fields are rejected and never stored; kill switch records
nothing; summary is operator-only when an API key is configured;
storage is honestly labelled ephemeral.
"""
import os

import pytest
from fastapi.testclient import TestClient

from src.backend.core import analytics
from src.backend.core.analytics import (
    ALLOWED_EVENTS, record_event, reset_analytics, snapshot,
    validate_event,
)
from src.backend.core.ratelimit import classify, reset_rate_limits


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    reset_analytics()
    reset_rate_limits()
    monkeypatch.delenv("UNIQ_ANALYTICS_PATH", raising=False)
    monkeypatch.setenv("UNIQ_ANALYTICS_ENABLED", "true")
    yield
    reset_analytics()
    reset_rate_limits()


def _client():
    from src.backend.main import app
    return TestClient(app, raise_server_exceptions=False)


def test_all_seven_funnel_events_record_aggregate_only():
    for event in sorted(ALLOWED_EVENTS):
        assert record_event(event, "wizard", "1-5") is True
    snap = snapshot()
    assert snap["durable"] is False
    assert snap["storage"] == "ephemeral_in_memory_aggregate"
    assert all(v == 1 for v in snap["totals"].values())
    for row in snap["events"]:
        assert set(row) == {"date", "event", "surface",
                            "result_bucket", "count"}


@pytest.mark.parametrize("event,surface,bucket", [
    ("pageview", "home", "none"),
    ("shortlist_started", "student@example.com", "none"),
    ("shortlist_started", "wizard", "+91 98765 43210"),
    ("shortlist_started", "wizard", "2500000"),
    ("sop_completed", "https://example.com/x", "none"),
    ("", "wizard", "none"),
])
def test_pii_shaped_and_unknown_values_rejected(event, surface, bucket):
    with pytest.raises(ValueError):
        validate_event(event, surface, bucket)
    assert snapshot()["events"] == []


def test_kill_switch_records_nothing(monkeypatch):
    monkeypatch.setenv("UNIQ_ANALYTICS_ENABLED", "false")
    assert record_event("shortlist_started", "wizard") is False
    assert snapshot()["events"] == []
    assert snapshot()["enabled"] is False


def test_http_beacon_accepts_allowlisted_and_rejects_extra_pii_fields():
    client = _client()
    ok = client.post("/api/analytics/events", json={
        "event": "sop_started", "surface": "sop"})
    assert ok.status_code == 202
    assert ok.json()["recorded"] is True
    for payload in (
        {"event": "sop_started", "surface": "sop",
         "email": "student@example.com"},
        {"event": "sop_started", "surface": "sop", "ielts": 6.5},
        {"event": "sop_started", "surface": "sop", "budget": 2500000},
        {"event": "sop_started", "surface": "sop", "name": "Test"},
        {"event": "not_a_real_event", "surface": "sop"},
    ):
        res = client.post("/api/analytics/events", json=payload)
        assert res.status_code == 422, payload
    # Only the one clean event was stored; no PII anywhere in summary.
    assert snapshot()["totals"]["sop_started"] == 1
    assert "example.com" not in str(snapshot())


def test_summary_requires_api_key_when_configured(monkeypatch):
    monkeypatch.setenv("UNIQ_API_KEY", "test-operator-key-1234567890")
    client = _client()
    assert client.get("/api/analytics/summary").status_code == 401
    assert client.get(
        "/api/analytics/summary",
        headers={"X-API-Key": "wrong"}).status_code == 401
    ok = client.get("/api/analytics/summary",
                    headers={"X-API-Key": "test-operator-key-1234567890"})
    assert ok.status_code == 200
    assert ok.json()["durable"] is False


def test_analytics_endpoint_rate_limit_tier():
    assert classify("POST", "/api/analytics/events") == "analytics"


def test_optional_file_is_aggregate_only(tmp_path, monkeypatch):
    path = tmp_path / "analytics.jsonl"
    monkeypatch.setenv("UNIQ_ANALYTICS_PATH", str(path))
    assert record_event("university_search", "universities", "6-20")
    text = path.read_text()
    assert "university_search" in text
    assert "@" not in text and "query" not in text
