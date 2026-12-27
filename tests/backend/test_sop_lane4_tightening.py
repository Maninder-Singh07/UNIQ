"""Lane 4 SOP tightening (27 Dec 2026): fictional profiles only.

Before: thin 861w/10 paras, medium 866w/6, rich 709w/8 (850 target),
empty 833w/13, with generic expansion asserting un-supplied habits
("track record", "I have planned for the cost", "stays to debug",
"project failed first") that the ledger passed as judgement.
After: every profile lands 700-1000 words in 5-7 connected
paragraphs, expansion asserts no invented past/habit, habit claims
from a provider are stripped by the ledger, and an unexpected
provider exception fails over instead of erroring the request.
"""

from types import SimpleNamespace

from src.backend.modules.sop.domain.models import (
    StudentAnswers, UniversityInsights, UniversityTarget)
from src.backend.modules.sop.services.factcheck import (
    clean_fragment_paragraphs)
from src.backend.modules.sop.services.ledger import (
    build_ledger, strip_unsupported_sentences)
from src.backend.modules.sop.services.llm.client import (
    FailoverLLMClient, LLMClient)
from src.backend.modules.sop.services.sop_service import (
    GenerationOptions, SOPService)

TARGET = UniversityTarget(
    university_name="Example University",
    course_name="MSc Computer Science", country="Germany",
    target_word_count=850)

THIN = StudentAnswers(
    current_education="BCA", why_this_field="I like computers",
    why_this_university="Good course",
    career_goals_short_term="Software job")
MEDIUM = StudentAnswers(
    current_education="BCA, graduated 2025, 72 percent.",
    why_this_field="I want to build reliable web services after my "
                   "final year project kept failing under load.",
    why_this_university="The database and distributed systems modules "
                        "match the gaps in my project work.",
    research_or_projects="Built a library seat booking app in Python "
                         "used by 180 students in my department.",
    knowledge_gap="I do not yet understand consensus or query "
                  "optimisation in depth.",
    career_goals_short_term="Backend engineer in the first three years.",
    career_goals_long_term="Lead a small team building auditable platforms.")
RICH = StudentAnswers(
    current_education="BSc Computer Science, graduated 2024, 78 percent.",
    academic_achievements="Top marks in databases and operating systems "
                          "in my final year.",
    why_this_field="Reliable data systems after a helpdesk queue failed "
                   "on duplicated records across three spreadsheets.",
    why_this_university="Database systems modules match my project gaps "
                        "and the programme assesses design decisions "
                        "with evidence.",
    work_experience="Interned 12 weeks, cleaned 40000 records, cut "
                    "duplicates by 62 percent.",
    research_or_projects="Built a helpdesk triage tool for 300 students, "
                         "median first response 9 hours to 4 hours.",
    knowledge_gap="Distributed consensus and query optimisation depth.",
    career_goals_short_term="Data engineer in the first three years.",
    career_goals_long_term="Lead a team building auditable platforms.",
    contribution="I run peer debugging sessions for junior students "
                 "each week.",
    unique_strengths="I document decisions so teammates can check them later.")
EMPTY = StudentAnswers()

INVENTED_PHRASES = [
    "track record of following through",
    "I have planned for",
    "student who stays to debug",
    "failed first",
    "I checked those",
    "I have read enough",
    "real users early",
    "Waterloo",
    "Professor Sharma",
]


def _service(client=None):
    settings = SimpleNamespace(
        llm_providers=[], llm_provider=(None, None, None),
        llm_timeout_seconds=5, llm_max_retries=0, research_enabled=False,
        default_word_target=850, generation_temperature=0.7,
        revision_temperature=0.6, critic_max_iterations=0,
        critic_threshold=0, versions_dir="/tmp/uniq-lane4-versions",
        debug=False, llm_request_budget_seconds=24.0)
    return SOPService(settings, llm_client=client)


def _generate(answers):
    return _service().generate(
        TARGET, answers,
        GenerationOptions(research=False, allow_ai=False,
                          anonymised_demo=True),
        insights=UniversityInsights())


