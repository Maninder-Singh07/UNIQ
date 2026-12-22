"""Ollama SOP provider resolution (local, no key, opt-in, lowest priority).

No Ollama server or model is contacted: these tests only check which
(api_key, base_url, model) tuple Settings resolves from the environment.
"""

import pytest

from src.backend.modules.sop.config.settings import Settings

_PROVIDER_ENV = [
    "OPENAI_API_KEY",
    "NVIDIA_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "SAMBANOVA_API_KEY",
    "COHERE_API_KEY",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "SOP_MODEL",
    "SOP_LLM_BASE_URL",
]


@pytest.fixture(autouse=True)
def _clean_provider_env(monkeypatch):
    for name in _PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)


def _settings(**kwargs):
    kwargs.setdefault("OPENAI_API_KEY", None)
    return Settings(_env_file=None, **kwargs)


def test_ollama_not_enabled_by_default():
    settings = _settings()
    assert settings.ai_enabled is False
    assert settings.llm_provider[0] is None


def test_ollama_model_only_uses_default_base_url(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b")
    settings = _settings()
    assert settings.ai_enabled is True
    key, base_url, model = settings.llm_provider
    assert key  # non-empty placeholder; Ollama needs no real key
    assert base_url == "http://localhost:11434/v1"
    assert model == "qwen2.5:3b"


def test_ollama_base_url_only_uses_small_default_model(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    key, base_url, model = _settings().llm_provider
    assert key
    assert base_url == "http://localhost:11434/v1"  # /v1 appended
    assert model == "llama3.2:3b"


def test_ollama_base_url_trailing_slash_normalized(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1/")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    _, base_url, _ = _settings().llm_provider
    assert base_url == "http://127.0.0.1:11434/v1"


def test_cloud_key_beats_ollama(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-nvidia-key")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    key, base_url, model = _settings().llm_provider
    assert key == "test-nvidia-key"
    assert base_url == "https://integrate.api.nvidia.com/v1"
    assert model == "nvidia/nemotron-3-ultra-550b-a55b"
