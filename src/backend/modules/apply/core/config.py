"""Configuration Manager (stdlib-only) — hardened for production.

Single source of truth for every tunable. Values come from environment
variables (prefixed ``APP_AGENT_``) with sane defaults. All values are
validated on startup; misconfiguration fails fast with a clear error.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional


class ConfigError(Exception):
    """Raised when configuration is invalid."""


def _env(name: str, default: str) -> str:
    """Get env var with APP_AGENT_ prefix."""
    return os.environ.get(f"APP_AGENT_{name}", default)


def _env_bool(name: str, default: bool) -> bool:
    val = os.environ.get(f"APP_AGENT_{name}", "").lower()
    if not val:
        return default
    return val in {"1", "true", "yes", "on"}


def _validate_url(url: Optional[str], name: str) -> Optional[str]:
    if url is None:
        return None
    if not re.match(r"^https?://", url):
        raise ConfigError(f"APP_AGENT_{name} must start with http:// or https:// (got: {url})")
    return url


@dataclass
class Settings:
    """All configuration with production validation."""

    # Core mode: demo -> simulated; live -> real browser
    mode: str = field(default_factory=lambda: _env("MODE", "demo"))

    # Background tasks
    task_workers: int = field(default_factory=lambda: int(_env("TASK_WORKERS", "4")))
    task_max_retries: int = field(default_factory=lambda: int(_env("TASK_MAX_RETRIES", "3")))

    # Retry & recovery
    retry_base_delay_seconds: float = 0.5
    retry_max_delay_seconds: float = 5.0
    retry_jitter: float = 0.2

    # Browser automation
    browser_headless: bool = field(default_factory=lambda: _env_bool("BROWSER_HEADLESS", True))
    browser_timeout_ms: int = field(default_factory=lambda: int(_env("BROWSER_TIMEOUT_MS", "15000")))
    demo_step_delay_seconds: float = field(
        default_factory=lambda: float(_env("DEMO_STEP_DELAY", "0.6"))
    )

    # Integrations (Agent 1, 2, 3 service URLs)
    university_service_url: Optional[str] = field(
        default_factory=lambda: _validate_url(os.environ.get("APP_AGENT_UNIVERSITY_SERVICE_URL"), "UNIVERSITY_SERVICE_URL")
    )
    sop_service_url: Optional[str] = field(
        default_factory=lambda: _validate_url(os.environ.get("APP_AGENT_SOP_SERVICE_URL"), "SOP_SERVICE_URL")
    )
    doc_verification_service_url: Optional[str] = field(
        default_factory=lambda: _validate_url(os.environ.get("APP_AGENT_DOC_SERVICE_URL"), "DOC_SERVICE_URL")
    )
    integration_timeout_seconds: float = field(
        default_factory=lambda: float(_env("INTEGRATION_TIMEOUT_SECONDS", "10.0"))
    )

    # Security
    encryption_key: str = field(default_factory=lambda: _env("ENCRYPTION_KEY", ""))
    hash_algorithm: str = "sha256"

    # Validation
    def __post_init__(self) -> None:
        """Validate all settings on initialization."""
        if self.mode not in {"demo", "live"}:
            raise ConfigError(f"APP_AGENT_MODE must be 'demo' or 'live' (got: {self.mode})")

        if self.task_workers < 1 or self.task_workers > 128:
            raise ConfigError(f"APP_AGENT_TASK_WORKERS must be 1-128 (got: {self.task_workers})")

        if self.task_max_retries < 0 or self.task_max_retries > 10:
            raise ConfigError(f"APP_AGENT_TASK_MAX_RETRIES must be 0-10 (got: {self.task_max_retries})")

        if self.retry_base_delay_seconds < 0.1:
            raise ConfigError("retry_base_delay_seconds must be >= 0.1")

        if self.retry_max_delay_seconds < self.retry_base_delay_seconds:
            raise ConfigError("retry_max_delay_seconds must be >= retry_base_delay_seconds")

        if self.browser_timeout_ms < 1000:
            raise ConfigError("browser_timeout_ms must be >= 1000")

        if self.integration_timeout_seconds < 1.0:
            raise ConfigError("integration_timeout_seconds must be >= 1.0")

        # Security: enforce encryption key in live mode
        if not self.is_demo and not self.encryption_key:
            raise ConfigError(
                "APP_AGENT_ENCRYPTION_KEY is required in live mode. "
                "Set it to a long random string (e.g., openssl rand -hex 32)."
            )

        # Use demo key if not provided
        if not self.encryption_key:
            self.encryption_key = "demo-only-not-secret-change-me"

    @property
    def is_demo(self) -> bool:
        return self.mode == "demo"

    @property
    def base_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent

    def storage_path(self) -> Path:
        return self.base_dir / "storage" / "data" / "applications.json"

    def audit_path(self) -> Path:
        return self.base_dir / "storage" / "data" / "audit.log"

    def uploads_path(self) -> Path:
        return self.base_dir / "storage" / "data" / "uploads"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings; instantiates and validates on first call."""
    return Settings()
