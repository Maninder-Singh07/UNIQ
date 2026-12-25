"""Lane A security/API fuzz regressions (25 Dec 2026).

Each test pins a loophole found by fuzzing the local app: non-finite
numbers crashing profile endpoints, intake year 0000, non-ASCII API
keys crashing middleware, duplicate-header identity mismatch,
corrections cap/dedup bypass + race, rate-limit eviction reset,
flat body cap breaking uploads, missing security headers, SSRF
range gaps, and unbounded extra-field nesting.
"""
import asyncio
import hashlib
import io
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from src.backend.core.intakes import intake_error, parse_intake
from src.backend.core.ratelimit import (
    SlidingWindowLimiter, classify, reset_rate_limits)
from src.backend.core.security import (
    UploadTooLarge, UploadTypeMismatch, is_public_http_url,
    save_upload_capped, valid_id)
from src.backend.main import app

FULL = {"targetCourse": "Computer Science", "degreeLevel": "Master's",
        "preferredCountries": ["Germany"], "budgetText": "20 lakh",
        "gradingSystem": "percentage", "gradingValue": 85,
        "intakeSession": "Fall 2027", "englishTests": {"IELTS": 7.0}}


@pytest.fixture(autouse=True)
def _clean():
    reset_rate_limits()
    yield
    reset_rate_limits()


def _raw(method, path, body=b"{}", headers=()):
    """Call the ASGI app directly (no client header/path normalising)."""
    hdrs = [(b"host", b"testserver"), (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode())] + list(headers)
    scope = {"type": "http", "asgi": {"version": "3.0"},
             "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": b"",
             "root_path": "", "headers": hdrs,
             "client": ("1.2.3.4", 12345), "server": ("testserver", 80)}
    sent, done = [], False

    async def receive():
        nonlocal done
        if not done:
            done = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    status = [m["status"] for m in sent
              if m["type"] == "http.response.start"][0]
    payload = b"".join(m.get("body", b"") for m in sent
                       if m["type"] == "http.response.body")
    return status, payload


# --- boundary / type fuzz -------------------------------------------------

def test_intake_year_zero_is_not_500():
    assert parse_intake("Fall 0000") is None
    assert intake_error("Fall 0000") is not None
    assert parse_intake("Fall ٢٠٢٧") is None  # non-ASCII digits
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/search", json={**FULL, "intakeSession": "Fall 0000"})
        assert r.status_code == 200


@pytest.mark.parametrize("mut", [
    {"backlogs": float("nan")}, {"backlogs": float("inf")},
    {"budgetText": float("inf")}, {"gradingValue": float("nan")},
    {"englishTests": {"IELTS": float("inf")}},
    {"greScore": float("nan")},
])
def test_nonfinite_numbers_rejected_422_not_500(mut):
    with TestClient(app, raise_server_exceptions=False) as c:
        for ep in ("/api/validate", "/api/search", "/api/compare",
                   "/api/rerank"):
            reset_rate_limits()
            r = c.post(ep, content=json.dumps({**FULL, **mut}).encode(),
                       headers={"content-type": "application/json"})
            assert r.status_code == 422, (ep, mut, r.status_code)


def test_extra_fields_bounded_recursively():
    with TestClient(app, raise_server_exceptions=False) as c:
        for payload in ({f"k{i}": 0 for i in range(200)},
                        {"k" * 500: 1},
                        {"x": {"a": {"b": {"c": {"d": {"e": 1}}}}}},
                        {"x": [{"a": "y" * 5000}]},
                        {"x": [[[[["deep"]]]]]}):
            reset_rate_limits()
            r = c.post("/api/search", json=payload)
            assert r.status_code == 422, payload.keys()
        # legacy flat extra still works
        r = c.post("/api/search", json={**FULL, "greScore": 320})
        assert r.status_code == 200


def test_university_key_length_capped():
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/api/university/" + "a" * 500,
                      json={}).status_code == 422
        assert c.post("/api/university/nope", json={}).status_code == 404


# --- auth / headers --------------------------------------------------------