def _assert_complete(out):
    paras = [p for p in out.draft.sop_text.split("\n\n") if p.strip()]
    assert 700 <= out.draft.word_count <= 1000, out.draft.word_count
    assert 5 <= len(paras) <= 7, len(paras)
    assert all(len(p.split()) >= 25 for p in paras)
    assert out.evidence_ledger["passed"] is True
    assert out.evidence_ledger["unsupported"] == 0
    for phrase in INVENTED_PHRASES:
        assert phrase not in out.draft.sop_text
    # AI-policy honesty stays on every draft; no admission promise.
    assert any("AI-use" in w or "AI policy" in w for w in out.warnings)
    assert "guarantee" not in out.draft.sop_text.lower()
    assert "undetectable" not in out.draft.sop_text.lower()
    return paras


def test_thin_answers_complete_connected_no_invented_habits():
    out = _generate(THIN)
    _assert_complete(out)
    assert any("Thin answers" in w for w in out.warnings)


def test_medium_answers_complete_connected():
    _assert_complete(_generate(MEDIUM))


def test_rich_answers_reach_toward_target_not_just_floor():
    out = _generate(RICH)
    _assert_complete(out)
    # Was 709 against the 850 target; now expanded toward it.
    assert out.draft.word_count >= 770


def test_empty_answers_useful_placeholder_draft_not_error():
    out = _generate(EMPTY)
    paras = _assert_complete(out)
    assert "[" in out.draft.sop_text  # placeholders to fill, not invented facts
    assert "]. " in out.draft.sop_text or out.draft.sop_text.rstrip().endswith("].") \
        or "]\n" in out.draft.sop_text
    assert len(paras) <= 7


def test_ledger_strips_invented_habit_and_planning_claims():
    draft = (
        "I want to build reliable systems. "
        "I have planned for the workload, the move, and the cost. "
        "I have a track record of following through on hard things. "
        "I prepare before I arrive every day. "
        "I checked those modules against my gap. "
        "I will prepare carefully and I intend to document decisions.")
    ledger = build_ledger(draft, MEDIUM, TARGET)
    assert not ledger.passed
    clean, removed = strip_unsupported_sentences(draft, MEDIUM, TARGET)
    assert len(removed) == 4
    assert "planned for" not in clean
    assert "track record" not in clean
    assert "I will prepare carefully" in clean  # intention stays
    assert build_ledger(clean, MEDIUM, TARGET).passed


def test_ledger_strips_invented_name():
    draft = ("I want to build reliable systems. "
             "I worked with Professor Sharma on a secret project.")
    clean, removed = strip_unsupported_sentences(draft, MEDIUM, TARGET)
    assert removed
    assert "Sharma" not in clean


def test_paragraph_cap_merges_fragments():
    text = "\n\n".join(
        " ".join(["word"] * 30) + f" end{i}." for i in range(12))
    clean = clean_fragment_paragraphs(text)
    paras = [p for p in clean.split("\n\n") if p.strip()]
    assert len(paras) == 7
    assert len(clean.split()) == len(text.split())


class _Boom(LLMClient):
    def __init__(self):
        super().__init__(api_key="fake", model="boom")

    def complete_json(self, *args, **kwargs):
        raise RuntimeError("unexpected SDK explosion")


class _Good(LLMClient):
    def __init__(self):
        super().__init__(api_key="fake", model="good")

    def complete_json(self, *args, validate=None, **kwargs):
        para = (
            "I want to build reliable web services, and my final year "
            "project kept failing under load, which showed me where my "
            "training stops. I built a library seat booking app in "
            "Python used by 180 students in my department, and I do not "
            "yet understand consensus or query optimisation in depth. "
            "The database and distributed systems modules match the "
            "gaps in my project work, and that is why I am applying to "
            "the MSc Computer Science programme at Example University. "
            "After graduating I want to work as a backend engineer, "
            "then lead a small team building auditable platforms. ")
        data = {"sop_text": "\n\n".join([para] * 8),
                "key_points": ["evidence"]}
        if validate is not None:
            problem = validate(data)
            assert problem is None, problem
        return data


def test_unexpected_provider_error_fails_over_not_500():
    client = FailoverLLMClient([("boom", _Boom()), ("good", _Good())])
    out = _service(client).generate(
        TARGET, MEDIUM, GenerationOptions(research=False),
        insights=UniversityInsights())
    assert out.provider == "good"
    assert 700 <= out.draft.word_count <= 1000


def test_all_providers_explode_template_still_useful():
    client = FailoverLLMClient([("boom", _Boom()), ("boom2", _Boom())])
    out = _service(client).generate(
        TARGET, MEDIUM, GenerationOptions(research=False),
        insights=UniversityInsights())
    assert out.provider == "template"
    _assert_complete(out)
