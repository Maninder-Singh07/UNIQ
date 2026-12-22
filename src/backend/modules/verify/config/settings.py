"""
Environment-driven configuration for the Document Verification module.

Mirrors the SOP module's settings shape so both embedded modules read config
the same way. Values are read once and cached. The Anthropic key is resolved
through ``env.py`` (which loads the repo-root ``.env`` first) rather than the
pydantic ``env_file`` -- the host never calls ``load_dotenv()`` and a relative
``env_file`` is CWD-dependent, both of which silently dropped the key before.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .env import get_anthropic_key, load_env


class Settings(BaseSettings):
    """All configuration for the Document Verification service."""

    model_config = SettingsConfigDict(
        env_prefix="VERIFY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "document-verifier"
    environment: str = Field(default="development")
    log_level: str = Field(default="INFO")

    # -- LLM (application-form cross-check) -------------------------------
    anthropic_api_key: Optional[str] = Field(default=None, alias="ANTHROPIC_API_KEY")
    model: str = Field(default="claude-sonnet-4-6")
    llm_timeout_seconds: float = 60.0

    @property
    def ai_enabled(self) -> bool:
        """True when an Anthropic key is configured; otherwise fuzzy fallback."""
        return bool(self.anthropic_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached accessor -- import this, never instantiate Settings directly."""
    # Resolve the Anthropic key from the process env OR the repo-root .env file.
    # Nothing in the host loaded .env before, so a configured key was silently
    # ignored and the cross-check stayed on its fuzzy fallback permanently.
    load_env()
    # ANTHROPIC_API_KEY is aliased (no VERIFY_ prefix), so pass it explicitly:
    # BaseSettings applies env_prefix to field names, not to aliases.
    return Settings(ANTHROPIC_API_KEY=get_anthropic_key())