def test_nonascii_api_key_is_401_not_crash(monkeypatch):
    monkeypatch.setenv("UNIQ_API_KEY", "test-key-123")
    status, _ = _raw("POST", "/api/search",
                     headers=[(b"x-api-key", b"caf\xe9")])
    assert status == 200  # public route, middleware must not crash
    reset_rate_limits()
    status, _ = _raw("GET", "/api/v1/scholarships", body=b"",
                     headers=[(b"x-api-key", b"caf\xe9")])
    assert status == 401


def test_duplicate_api_key_first_wins_everywhere(monkeypatch):
    monkeypatch.setenv("UNIQ_API_KEY", "test-key-123")
    # wrong first + valid last: auth reads first -> 401, and the rate
    # limiter must agree (no client-IP spoof via the second header)
    status, _ = _raw("GET", "/api/v1/scholarships", body=b"",
                     headers=[(b"x-api-key", b"wrong"),
                              (b"x-api-key", b"test-key-123")])
    assert status == 401


def test_security_headers_present():
    with TestClient(app) as c:
        r = c.get("/api/health")
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        r = c.post("/api/search", json={})
        assert r.headers["cache-control"] == "no-store"
        assert "default-src 'none'" in r.headers["content-security-policy"]


def test_health_exemption_is_exact_paths_only():
    assert classify("GET", "/api/health") is None
    assert classify("POST", "/anything/health") == "write"
    assert classify("POST", "/api/v1/free-wins/health") is None


# --- rate limiter state machine -------------------------------------------

