"""Evidence ledger (SOP V2 P0): sentence-to-source tracing + grounding gate."""

from src.backend.modules.sop.domain.models import StudentAnswers, UniversityTarget
from src.backend.modules.sop.services.ledger import build_ledger

ANSWERS = StudentAnswers(
    current_education="BCA from IITM Janakpuri, CGPA 8.1, graduating 2027.",
    research_or_projects=(
        "I built a hostel room allocation system in Python that cut "
        "manual allocation time for 400 students."
    ),
    why_this_field="I want to understand how distributed systems fail.",
    career_goals_long_term="I aim to work on reliable backend infrastructure.",
)
TARGET = UniversityTarget(
    university_name="Technical University of Munich",
    course_name="MSc Informatics",
    country="Germany",
)


def test_supported_sentence_traces_to_answer():
    ledger = build_ledger(
        "I built a hostel room allocation system in Python for 400 students.",
        ANSWERS, TARGET,
    )
    entry = ledger.entries[0]
    assert entry.status == "supported"
    assert entry.source_label == "Your projects / research"
    assert "hostel" in (entry.source_excerpt or "")
    assert ledger.passed


def test_invented_number_flagged_unsupported():
    ledger = build_ledger(
        "I built a hostel room allocation system used by 9000 students.",
        ANSWERS, TARGET,
    )
    entry = ledger.entries[0]
    assert entry.status == "unsupported"
    assert any("9000" in f for f in entry.flags)
    assert not ledger.passed


def test_invented_entity_flagged_unsupported():
    ledger = build_ledger(
        "During my internship at Google Research I trained ranking models.",
        ANSWERS, TARGET,
    )
    assert ledger.entries[0].status == "unsupported"
    assert not ledger.passed


def test_judgement_sentence_not_flagged():
    ledger = build_ledger(
        "I believe careful engineering matters more than clever shortcuts.",
        ANSWERS, TARGET,
    )
    assert ledger.entries[0].status == "judgement"
    assert ledger.passed


def test_target_sentence_traces_to_target():
    ledger = build_ledger(
        "The MSc Informatics programme at the Technical University of "
        "Munich in Germany fits the direction I have chosen.",
        ANSWERS, TARGET,
    )
    assert ledger.entries[0].status == "supported"
    assert ledger.entries[0].source_label == "University and course you chose"


def test_verified_entity_counts_as_source():
    ledger = build_ledger(
        "The Distributed Systems chair runs the seminar I hope to join.",
        ANSWERS, TARGET, verified_entities={"Distributed Systems"},
    )
    assert ledger.entries[0].status != "unsupported"


def test_counts_and_gate_in_dict():
    text = (
        "I built a hostel room allocation system in Python for 400 students. "
        "I believe careful engineering matters more than clever shortcuts. "
        "I published three papers at NeurIPS in 2024."
    )
    data = build_ledger(text, ANSWERS, TARGET).to_dict()
    assert data["total"] == 3
    assert data["supported"] == 1
    assert data["judgement"] == 1
    assert data["unsupported"] == 1
    assert data["passed"] is False


def test_rhetorical_transitions_not_flagged():
    # Template transition sentences found false-flagging in live test.
    text = (
        "What I have built and measured says more than any summary of it. "
        "There is a clear limit to what that experience taught me. "
        "Closing that gap is the academic centre of this application."
    )
    ledger = build_ledger(text, ANSWERS, TARGET)
    assert ledger.unsupported == 0
    assert ledger.passed


def test_untraced_first_person_claim_flagged():
    ledger = build_ledger(
        "I founded a robotics club and mentored junior students weekly.",
        ANSWERS, TARGET,
    )
    assert ledger.entries[0].status == "unsupported"


def test_empty_draft_passes_with_zero_entries():
    data = build_ledger("", ANSWERS, TARGET).to_dict()
    assert data["total"] == 0
    assert data["passed"] is True
