"""Cross-provider LLM failover for the SOP module.

No network: provider clients are fakes. Covers provider resolution from
env (order, per-provider model/base URL, SOP_MODEL primary-only), the
failover client (404 -> next provider wins, all fail -> LLMError,
budget/attempt/cooldown bounds), and service semantics
(generated_with_ai True via a fallback provider; template, no 500,
when every provider fails; single key = pre-failover behaviour).
"""

import pytest

from src.backend.modules.sop.config.settings import Settings
from src.backend.modules.sop.domain.models import StudentAnswers, UniversityTarget
from src.backend.modules.sop.services.llm.client import (
    FailoverLLMClient,
    LLMClient,
    LLMError,
    llm_deadline,
)
from src.backend.modules.sop.services.sop_service import GenerationOptions, SOPService

_PROVIDER_ENV = [
    "OPENAI_API_KEY", "NVIDIA_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY",
    "OPENROUTER_API_KEY", "SAMBANOVA_API_KEY", "COHERE_API_KEY",
    "OLLAMA_BASE_URL", "OLLAMA_MODEL", "SOP_MODEL", "SOP_LLM_BASE_URL",
]

_PARA = (
    "I am applying to the MSc Computer Science program because my "
    "undergraduate work in machine learning convinced me that rigorous "
    "graduate training is the next step. During my internship I built a "
    "retrieval system for a support team and learned how much careful "
    "evaluation matters in production. I want to study retrieval, "
    "evaluation and trustworthy AI with your faculty, and afterwards "
    "build systems that people can rely on every day. "
    "That standard is stricter than passing, and it is the one I "
    "already apply to my own work every week. Graduate training should "
    "raise it further, and I am ready to be held to it by people who "
    "know the field better than I do. "
)
# Complete-SOP fixture: 6 connected paragraphs, 700+ words. A short
# stub is now a provider failure, so fixtures must be full drafts.
_SOP_TEXT = "\n\n".join(
    _PARA + f"Section {i} develops that evidence with the same care "
    "for measurement, honest limits, and results another engineer "
    "could reproduce and check without my help."
    for i in range(1, 7)
)


@pytest.fixture(autouse=True)
def _clean_provider_env(monkeypatch):
    for name in _PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)


def _settings(**kwargs):
    kwargs.setdefault("OPENAI_API_KEY", None)
    return Settings(_env_file=None, **kwargs)


class FakeClient(LLMClient):
    """Scripted provider: each call pops the next behaviour.

    Behaviour is an Exception instance (raised) or a dict (returned).
    `advance` optionally moves a fake clock forward per call to
    simulate a provider hanging until its attempt timeout.
    """

    def __init__(self, behaviours, model="fake-model", clock=None, advance=0.0):
        super().__init__(api_key="test-key", model=model)
        self._behaviours = list(behaviours)
        self._clock = clock
        self._advance = advance
        self.calls = []
        self.timeouts = []

    def complete_json(self, system_prompt, user_prompt, temperature,
                      required_keys=None, timeout=None, validate=None):
        self.calls.append(user_prompt)
        self.timeouts.append(timeout)
        if self._clock is not None and self._advance:
            self._clock[0] += self._advance
        behaviour = self._behaviours.pop(0) if self._behaviours else LLMError("no script")
        if isinstance(behaviour, Exception):
            raise behaviour
        if validate is not None:
            problem = validate(behaviour)
            if problem:
                raise LLMError(problem)
        return behaviour


def _ok():
    return {"sop_text": _SOP_TEXT, "key_points": ["retrieval", "evaluation"]}


# ----------------------------------------------------------------------
# Provider resolution
# ----------------------------------------------------------------------