def test_limiter_spray_does_not_reset_victim(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_MAX_KEYS", "100")
    lim = SlidingWindowLimiter(max_keys=100)
    for _ in range(10):
        assert lim.check("ai", "ip:victim", 10, 60, now=1000.0)[0]
    assert not lim.check("ai", "ip:victim", 10, 60, now=1000.0)[0]
    for i in range(300):
        lim.check("ai", f"ip:10.0.{i // 256}.{i % 256}", 10, 60, now=1000.0)
    # victim bucket survived the spray; memory stays bounded
    assert not lim.check("ai", "ip:victim", 10, 60, now=1000.0)[0]
    assert len(lim) <= 105


def test_limiter_concurrent_exact():
    lim = SlidingWindowLimiter()
    allowed = []
    threads = [threading.Thread(
        target=lambda: allowed.append(
            lim.check("ai", "ip:1.1.1.1", 10, 60, now=1000.0)[0]))
        for _ in range(100)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 10


# --- body cap vs uploads ----------------------------------------------------

def test_upload_over_256kb_not_413():
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 400_000
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/v1/verify/verify",
                   data={"student_id": "s1", "university_id": "UNIV_IN_IGIT",
                         "doc_types": ["sop"]},
                   files=[("files", ("a.png", png, "image/png"))])
        assert r.status_code != 413
        # JSON routes keep the tight cap
        reset_rate_limits()
        r = c.post("/api/search", json={"x": "y" * 300_000})
        assert r.status_code == 413


def test_chunked_upload_over_cap_cut_off(monkeypatch):
    import src.backend.api.middleware as mw
    monkeypatch.setitem(mw._UPLOAD_CAPS, "/api/v1/sop/transcribe", 300_000)
    seen = {}

    async def dummy(scope, receive, send):
        total = 0
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                break
            total += len(msg.get("body", b""))
            if not msg.get("more_body"):
                break
        seen["total"] = total
        await send({"type": "http.response.start", "status": 200,
                    "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    wrapped = mw.BodySizeLimitMiddleware(dummy)
    scope = {"type": "http", "method": "POST",
             "path": "/api/v1/sop/transcribe", "headers": []}
    chunks = [b"x" * 200_000, b"x" * 200_000]
    sent = []

    async def receive():
        if chunks:
            body = chunks.pop(0)
            return {"type": "http.request", "body": body,
                    "more_body": bool(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(wrapped(scope, receive, send))
    assert sent[0]["status"] == 413
    assert seen["total"] <= 300_000


# --- corrections state machine ---------------------------------------------

def _programme_ids():
    from src.backend.core.verified import load_verified_programmes
    progs = load_verified_programmes()
    return progs[0]["programme_id"], progs[1]["programme_id"]


def test_corrections_extra_fields_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIQ_CORRECTIONS_PATH", str(tmp_path / "c.jsonl"))
    pid, _ = _programme_ids()
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/corrections", json={
            "programmeId": pid, "category": "fee",
            "message": "the fee looks wrong here", "email": "a@b.c"})
        assert r.status_code == 422


def test_corrections_cap_and_dedup_beyond_5000_lines(tmp_path, monkeypatch):
    path = tmp_path / "c.jsonl"
    monkeypatch.setenv("UNIQ_CORRECTIONS_PATH", str(path))
    pid, pid2 = _programme_ids()
    today = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    msg = "duplicate beyond window message"
    with path.open("w") as f:
        f.write(json.dumps({
            "id": "orig1", "programmeId": pid, "category": "fee",
            "message": msg, "at": today,
            "digest": hashlib.sha256(msg.encode()).hexdigest()[:16]}) + "\n")
        for i in range(19):
            f.write(json.dumps({
                "id": f"a{i}", "programmeId": pid, "category": "fee",
                "message": f"old {i}", "at": today,
                "digest": f"d{i}"}) + "\n")
        for i in range(5100):
            f.write(json.dumps({
                "id": f"b{i}", "programmeId": pid2, "category": "fee",
                "message": f"filler {i}", "at": today,
                "digest": f"e{i}"}) + "\n")
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/corrections", json={
            "programmeId": pid, "category": "fee", "message": msg})
        assert r.json().get("duplicate") is True
        reset_rate_limits()
        r = c.post("/api/corrections", json={
            "programmeId": pid, "category": "fee",
            "message": "one more distinct correction here"})
        assert r.status_code == 429  # 20 already today


def test_corrections_concurrent_cap_exact(tmp_path, monkeypatch):
    path = tmp_path / "c.jsonl"
    monkeypatch.setenv("UNIQ_CORRECTIONS_PATH", str(path))
    monkeypatch.setenv("ENABLE_RATE_LIMITING", "false")
    pid, pid2 = _programme_ids()
    today = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    with path.open("w") as f:
        for i in range(19):
            f.write(json.dumps({
                "id": f"a{i}", "programmeId": pid, "category": "fee",
                "message": f"old {i}", "at": today,
                "digest": f"d{i}"}) + "\n")
        for i in range(4000):
            f.write(json.dumps({
                "id": f"b{i}", "programmeId": pid2, "category": "fee",
                "message": f"filler {i}", "at": today,
                "digest": f"e{i}"}) + "\n")
    results, barrier = [], threading.Barrier(30)

    def post(i):
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait()
            r = c.post("/api/corrections", json={
                "programmeId": pid, "category": "fee",
                "message": f"race distinct message {i} here"})
            results.append(r.status_code)

    threads = [threading.Thread(target=post, args=(i,)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(200) == 1  # only one slot left today
    assert results.count(429) == 29


# --- core security helpers ---------------------------------------------------

def test_valid_id_rejects_newline():
    assert valid_id("abc-1")
    assert not valid_id("abc\n")
    assert not valid_id("abc\r\n")
    assert not valid_id(None)


def test_ssrf_ranges():
    for url in ("http://100.64.0.1/",            # CGNAT shared space
                "http://[64:ff9b::a9fe:a9fe]/",  # NAT64 -> metadata IP
                "http://[::ffff:127.0.0.1]/",
                "http://localhost./",
                "http://sub.localhost/",
                "http://198.18.0.1/",
                "http://192.0.2.1/"):            # TEST-NET-1
        assert not is_public_http_url(url), url
    assert is_public_http_url("http://8.8.8.8/")


class _ShortRead(io.RawIOBase):
    def __init__(self, data):
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(3)  # pathological short reads


def test_save_upload_short_reads_and_partial_cleanup(tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    dst = tmp_path / "a.png"
    assert save_upload_capped(_ShortRead(png), str(dst), ".png") == len(png)
    dst2 = tmp_path / "b.png"
    with pytest.raises(UploadTooLarge):
        save_upload_capped(io.BytesIO(png), str(dst2), ".png", max_bytes=10)
    assert not dst2.exists()  # partial file removed
    dst3 = tmp_path / "c.png"
    with pytest.raises(UploadTypeMismatch):
        save_upload_capped(_ShortRead(b"not a png at all......"),
                           str(dst3), ".png")
    assert not dst3.exists()
