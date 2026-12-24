import json, os
from fastapi.testclient import TestClient
from src.backend.api.routes import app

client = TestClient(app)

def test_correction_accepted_for_verified(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIQ_CORRECTIONS_PATH", str(tmp_path / "c.jsonl"))
    r = client.post("/api/corrections", json={"programmeId": "de-passau-msc-computer-science", "category": "fee", "message": "Official page now shows a different semester fee, please recheck.", "website": ""})
    assert r.status_code == 200 and r.json()["ok"]
    rows = (tmp_path / "c.jsonl").read_text().strip().splitlines()
    assert json.loads(rows[0])["category"] == "fee"

def test_correction_rejects_unknown_and_bad_category():
    assert client.post("/api/corrections", json={"programmeId": "nope-nope", "category": "fee", "message": "x" * 20}).status_code == 404
    assert client.post("/api/corrections", json={"programmeId": "de-passau-msc-computer-science", "category": "spam", "message": "x" * 20}).status_code == 422

def test_correction_honeypot_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIQ_CORRECTIONS_PATH", str(tmp_path / "c.jsonl"))
    r = client.post("/api/corrections", json={"programmeId": "de-passau-msc-computer-science", "category": "fee", "message": "x" * 20, "website": "bot"})
    assert r.json()["id"] == "ignored" and not (tmp_path / "c.jsonl").exists()
