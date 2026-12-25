"""Complete-draft guarantee (25 Dec 2026 phone screenshot regression).

A provider returned a 58-word fragment stub naming an invented
university and it shipped as "Your draft". Now: stub output is a
provider failure (failover tries the next provider), invented names
are stripped deterministically, fragment paragraphs are cleaned, and
a draft still under the floor is replaced by a full-length template
SOP. A stub never ships.
"""

import pytest

from src.backend.modules.sop.config.settings import Settings
from src.backend.modules.sop.domain.models import (
    StudentAnswers, UniversityTarget)
from src.backend.modules.sop.services.factcheck import (
    clean_fragment_paragraphs, strip_unsupported_entities)
from src.backend.modules.sop.services.llm.client import (
    FailoverLLMClient, LLMClient, LLMError)
from src.backend.modules.sop.services.sop_service import (
    GenerationOptions, SOPService)

_STUB = (
    "I enjoy solving technical problems\n\n"
    "Academic record: CGPA (10-point) 8.\n\n"
    "English proficiency: IELTS Academic 7.\n\n"
    "I want to study at the University of Waterloo because it is good "
    "and I will work hard and learn many things there for my future."
)

_PARA = (
    "I am applying for this programme because my undergraduate work "
    "showed me exactly where my understanding stops and what training "
    "would close that gap. During my project work I built, measured, "
    "and revised a system other students actually used, and that "
    "experience taught me to attach a number to every claim I make "
    "about improvement. I want the deeper method this degree teaches, "
    "and afterwards I intend to build systems people can rely on. "
    "That standard is stricter than passing, and it is the one I "
    "already apply to my own work every week. Graduate training should "
    "raise it further, and I am ready to be held to it by people who "
    "know the field better than I do. "
)
_FULL = "\n\n".join(
    _PARA + f"Section {i} develops that evidence with the same care "
    "for honest limits and reproducible results."
    for i in range(1, 7)
)

_TARGET = UniversityTarget(
    university_name="Example University",
    course_name="MSc Computer Science", country="Germany",
    target_word_count=850)
_THIN = StudentAnswers(
    current_education="BCA, CGPA 8",
    why_this_field="I enjoy solving technical problems",
    why_this_university="Good course",
    career_goals_short_term="Software job")
_RICH = StudentAnswers(
    current_education="BSc Computer Science, graduated 2024, 78 percent",
    why_this_field="Reliable data systems after a helpdesk queue failed "
                   "on duplicated records across three spreadsheets.",
    why_this_university="Database systems modules match my project gaps.",
    work_experience="Interned 12 weeks, cleaned 40000 records, cut "
                    "duplicates by 62 percent.",
    research_or_projects="Built a helpdesk triage tool for 300 students, "
                         "median first response 9 hours to 4 hours.",
    knowledge_gap="Distributed consensus and query optimisation depth.",
    career_goals_short_term="Data engineer in the first three years.",
    career_goals_long_term="Lead a team building auditable platforms.")


class Fake(LLMClient):
    def __init__(self, behaviours, model="fake"):
        super().__init__(api_key="x", model=model)
        self._b = list(behaviours)
        self.calls = 0

    def complete_json(self, system_prompt, user_prompt, temperature,
                      required_keys=None, timeout=None, validate=None):
        self.calls += 1
        b = self._b.pop(0) if self._b else LLMError("no script")
        if isinstance(b, Exception):
            raise b
        if validate is not None:
            problem = validate(b)
            if problem:
                raise LLMError(problem)
        return b


def _svc(tmp_path, client):
    settings = Settings(_env_file=None, OPENAI_API_KEY=None)
    settings.versions_dir = str(tmp_path)
    return SOPService(settings, llm_client=client)


def _stub():
    return {"sop_text": _STUB, "key_points": ["x"]}


def _full():
    return {"sop_text": _FULL, "key_points": ["evidence"]}


def test_stub_provider_fails_over_to_next_provider(tmp_path):
    stubby = Fake([_stub()] * 5, model="stub-model")
    good = Fake([_full()] * 5, model="good-model")
    client = FailoverLLMClient([("groq", stubby), ("gemini", good)])
    out = _svc(tmp_path, client).generate(
        _TARGET, _RICH, options=GenerationOptions(research=False))
    assert out.draft.word_count >= 600
    assert out.provider == "gemini"
    assert "Waterloo" not in out.draft.sop_text
    assert "Academic record:" not in out.draft.sop_text


def test_all_providers_stub_template_full_length_thin(tmp_path):
    client = FailoverLLMClient([
        ("nvidia", Fake([_stub()] * 8)),
        ("gemini", Fake([_stub()] * 8)),
        ("groq", Fake([_stub()] * 8, model="openai/gpt-oss-120b")),
    ])
    out = _svc(tmp_path, client).generate(
        _TARGET, _THIN,
        options=GenerationOptions(research=False, anonymised_demo=True))
    assert out.draft.word_count >= 600
    assert out.draft.paragraph_count >= 5
    assert out.provider == "template"
    assert "Waterloo" not in out.draft.sop_text
    assert "Academic record:" not in out.draft.sop_text
    assert "IELTS Academic 7" not in out.draft.sop_text
    # Word count metadata matches the real paragraphs.
    assert out.draft.word_count == len(out.draft.sop_text.split())


def test_rich_answers_full_ai_draft_kept(tmp_path):
    client = FailoverLLMClient([("groq", Fake([_full()] * 5))])
    out = _svc(tmp_path, client).generate(
        _TARGET, _RICH, options=GenerationOptions(research=False))
    assert out.draft.generated_with_ai is True
    assert 600 <= out.draft.word_count <= 1100


def test_invented_university_stripped_not_warned():
    text = _FULL + "\n\nI also admire the University of Waterloo and " \
                   "its co-op programme for students like me."
    clean, removed = strip_unsupported_entities(text, _RICH, _TARGET)
    assert "Waterloo" not in clean
    assert removed
    assert len(clean.split()) >= 600


def test_fragment_paragraphs_cleaned():
    text = ("I enjoy solving technical problems\n\n"
            "Academic record: CGPA (10-point) 8.\n\n" + _FULL)
    clean = clean_fragment_paragraphs(text)
    assert "Academic record:" not in clean
    paras = [p for p in clean.split("\n\n") if p.strip()]
    assert all(len(p.split()) >= 25 for p in paras)


def test_revise_stub_rejected_complete_draft_kept(tmp_path):
    client = FailoverLLMClient([("groq", Fake([_stub()] * 5))])
    out = _svc(tmp_path, client).revise(
        _FULL, ["evidence"], "Make the opening stronger",
        target=_TARGET, answers=_RICH)
    assert out.draft.word_count >= 600
    assert "Waterloo" not in out.draft.sop_text