class TestProviderResolution:
    def test_multi_key_order_models_and_base_urls(self, monkeypatch):
        monkeypatch.setenv("GROQ_API_KEY", "test-groq")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
        monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia")
        providers = _settings().llm_providers
        assert [p.name for p in providers] == ["nvidia", "gemini", "groq"]
        assert providers[0].base_url == "https://integrate.api.nvidia.com/v1"
        assert providers[0].model == "nvidia/nemotron-3-ultra-550b-a55b"
        assert providers[1].base_url == (
            "https://generativelanguage.googleapis.com/v1beta/openai/"
        )
        assert providers[1].model == "gemini-3.8-flash"
        assert providers[2].base_url == "https://api.groq.com/openai/v1"
        assert providers[2].model == "openai/gpt-oss-120b"

    def test_sop_model_and_base_url_apply_to_primary_only(self, monkeypatch):
        monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
        monkeypatch.setenv("SOP_MODEL", "nvidia/custom-model")
        monkeypatch.setenv("SOP_LLM_BASE_URL", "https://example.invalid/v1")
        primary, secondary = _settings().llm_providers
        assert primary.model == "nvidia/custom-model"
        assert primary.base_url == "https://example.invalid/v1"
        # The override must not leak onto the next provider (would 404).
        assert secondary.model == "gemini-3.8-flash"
        assert secondary.base_url.startswith("https://generativelanguage")

    def test_openai_primary_then_free_providers(self, monkeypatch):
        monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia")
        settings = _settings(OPENAI_API_KEY="test-openai")
        assert [p.name for p in settings.llm_providers] == ["openai", "nvidia"]
        assert settings.llm_provider[2] == "gpt-4o-mini"

    def test_single_key_and_no_key_unchanged(self, monkeypatch):
        assert _settings().llm_providers == []
        assert _settings().llm_provider[0] is None
        monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia")
        settings = _settings()
        assert len(settings.llm_providers) == 1
        key, base_url, model = settings.llm_provider
        assert (key, model) == ("test-nvidia", "nvidia/nemotron-3-ultra-550b-a55b")
        assert base_url == "https://integrate.api.nvidia.com/v1"


# ----------------------------------------------------------------------
# Failover client
# ----------------------------------------------------------------------

class TestFailoverClient:
    def test_primary_404_secondary_succeeds(self):
        primary = FakeClient([LLMError("NotFoundError: 404 model not found")])
        secondary = FakeClient([_ok()])
        client = FailoverLLMClient([("nvidia", primary), ("gemini", secondary)])
        data = client.complete_json("sys", "user", 0.7, required_keys=["sop_text"])
        assert data["sop_text"] == _SOP_TEXT
        assert client.last_provider == "gemini"
        assert len(primary.calls) == len(secondary.calls) == 1

    def test_all_providers_fail_raises_llm_error(self):
        client = FailoverLLMClient([
            ("nvidia", FakeClient([LLMError("429 rate limited")])),
            ("gemini", FakeClient([LLMError("401 invalid key")])),
            ("groq", FakeClient([LLMError("503 unavailable")])),
        ])
        with pytest.raises(LLMError) as excinfo:
            client.complete_json("sys", "user", 0.7)
        message = str(excinfo.value)
        assert "All 3 attempted" in message
        assert "nvidia" in message and "gemini" in message and "groq" in message

    def test_budget_bounds_attempt_timeouts_and_count(self):
        clock = [1000.0]
        # Each provider hangs for its full attempt timeout.
        fakes = [
            FakeClient([LLMError("timeout")], clock=clock, advance=35.0)
            for _ in range(3)
        ]
        client = FailoverLLMClient(
            [("nvidia", fakes[0]), ("gemini", fakes[1]), ("groq", fakes[2])],
            attempt_timeout_seconds=35.0,
            total_budget_seconds=50.0,
            clock=lambda: clock[0],
        )
        with pytest.raises(LLMError) as excinfo:
            client.complete_json("sys", "user", 0.7)
        # 35s first attempt, then only 15s of budget remains; the third
        # provider is never started.
        assert fakes[0].timeouts == [35.0]
        assert fakes[1].timeouts == [15.0]
        assert fakes[2].calls == []
        assert "budget exhausted" in str(excinfo.value)

    def test_max_attempts_cap(self):
        fakes = [FakeClient([LLMError("500")]) for _ in range(5)]
        client = FailoverLLMClient(
            [(f"p{i}", f) for i, f in enumerate(fakes)], max_attempts=2,
        )
        with pytest.raises(LLMError):
            client.complete_json("sys", "user", 0.7)
        assert [len(f.calls) for f in fakes] == [1, 1, 0, 0, 0]

    def test_failed_provider_cools_down_then_recovers(self):
        clock = [0.0]
        primary = FakeClient([LLMError("404"), _ok()])
        secondary = FakeClient([_ok(), _ok()])
        client = FailoverLLMClient(
            [("nvidia", primary), ("gemini", secondary)],
            cooldown_seconds=90.0, clock=lambda: clock[0],
        )
        client.complete_json("sys", "user", 0.7)   # nvidia fails, gemini wins
        client.complete_json("sys", "user", 0.7)   # gemini first (cooldown)
        assert len(primary.calls) == 1
        assert len(secondary.calls) == 2
        clock[0] += 91.0                            # cooldown over
        client.complete_json("sys", "user", 0.7)   # nvidia first again
        assert len(primary.calls) == 2
        assert client.last_provider == "nvidia"

    def test_request_deadline_caps_attempt_timeout(self):
        primary = FakeClient([LLMError("timeout")])
        secondary = FakeClient([_ok()])
        client = FailoverLLMClient([("nvidia", primary), ("gemini", secondary)])
        with llm_deadline(20.0):
            client.complete_json("sys", "user", 0.7)
        assert primary.timeouts[0] <= 20.0


