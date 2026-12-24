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

def test_illogical_inputs_do_not_rank():
    from src.backend.services.university_service import search
    base={"targetCourse":"Computer Science","degreeLevel":"Master's","preferredCountries":["Germany"],"budgetText":"12.5 lakh","gradingSystem":"CGPA (10-point)","gradingValue":"7.2","englishTests":{"IELTS Academic":6.5},"intakeSession":"Fall 2027"}
    for mod in ({"gradingValue":"99"},{"englishTests":{"IELTS Academic":99}},{"backlogs":-5},{"budgetText":"0"}):
        assert search({**base,**mod})["ranked"] == []

def test_counts_match_cards_and_string_guards():
    from src.backend.services.university_service import search
    base={"targetCourse":"Computer Science","degreeLevel":"Master's","preferredCountries":["Germany","UK"],"budgetText":"12.5 lakh","gradingSystem":"CGPA (10-point)","gradingValue":"7.2","englishTests":{"IELTS Academic":6.5},"intakeSession":"Fall 2027"}
    d=search(base); assert d["nRanked"]>=len(d["ranked"]); assert d["nEligible"]+d["nConditional"]+d["nUndetermined"]==d["nRanked"]; assert d["nWithinBudget"]<=d["nRanked"]
    assert search({**base,"englishTests":{"IELTS Academic":"99"}})["ranked"]==[]
    assert search({**base,"backlogs":"999"})["ranked"]==[]
    assert search({**base,"budgetText":"-5 lakh"})["ranked"]==[]
