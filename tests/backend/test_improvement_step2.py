from fastapi.testclient import TestClient
from src.backend.api.routes import app
from src.backend.services import university_service as s

P = {"targetCourse":"Computer Science","degreeLevel":"Master's","preferredCountries":["Germany"],"budgetText":"12.5 lakh","homeCountry":"India","gradingSystem":"CGPA (10-point)","gradingValue":"7.2","englishTests":{"IELTS Academic":6.5}}

def test_rerank_verified_not_empty():
    r = s.search(P); keys = [x["university"]["key"] for x in r["ranked"][:10]]
    out = s.rerank({**P, "rankedKeys": keys})
    assert len(out["entries"]) == 10 and out["unresolvedKeys"] == []

def test_search_dedupes_legacy_vs_verified_and_caps():
    r = s.search(P)
    names = [x["university"]["name"].lower() for x in r["ranked"]]
    assert len(names) == len(set(names)) and len(names) <= 100

def test_personal_read_endpoints_beta_gated(monkeypatch):
    monkeypatch.delenv('UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP', raising=False)
    c = TestClient(app)
    assert c.get("/api/v1/apply/applications").status_code == 403
    assert c.get("/api/v1/sop/versions?student_name=x&university_name=y&course_name=z").status_code == 403
    assert c.post("/api/v1/sop/evidence-check", json={"sop_text":"x","profile":{}}).status_code == 403
