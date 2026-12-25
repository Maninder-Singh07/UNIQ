"""
Environment-driven configuration.

Everything tunable lives here so nothing is hardcoded at a call site. Values
are read once at import and cached, so the app fails fast on a bad config
rather than midway through a student's request.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import ClassVar, List, NamedTuple, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .env import get_openai_key, load_env


class ProviderConfig(NamedTuple):
    """One configured LLM provider route, in failover priority order."""

    name: str  # "openai" | "nvidia" | "gemini" | "groq" | ... | "ollama"
    api_key: str
    base_url: Optional[str]
    model: str


class Settings(BaseSettings):
    """
    All configuration for the SOP service.

    Env vars are read with the `SOP_` prefix, except `OPENAI_API_KEY` which
    keeps its conventional name so existing deployments/secrets managers work
    unchanged.
    """

    model_config = SettingsConfigDict(
        env_prefix="SOP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- Service identity / runtime -------------------------------------
    app_name: str = "sop-agent"
    environment: str = Field(default="development")
    debug: bool = False
    log_level: str = Field(default="INFO")
    log_format: str = Field(default="json", description="'json' or 'console'")

    # -- HTTP -----------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8000
    root_path: str = Field(
        default="",
        description="Set when mounted behind a proxy at a sub-path, e.g. '/sop'.",
    )
    cors_origins: List[str] = Field(
        default_factory=list,
        description="Allowed browser origins. Irrelevant in embedded mode: the "
        "SOP router has no CORS middleware of its own and is reached via the "
        "Next.js /api proxy (same-origin), with CORS handled by the host app. "
        "Leave empty.",
    )

    # -- Service-to-service auth ----------------------------------------
    api_key: Optional[str] = Field(
        default=None,
        description="If set, callers must send it as 'X-API-Key'. Leave unset "
        "for local dev or when network isolation is the only boundary.",
    )

    # -- LLM ------------------------------------------------------------
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    model: str = Field(default="gpt-4o-mini")
    llm_base_url: Optional[str] = Field(
        default=None,
        description="OpenAI-compatible base URL override (SOP_LLM_BASE_URL). "
        "Auto-set for NVIDIA/Gemini/Groq/OpenRouter/Ollama when unset.",
    )
    llm_timeout_seconds: float = 18.0
    llm_max_retries: int = 0
    # -- Cross-provider failover (only active with >= 2 providers) -------
    # With a single provider the two settings above govern exactly as
    # before. With several keys configured, a failed call (401/404/429/
    # timeout/5xx/unparseable) moves to the next provider instead of
    # dropping to template mode; SDK retries are disabled per provider
    # because failover is the retry. Bounds keep one request inside the
    # frontend's 120s limit (research already caps itself at 4s):
    #   Live 25 Dec: Vercel rewrite proxy killed draft at ~38s, so the
    #   whole LLM budget must finish well under the proxy limit:
    #   attempt cap 10s, total budget 24s, then template fallback ships.
    llm_attempt_timeout_seconds: float = Field(
        default=10.0,
        description="Per-provider attempt cap in failover mode "
        "(SOP_LLM_ATTEMPT_TIMEOUT_SECONDS).",
    )
    llm_request_budget_seconds: float = Field(
        default=24.0,
        description="Total LLM wall-clock budget for one generate/revise "
        "request across generation, critic revisions and fact-fix "
        "(SOP_LLM_REQUEST_BUDGET_SECONDS). Later passes get whatever "
        "time remains and fail fast when it is gone.",
    )
    llm_max_provider_attempts: int = Field(
        default=4, ge=1, le=8,
        description="Max providers tried per LLM call in failover mode "
        "(SOP_LLM_MAX_PROVIDER_ATTEMPTS).",
    )
    llm_provider_cooldown_seconds: float = Field(
        default=90.0,
        description="After a provider fails it is tried last for this "
        "long, so critic revisions go straight to a working provider "
        "(SOP_LLM_PROVIDER_COOLDOWN_SECONDS).",
    )
    generation_temperature: float = 0.7
    revision_temperature: float = 0.6

    # -- University research --------------------------------------------
    research_enabled: bool = Field(
        default=True,
        description="Global kill switch. Per-request `options.research=false` "
        "can also disable it for a single call.",
    )
    research_max_pages: int = 2
    research_page_timeout_seconds: float = 4.0
    research_max_results_per_query: int = 3

    # -- SOP defaults ---------------------------------------------------
    default_word_target: int = Field(
        default=1000, description="Midpoint of the standard 800-1200 SOP range."
    )
    max_word_target: int = 5000
    max_feedback_length: int = 2000
    max_sop_text_length: int = 60000

    # -- Agent-2 intelligence layer --------------------------------------
    versions_dir: str = Field(
        default=os.path.join("storage", "data", "sops"),
        description="Directory for SOP version files (JSON per student+target).",
    )
    critic_threshold: int = Field(
        default=80,
        description="Overall critic score at or above which no auto-revision runs.",
    )
    critic_max_iterations: int = Field(
        default=2, ge=0, le=5,
        description="Max AI revision passes after the first draft.",
    )

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, v: str) -> str:
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        upper = v.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return upper

    @field_validator("log_format")
    @classmethod
    def _validate_log_format(cls, v: str) -> str:
        lower = v.lower()
        if lower not in {"json", "console"}:
            raise ValueError("log_format must be 'json' or 'console'")
        return lower

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        """Accepts a comma-separated string so it's easy to set in Docker/env."""
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    # Free OpenAI-compatible providers: env key name -> (base_url, default model)
    # Verified 22 Dec 2026 (see workspace FREE_API_RESEARCH.md). Order = priority.
    # NOTE: Groq retired llama-3.3-70b-versatile on free tier Aug 2026;
    # Gemini 2.5 Flash deprecated Dec 2026. Keep defaults current.
    _FREE_PROVIDERS = {
        "NVIDIA_API_KEY": ("https://integrate.api.nvidia.com/v1", "nvidia/nemotron-3-ultra-550b-a55b"),
        "GEMINI_API_KEY": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-3.8-flash"),
        "GROQ_API_KEY": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
        "OPENROUTER_API_KEY": ("https://openrouter.ai/api/v1", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        "SAMBANOVA_API_KEY": ("https://api.sambanova.ai/v1", "gpt-oss-120b"),
        "COHERE_API_KEY": ("https://api.cohere.ai/compatibility/v1", "command-a-03-2025"),
    }

    # Local Ollama (https://ollama.com): OpenAI-compatible, no API key.
    # Opt-in only -- enabled when OLLAMA_BASE_URL and/or OLLAMA_MODEL is set,
    # so a machine without Ollama never silently leaves template mode.
    # Lowest priority: cloud free providers (NVIDIA NIM preferred) win.
    # Small models only on this VM (7.8GB RAM, mostly used): llama3.2:3b or
    # qwen2.5:3b, and expect slow CPU generation. Do not pull large models.
    _OLLAMA_DEFAULT_BASE_URL: ClassVar[str] = "http://localhost:11434/v1"
    _OLLAMA_DEFAULT_MODEL: ClassVar[str] = "llama3.2:3b"
    # OpenAI SDK requires a non-empty key string; Ollama ignores its value.
    _OLLAMA_PLACEHOLDER_KEY: ClassVar[str] = "ollama"

    @classmethod
    def _normalize_ollama_base_url(cls, raw: Optional[str]) -> str:
        """Accept 'http://localhost:11434' or '.../v1[/]' -> '.../v1'."""
        url = (raw or "").strip().rstrip("/") or cls._OLLAMA_DEFAULT_BASE_URL
        if not url.endswith("/v1"):
            url = f"{url}/v1"
        return url

    @property
    def llm_providers(self) -> List[ProviderConfig]:
        """
        Every configured provider, in failover priority order:
        OpenAI > NVIDIA > Gemini > Groq > OpenRouter > SambaNova >
        Cohere > Ollama. Set several keys at once for redundancy; the
        first provider that answers wins.

        `SOP_MODEL` and `SOP_LLM_BASE_URL` overrides apply to the PRIMARY
        (first configured) provider only -- a model id or endpoint meant
        for one provider would 404 on another. Every later provider uses
        its own default base URL + model from `_FREE_PROVIDERS` (Ollama:
        `OLLAMA_MODEL` / its default). For multi-key redundancy leave
        both overrides unset unless the primary needs a specific model.
        """
        providers: List[ProviderConfig] = []
        if self.openai_api_key:
            providers.append(ProviderConfig(
                "openai", self.openai_api_key, self.llm_base_url, self.model,
            ))
        for env_name, (base_url, default_model) in self._FREE_PROVIDERS.items():
            key = os.environ.get(env_name)
            if not key:
                continue
            if not providers:
                # Primary: honour SOP_MODEL / SOP_LLM_BASE_URL overrides.
                model = self.model if self.model != "gpt-4o-mini" else default_model
                providers.append(ProviderConfig(
                    env_name.removesuffix("_API_KEY").lower(),
                    key, self.llm_base_url or base_url, model,
                ))
            else:
                providers.append(ProviderConfig(
                    env_name.removesuffix("_API_KEY").lower(),
                    key, base_url, default_model,
                ))
        # Evidence-ranked order override (benchmark decides; see
        # sop-upgrade/BENCHMARK.md). Names: openai,nvidia,gemini,groq,
        # openrouter,sambanova,cohere. Unlisted keep relative order after.
        _order = [x.strip().lower() for x in
                  os.environ.get("SOP_PROVIDER_ORDER", "").split(",") if x.strip()]
        if _order:
            providers.sort(key=lambda pr: _order.index(pr.name)
                           if pr.name in _order else len(_order))
        ollama_base_url = os.environ.get("OLLAMA_BASE_URL")
        ollama_model = os.environ.get("OLLAMA_MODEL")
        if ollama_base_url or ollama_model:
            if not providers:
                model = (
                    (ollama_model or "").strip()
                    or (self.model if self.model != "gpt-4o-mini" else "")
                    or self._OLLAMA_DEFAULT_MODEL
                )
                base_url = self._normalize_ollama_base_url(
                    ollama_base_url or self.llm_base_url
                )
            else:
                model = (ollama_model or "").strip() or self._OLLAMA_DEFAULT_MODEL
                base_url = self._normalize_ollama_base_url(ollama_base_url)
            providers.append(ProviderConfig(
                "ollama", self._OLLAMA_PLACEHOLDER_KEY, base_url, model,
            ))
        return providers

    @property
    def llm_provider(self):
        """(api_key, base_url, model) of the primary provider, if any."""
        providers = self.llm_providers
        if providers:
            primary = providers[0]
            return primary.api_key, primary.base_url, primary.model
        return None, self.llm_base_url, self.model

    @property
    def ai_enabled(self) -> bool:
        """True when any LLM provider (key-based or local Ollama) is set."""
        return bool(self.llm_provider[0])

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached accessor -- import this, never instantiate Settings directly."""
    # Resolve the OpenAI key from the process env OR the repo-root .env file.
    # This was the root cause of the app running permanently in template mode:
    # nothing ever loaded .env, so a configured key was silently ignored.
    load_env()
    # OPENAI_API_KEY is aliased (no SOP_ prefix), so pass it explicitly:
    # BaseSettings applies env_prefix to field names, not to aliases.
    return Settings(OPENAI_API_KEY=get_openai_key())
