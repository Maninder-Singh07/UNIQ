"""GLM 5.3 configuration (Zhipu BigModel, OpenAI-compatible endpoint).

Deterministic-first policy: the LLM is used ONLY for semantic reasoning
(cross-field comparison on messy OCR text, content-vs-type judgement) --
never for arithmetic, parsing or decoding. Every call must return validated
structured JSON; on malformed output the client retries, then fails safe to
a deterministic fallback. The pipeline never depends on the LLM being up.

The key resolves through the same rules as the rest of the module (process
environment first, then the repo-root ``.env`` loaded by ``config/env.py``):
``GLM_API_KEY`` or ``ZHIPUAI_API_KEY``, whichever is set. Placeholder values
never engage the LLM path. The ``openai`` SDK (already a project dependency)
points at BigModel's OpenAI-compatible endpoint via ``base_url``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from .env import load_env

_PLACEHOLDER_MARKERS = ("your-key", "your_key", "replace", "sk-...", "xxxx")

DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_MODEL = "glm-5.3"
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 2


@dataclass(frozen=True)
class GLMSettings:
    api_key: Optional[str]
    base_url: str
    model: str
    timeout_seconds: float
    max_retries: int

    @property
    def enabled(self) -> bool:
        """True only when a usable (non-placeholder) key is configured."""
        return bool(self.api_key)


def _clean(raw: Optional[str]) -> Optional[str]:
    """Treat empty/whitespace/obvious-placeholder values as 'not configured'."""
    if not raw:
        return None
    key = raw.strip()
    if not key:
        return None
    lowered = key.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        return None
    return key


def get_glm_settings() -> GLMSettings:
    """Resolve GLM settings from the environment (never raises)."""
    load_env()
    api_key = _clean(os.environ.get("GLM_API_KEY")) or _clean(
        os.environ.get("ZHIPUAI_API_KEY")
    )
    try:
        timeout = float(os.environ.get("GLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    except ValueError:
        timeout = DEFAULT_TIMEOUT_SECONDS
    try:
        retries = int(os.environ.get("GLM_MAX_RETRIES", DEFAULT_MAX_RETRIES))
    except ValueError:
        retries = DEFAULT_MAX_RETRIES

    base_url = (os.environ.get("GLM_BASE_URL") or "").strip() or DEFAULT_BASE_URL
    model = (os.environ.get("GLM_MODEL") or "").strip() or DEFAULT_MODEL
    return GLMSettings(
        api_key=api_key,
        base_url=base_url,
        model=model,
        timeout_seconds=timeout,
        max_retries=max(0, retries),
    )