# ----------------------------------------------------------------------
# Service semantics
# ----------------------------------------------------------------------

_TARGET = UniversityTarget(
    university_name="University of Toronto",
    course_name="MSc Computer Science",
    degree_level="masters",
)
_ANSWERS = StudentAnswers(
    full_name="Asha Rao",
    current_education="B.Tech Computer Science, VIT Vellore, 2024, CGPA 8.9",
    why_this_field="I became interested in AI after building a chatbot",
    why_this_university="The machine learning group's retrieval work",
    career_goals_short_term="ML engineer role in industry",
)


def _service(tmp_path, llm_client=None, **settings_kwargs):
    settings = _settings(**settings_kwargs)
    settings.versions_dir = str(tmp_path)
    return SOPService(settings, llm_client=llm_client)


class TestServiceSemantics:
    def test_generate_via_secondary_is_generated_with_ai(self, tmp_path):
        primary = FakeClient([LLMError("NotFoundError: 404")], model="nvidia/x")
        secondary = FakeClient([_ok(), _ok(), _ok()], model="gemini-3.8-flash")
        client = FailoverLLMClient([("nvidia", primary), ("gemini", secondary)])
        outcome = _service(tmp_path, client).generate(
            _TARGET, _ANSWERS, options=GenerationOptions(research=False),
        )
        assert outcome.draft.generated_with_ai is True
        assert _SOP_TEXT[:40] in outcome.draft.sop_text
        # Critic/fact passes reuse the working provider, not the dead one.
        assert len(primary.calls) == 1

    def test_all_providers_fail_falls_back_to_template(self, tmp_path):
        client = FailoverLLMClient([
            ("nvidia", FakeClient([LLMError("429")] * 4)),
            ("gemini", FakeClient([LLMError("401")] * 4)),
            ("groq", FakeClient([LLMError("timeout")] * 4)),
        ])
        outcome = _service(tmp_path, client).generate(
            _TARGET, _ANSWERS, options=GenerationOptions(research=False),
        )  # must not raise / 500
        assert outcome.draft.generated_with_ai is False
        assert outcome.draft.sop_text.strip()

    def test_revise_via_secondary_is_generated_with_ai(self, tmp_path):
        client = FailoverLLMClient([
            ("nvidia", FakeClient([LLMError("503")])),
            ("gemini", FakeClient([_ok()])),
        ])
        outcome = _service(tmp_path, client).revise(
            _SOP_TEXT, ["retrieval"], "Make the opening stronger",
            target=_TARGET, answers=_ANSWERS,
        )
        assert outcome.draft.generated_with_ai is True

    def test_single_key_uses_plain_client_unchanged(self, tmp_path, monkeypatch):
        monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia")
        service = _service(tmp_path)
        assert type(service._llm) is LLMClient
        assert service._llm._timeout == 18.0
        assert service._llm._max_retries == 0
        assert service._llm.model == "nvidia/nemotron-3-ultra-550b-a55b"

    def test_multi_key_service_builds_failover_client(self, tmp_path, monkeypatch):
        monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
        monkeypatch.setenv("GROQ_API_KEY", "test-groq")
        service = _service(tmp_path)
        assert isinstance(service._llm, FailoverLLMClient)
        assert service._llm.provider_names == ["nvidia", "gemini", "groq"]
        members = dict(service._llm._providers)
        assert members["gemini"].model == "gemini-3.8-flash"
        assert members["groq"].model == "openai/gpt-oss-120b"
        # Failover replaces SDK retries.
        assert all(m._max_retries == 0 for m in members.values())
