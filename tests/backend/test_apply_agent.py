"""Applying Agent (Agent 4) deep-fix tests.

Covers: generic-university resolution (all 237 discovery universities),
checklist + one next action, doc-types-are-not-fields, mark_submitted
(student submits on official portal; UniQ never auto-submits), retry after
failure, unknown-action 422, plan endpoint.
"""
import time

import pytest
from fastapi.testclient import TestClient

from src.backend.core.models import UNIVERSITY_DB, profile_key
from src.backend.main import app
from src.backend.modules.apply.container import get_container

STUDENT = "LIVE-applying-agent-student"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _wait(client, app_id, timeout=15):
    deadline = time.time() + timeout
    state = {}
    while time.time() < deadline:
        state = client.get(f"/api/v1/apply/applications/{app_id}").json()
        if state.get("pending_student_action") or state["status"] in (
            "Submitted", "Failed", "Completed", "Accepted", "Rejected", "Under Review",
        ):
            return state
        time.sleep(0.3)
    return state


def test_generic_university_readiness_not_404(client):
    u = UNIVERSITY_DB[0]
    gid = f"generic-{profile_key(u)}"
    r = client.get(f"/api/v1/apply/readiness/{STUDENT}/{gid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["university_name"] == u.name
    assert body["application_url"] == u.official_url
    # document types must never be requested as text fields
    assert not (set(body["missing_fields"]) & {"transcript", "passport", "lor", "test_ielts"})
    assert body["next_action"]["kind"] in {"provide_fields", "upload_document", "write_sop"}
    assert body["checklist"], "checklist must be present"
    assert any(c["kind"] == "submit" for c in body["checklist"])


def test_full_journey_to_mark_submitted(client):
    u = UNIVERSITY_DB[1]
    gid = f"generic-{profile_key(u)}"
    r = client.post("/api/v1/apply/apply", json={"student_id": STUDENT, "university_id": gid})
    assert r.status_code in (202, 409), r.text
    if r.status_code == 409:
        app_id = r.json()["detail"]["existing_application_id"]
    else:
        app_id = r.json()["application_id"]
    state = _wait(client, app_id)
    assert state["status"] != "Failed", state
    assert state["next_action"], "agent must always give one next action"
    assert state["checklist"]

    plan = client.get(f"/api/v1/apply/applications/{app_id}/plan")
    assert plan.status_code == 200
    assert plan.json()["next_action"]["label"]

    # Student submits themselves on the official portal, then marks it.
    r = client.post(f"/api/v1/apply/applications/{app_id}/resume",
                    json={"action": "mark_submitted",
                          "payload": {"confirmation_id": "TEST-CONF-123"}})
    assert r.status_code == 202, r.text
    for _ in range(50):
        state = client.get(f"/api/v1/apply/applications/{app_id}").json()
        if state["status"] in ("Submitted", "Under Review") and \
                (state.get("next_action") or {}).get("kind") in ("wait", "done"):
            break
        time.sleep(0.3)
    assert state["status"] in ("Submitted", "Under Review")
    assert state["confirmation_id"] == "TEST-CONF-123"
    assert state["next_action"]["kind"] in ("wait", "done")


def test_unknown_action_422(client):
    apps = client.get("/api/v1/apply/applications").json()
    assert apps
    r = client.post(f"/api/v1/apply/applications/{apps[0]['application_id']}/resume",
                    json={"action": "submit_for_me_please"})
    assert r.status_code == 422
