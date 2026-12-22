"""
``.env`` loading for the embedded Document Verification module.

Ported from the SOP module's loader (``modules/sop/config/env.py``) -- the host
application never called ``load_dotenv()``, so a key placed in the project's
``.env`` file was silently ignored and the LLM path never engaged. That was the
root cause of the SOP module running permanently in template mode; the same bug
would leave this module's cross-check permanently on its fuzzy fallback.

Resolution rules (first value found wins, process environment always beats the
file):

1. An already-exported environment variable (real ``os.environ``).
2. The repo-root ``.env`` file, located relative to this source file -- never
   the current working directory, so it works no matter how uvicorn was
   launched (scripts, an IDE, or a different shell directory).

Values are loaded into ``os.environ`` once (idempotent) so the rest of the app
sees them without further wiring. Existing variables are never overwritten.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# This file:  src/backend/modules/verify/config/env.py
# Repo root:  parents[4] == .../<repo root>/
_REPO_ROOT = Path(__file__).resolve().parents[4]

_loaded = False


def _dotenv_path() -> Path:
    return _REPO_ROOT / ".env"


def load_env() -> None:
    """
    Loads the repo-root ``.env`` into ``os.environ`` (idempotent, non-overwriting).

    Uses ``python-dotenv`` when available. Falls back to a tiny hand parser so a
    missing library can never, by itself, push the cross-check onto its fuzzy
    fallback. Never raises: a malformed ``.env`` must not take down app startup.
    """
    global _loaded
    if _loaded:
        return
    _loaded = True

    path = _dotenv_path()
    if not path.is_file():
        return

    try:
        from dotenv import dotenv_values  # type: ignore

        values = dotenv_values(path)
    except Exception:
        values = _parse_fallback(path)

    for key, value in (values or {}).items():
        if key and value is not None and key not in os.environ:
            os.environ[key] = value


def get_anthropic_key() -> Optional[str]:
    """
    Returns the configured Anthropic API key, or ``None``.

    Ensures the ``.env`` file has been consulted first, then validates the
    value: an empty string, whitespace, or an obvious placeholder counts as
    "not configured", not as a key -- so a stub value can't send the request
    down a doomed LLM path.
    """
    load_env()
    raw = os.environ.get("ANTHROPIC_API_KEY")
    if not raw:
        return None
    key = raw.strip()
    if not key:
        return None
    lowered = key.lower()
    if "your-key" in lowered or "your_key" in lowered or "replace" in lowered:
        return None
    return key


def _parse_fallback(path: Path) -> dict:
    """Minimal ``KEY=VALUE`` parser used only if python-dotenv is unavailable."""
    out: dict = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            if s.startswith("export "):
                s = s[len("export "):].strip()
            key, _, value = s.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                out[key] = value
    except Exception:  # pragma: no cover - defensive; unreadable file
        logger.warning("verify_env_fallback_parse_failed", exc_info=True)
    return out
