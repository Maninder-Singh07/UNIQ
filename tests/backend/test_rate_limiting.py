"""Rate limiting tests (23 Dec 2026): ENABLE_RATE_LIMITING was a dead flag.

Covers: 429 + Retry-After over the limit, under-limit passes, tiers differ,
disabled flag, X-Forwarded-For spoofing (ignored unless trust-proxy is on,
honoured when on), health exemption, and sliding-window reset.
"""
import pytest
from fastapi.testclient import TestClient

from src.backend.core.ratelimit import (
    SlidingWindowLimiter,
    classify,
    reset_rate_limits,
)
from src.backend.main import app


@pytest.fixture(autouse=True)
def _clean_buckets():
    reset_rate_limits()
    yield
    reset_rate_limits()


def test_classify_tiers():
    assert classify("GET", "/api/health") is None
    assert classify("GET", "/api/v1/sop/health") is None
    assert classify("OPTIONS", "/api/search") is None
    assert classify("POST", "/api/v1/sop/generate") == "ai"
    assert classify("POST", "/api/v1/sop/revise") == "ai"
    assert classify("POST", "/api/v1/verify/verify") == "upload"
    assert classify("POST", "/api/v1/verify/v2/verify") == "upload"
    assert classify("POST", "/api/v1/apply/apply") == "write"
    assert classify("POST", "/api/search") == "search"
    assert classify("GET", "/api/meta") == "read"


def test_over_limit_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_MINUTE", "3")
    with TestClient(app) as c:
        for _ in range(3):
            r = c.post("/api/search", json={})
            assert r.status_code != 429
            assert r.headers["X-RateLimit-Limit"] == "3"
        r = c.post("/api/search", json={})
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) >= 1
        assert r.headers["X-RateLimit-Remaining"] == "0"
        body = r.json()
        assert body["error"] == "Too many requests"
        assert "Retry after" in body["detail"]


def test_tiers_have_separate_buckets(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_MINUTE", "1")
    monkeypatch.setenv("RATE_LIMIT_READ_PER_MINUTE", "50")
    with TestClient(app) as c:
        assert c.post("/api/search", json={}).status_code != 429
        assert c.post("/api/search", json={}).status_code == 429
        # Read tier is a different bucket: still allowed.
        assert c.get("/api/meta").status_code == 200


def test_disabled_flag_turns_limiting_off(monkeypatch):
    monkeypatch.setenv("ENABLE_RATE_LIMITING", "false")
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_MINUTE", "1")
    with TestClient(app) as c:
        for _ in range(4):
            assert c.post("/api/search", json={}).status_code != 429


def test_health_exempt_even_at_tiny_limits(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_READ_PER_MINUTE", "1")
    with TestClient(app) as c:
        for _ in range(5):
            assert c.get("/api/health").status_code == 200


def test_xff_spoofing_does_not_bypass_when_trust_proxy_off(monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_TRUST_PROXY", raising=False)
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_MINUTE", "2")
    with TestClient(app) as c:
        for i in range(2):
            r = c.post("/api/search", json={},
                       headers={"X-Forwarded-For": f"1.2.3.{i}"})
            assert r.status_code != 429
        # A fresh spoofed IP must not reset the bucket.
        r = c.post("/api/search", json={},
                   headers={"X-Forwarded-For": "9.9.9.9"})
        assert r.status_code == 429


def test_xff_honoured_when_trust_proxy_on(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_TRUST_PROXY", "true")
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_MINUTE", "1")
    with TestClient(app) as c:
        r = c.post("/api/search", json={},
                   headers={"X-Forwarded-For": "1.2.3.4"})
        assert r.status_code != 429
        r = c.post("/api/search", json={},
                   headers={"X-Forwarded-For": "1.2.3.4"})
        assert r.status_code == 429
        # Different real client IP behind the trusted proxy: own bucket.
        r = c.post("/api/search", json={},
                   headers={"X-Forwarded-For": "5.6.7.8"})
        assert r.status_code != 429


def test_window_resets():
    limiter = SlidingWindowLimiter()
    allowed, _, _ = limiter.check("ai", "ip:1", limit=2, window=60, now=1000.0)
    assert allowed
    allowed, remaining, _ = limiter.check("ai", "ip:1", limit=2, window=60, now=1001.0)
    assert allowed and remaining == 0
    allowed, _, retry = limiter.check("ai", "ip:1", limit=2, window=60, now=1002.0)
    assert not allowed and 0 < retry <= 60
    # After the window slides past the first hit, requests pass again.
    allowed, _, _ = limiter.check("ai", "ip:1", limit=2, window=60, now=1061.0)
    assert allowed


def test_store_is_bounded(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_MAX_KEYS", "10")
    limiter = SlidingWindowLimiter()
    for i in range(300):
        limiter.check("read", f"ip:{i}", limit=5, window=60, now=1000.0 + i * 0.01)
    assert len(limiter) <= 10


def test_client_ip_trusted_only_with_valid_api_key(monkeypatch):
    """Proxy-shared-secret: X-Uniq-Client-Ip counts only with the key the
    Next.js middleware injects; direct spoofers share the socket bucket."""
    monkeypatch.delenv("RATE_LIMIT_TRUST_PROXY", raising=False)
    monkeypatch.setenv("UNIQ_API_KEY", "test-service-key")
    monkeypatch.setenv("RATE_LIMIT_SEARCH_PER_MINUTE", "1")
    key = {"X-API-Key": "test-service-key"}
    with TestClient(app) as c:
        r = c.post("/api/search", json={},
                   headers={**key, "X-Uniq-Client-Ip": "1.2.3.4"})
        assert r.status_code != 429
        r = c.post("/api/search", json={},
                   headers={**key, "X-Uniq-Client-Ip": "1.2.3.4"})
        assert r.status_code == 429
        # Different real client behind the frontend: own bucket.
        r = c.post("/api/search", json={},
                   headers={**key, "X-Uniq-Client-Ip": "5.6.7.8"})
        assert r.status_code != 429
        # No/wrong key: spoofed client IP ignored, socket bucket applies.
        r = c.post("/api/search", json={},
                   headers={"X-Uniq-Client-Ip": "9.9.9.9"})
        assert r.status_code != 429
        r = c.post("/api/search", json={},
                   headers={"X-API-Key": "wrong",
                            "X-Uniq-Client-Ip": "8.8.8.8"})
        assert r.status_code == 429
