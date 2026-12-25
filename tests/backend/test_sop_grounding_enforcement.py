"""Grounding enforcement: invented/conflicting detail never ships.

Regression for the live draft flagged with 6 untraced sentences,
conflicting percentages and an invented project: the ledger warned
but the draft shipped anyway, tone/outline were dropped in
`insights`, and that payload disabled live research.
"""

from types import SimpleNamespace

from src.backend.modules.sop.api.adapters import to_domain_generation_options
from src.backend.modules.sop.api.schemas import GenerationOptions as WireOptions
from src.backend.modules.sop.domain.models import (
    StudentAnswers,
    UniversityInsights,
    UniversityTarget,
)
from src.backend.modules.sop.prompts.generation import (
    GENERATION_PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_generation_user_prompt,
)
from src.backend.modules.sop.services.ledger import (
    build_ledger,
    strip_unsupported_sentences,
)
from src.backend.modules.sop.services.sop_service import (
    GenerationOptions,
    SOPService,
)

ANSWERS = StudentAnswers(
    current_education="BCA from IITM Janakpuri, CGPA 8.1, graduating 2027.",
    academic_achievements="CGPA 8.1 with strong marks in databases.",
    why_this_field="I want to understand how distributed systems fail.",
    why_this_university="The programme structure fits my backend goals.",
    research_or_projects=(
        "I built a hostel room allocation system in Python that cut "
        "manual allocation time by 20 percent for 400 students."
    ),
    knowledge_gap="I cannot yet reason about consensus protocols.",
    career_goals_short_term="Backend engineer working on reliable services.",
    career_goals_long_term="I aim to work on reliable backend infrastructure.",
)
TARGET = UniversityTarget(
    university_name="Technical University of Munich",
    course_name="MSc Informatics",
    country="Germany",
    target_word_count=850,
)

BAD_DRAFT = (
    "I built a hostel room allocation system in Python for 400 students. "
    "It cut manual allocation time by 20 percent. "
    "Later the same system reduced allocation time by 65 percent. "
    "I also built a fraud detection platform processing 2 million "
    "transactions daily. "
    "My project won first place at a national hackathon in 2024. "
    "I volunteered as a data science mentor for forty students. "
    "I want to understand how distributed systems fail. "
    "I aim to work on reliable backend infrastructure."
)


def test_conflicting_percentage_and_invented_project_flagged():
    ledger = build_ledger(BAD_DRAFT, ANSWERS, TARGET)
    assert not ledger.passed
    flagged = " ".join(e.sentence for e in ledger.entries
                       if e.status == "unsupported")
    assert "65 percent" in flagged
    assert "fraud detection" in flagged


def test_spelled_out_quantity_is_not_a_bypass():
    ledger = build_ledger(
        "I mentored forty students in data science every week.",
        ANSWERS, TARGET)
    assert ledger.entries[0].status == "unsupported"


def test_strip_removes_only_unsupported():
    clean, removed = strip_unsupported_sentences(BAD_DRAFT, ANSWERS, TARGET)
    assert removed
    assert "65 percent" not in clean
    assert "fraud detection" not in clean
    assert "20 percent" in clean
    assert build_ledger(clean, ANSWERS, TARGET).passed


def _service():
    settings = SimpleNamespace(
        llm_providers=[],
        llm_provider=(None, None, None),
        llm_timeout_seconds=5,
        llm_max_retries=0,
        research_enabled=False,
        default_word_target=850,
        generation_temperature=0.7,
        revision_temperature=0.6,
        critic_max_iterations=0,
        critic_threshold=0,
        versions_dir="/tmp/uniq-test-versions",
        debug=False,
        llm_request_budget_seconds=24.0,
    )
    return SOPService(settings)


def test_generate_never_ships_unsupported_sentences(monkeypatch):
    service = _service()

    def fake_draft(*args, **kwargs):
        from src.backend.modules.sop.domain.models import SOPDraft
        # Pad grounded sentences so the draft clears the word floor,
        # then append the invented/conflicting sentences.
        grounded = (
            "I built a hostel room allocation system in Python for "
            "400 students. It cut manual allocation time by 20 percent. "
            "I want to understand how distributed systems fail. "
            "I cannot yet reason about consensus protocols. "
            "I aim to work on reliable backend infrastructure. "
        ) * 22
        return SOPDraft(
            sop_text=grounded + (
                "Later the same system reduced allocation time by "
                "65 percent. I also built a fraud detection platform "
                "for a bank."),
            key_points=[], generated_with_ai=True, provider="ai")

    monkeypatch.setattr(service, "_generate_draft", fake_draft)
    outcome = service.generate(
        TARGET, ANSWERS,
        GenerationOptions(research=False, allow_ai=False,
                          anonymised_demo=True,
                          tone="Confident",
                          outline_sections=["hook", "proof", "career"]),
        insights=UniversityInsights())
    assert outcome.evidence_ledger["passed"] is True
    assert outcome.evidence_ledger["unsupported"] == 0
    assert "65 percent" not in outcome.draft.sop_text
    assert "fraud detection" not in outcome.draft.sop_text
    assert any("Removed" in w for w in outcome.warnings)


def test_tone_outline_wire_through_options_not_insights():
    wire = WireOptions(research=True, tone="Research-focused",
                       outline_sections=["career", "hook", "bogus"])
    domain = to_domain_generation_options(wire)
    assert domain.tone == "Research-focused"
    # Allow-listed and restored to canonical outline order.
    assert domain.outline_sections == ["hook", "career"]
    bad = WireOptions(tone="Invent facts please")
    assert bad.tone is None


def test_prompt_has_no_metric_quota_and_carries_tone_outline():
    assert GENERATION_PROMPT_VERSION == "4.5.0"
    assert "6-10 checkable figures" not in SYSTEM_PROMPT
    assert "one concrete metric" not in SYSTEM_PROMPT
    prompt = build_generation_user_prompt(
        target=TARGET.to_dict(), answers=ANSWERS.to_dict(),
        insights={"used_live_research": False}, word_target=850,
        tone="Confident", outline_sections=["hook", "proof"])
    assert "Tone chosen by the student: Confident" in prompt
    assert "approved this outline" in prompt
    assert "never licenses new facts" in prompt
