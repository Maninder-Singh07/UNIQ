from datetime import date
from src.backend.core.intakes import future_intakes, intake_error
from src.backend.services.university_service import get_meta, search, validate_profile

def test_future_intakes_dec_2026():
    assert future_intakes(date(2026,12,25))[:3] == ["Summer 2027","Fall 2027","Spring 2028"]
    assert "Fall 2026" not in future_intakes(date(2026,12,25))

def test_past_intake_rejected():
    assert intake_error("Fall 2026", date(2026,12,25))
    assert intake_error("Fall 2027", date(2026,12,25)) is None
    out = search({"targetCourse":"Computer Science","degreeLevel":"Master's","intakeSession":"Fall 2026"})
    assert out["ranked"] == [] and "already started" in out["courseNote"]
    assert validate_profile({"intakeSession":"Fall 2026"})["intake"]["ok"] is False

def test_meta_intakes_future():
    assert get_meta()["intakes"] == future_intakes()
