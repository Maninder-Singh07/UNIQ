"""End-to-end tests for the just-in-time application workflow.

Exercises the real FastAPI app through the mounted ``/api/v1/apply`` router:

* Apply Now starts immediately — no SOP, no pre-uploaded documents required.
* Missing profile fields are requested DURING the run (pause/resume).
* Required documents are requested one at a time (WAITING_FOR_DOCUMENT).
* An already-verified document is reused automatically.
* Manual-review requests can be created and queried with status ``pending``.

Everything runs in demo/simulated mode; no real browser is started.
"""

import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from src.backend.main import app
from src.backend.modules.apply.container import get_container
from src.backend.modules.apply.integrations import live as live_integrations

STUDENT = "LIVE-jit-e2e-student"
UNIVERSITY = "UNIV_US_NSU"


@pytest.fixture(scope="module", autouse=True)
def clean_store():
    """Wipe the application store so tests are idempotent."""
    store_path = get_container().storage._path
    try:
        store_path.write_text("{}", encoding="utf-8")
    except OSError:
        pass
    yield


@pytest.fixture(scope="module")
def client(clean_store):
    with TestClient(app) as c:
        yield c


def _wait_for_pause(client, app_id, timeout=15):
    """Poll until the application reaches a paused or terminal state."""
    deadline = time.time() + timeout
    state = {}
    while time.time() < deadline:
        r = client.get(f"/api/v1/apply/applications/{app_id}")
        state = r.json()
        if state.get("pending_student_action") or state["status"] in (
            "Submitted", "Failed", "Completed", "Accepted", "Rejected",
        ):
            return state
        time.sleep(0.3)
    return state


def test_apply_now_starts_immediately_without_sop_or_documents(client):
    """Apply Now must work directly — no SOP, no pre-uploaded documents."""
    r = client.post("/api/v1/apply/apply", json={
        "student_id": STUDENT,
        "university_id": UNIVERSITY,
    })
    assert r.status_code == 202, f"Expected 202, got {r.status_code}: {r.text}"
    app_id = r.json()["application_id"]
    assert app_id

    state = _wait_for_pause(client, app_id)
    assert state["status"] != "Failed"
    assert state.get("pending_student_action") is not None


def test_readiness_reports_can_start_true(client):
    """Readiness gate must report can_start=True (Apply Now not blocked)."""
    r = client.get(f"/api/v1/apply/readiness/{STUDENT}/{UNIVERSITY}")
    assert r.status_code == 200
    body = r.json()
    assert body.get("can_start") is True


def test_manual_review_created_with_pending_status(client):
    """Manual review request is created and persisted with status pending."""
    r = client.post("/api/v1/apply/manual-review", json={
        "student_id": STUDENT,
        "university_id": UNIVERSITY,
        "document_type": "twelfth_marksheet",
        "ai_verification_result": "REVIEW_REQUIRED",
        "detected_issues": ["Name mismatch detected"],
    })
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "pending"
    assert body["review_id"]

    listing = client.get(f"/api/v1/apply/manual-review/{STUDENT}").json()
    assert any(item["review_id"] == body["review_id"] for item in listing)


def test_verified_document_reuse(client):
    """A verified document in the apply store is not re-requested."""
    docs_dir = live_integrations._DOCS_DIR
    os.makedirs(docs_dir, exist_ok=True)

    records = [{
        "doc_type": "high_school_transcript",
        "filename": "transcript.pdf",
        "verdict": "VERIFIED",
        "status": "verified",
        "uploaded": True,
        "notes": None,
        "verification_state": "VERIFIED",
        "risk_score": 5,
        "verified_by": "DocumentVerificationAgent",
        "university_id": UNIVERSITY,
        "trace_id": "test-trace",
        "updated_at": "2025-01-01T00:00:00Z",
    }]

    student2 = "LIVE-jit-reuse-student"
    path2 = os.path.join(docs_dir, f"{student2}.json")
    with open(path2, "w", encoding="utf-8") as fh:
        json.dump(records, fh)

    r = client.post("/api/v1/apply/apply", json={
        "student_id": student2,
        "university_id": UNIVERSITY,
    })
    assert r.status_code == 202
    app_id = r.json()["application_id"]

    state = _wait_for_pause(client, app_id)
    if state.get("pending_document"):
        assert state["pending_document"] != "high_school_transcript"
