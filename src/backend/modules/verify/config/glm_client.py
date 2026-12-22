"""GLM 5.3 client for semantic reasoning -- strictly validated structured output.

Deterministic-first policy enforced here:
* The client is ONLY reachable through explicit stage/adapter code paths that
  need semantic judgement; nothing else in the pipeline calls it.
* Every call declares a JSON schema (the keys + types it expects). Responses
  are parsed strictly: markdown fences stripped, JSON parsed, keys validated.
* On malformed output the call is retried (up to settings.max_retries), then
  the client returns None and the caller MUST fall back to its deterministic
  path -- a safe-fail, never a crash and never a guessed verdict.
* No prompt ever includes secrets; payloads are redacted before sending
  (names/IDs masked) because the LLM needs structure, not identity.

The SDK is the project's existing ``openai`` package pointed at BigModel's
OpenAI-compatible endpoint (config/glm.py carries base_url/model/key rules).
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

from ..core.trace import get_logger, redact_payload
from .glm import GLMSettings, get_glm_settings

logger = get_logger("glm")

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class GLMClientError(Exception):
    """Raised only for programming errors (bad schema), never for API issues."""


class GLMClient:
    """Thin, strict wrapper over the GLM chat-completions endpoint."""

    def __init__(self, settings: Optional[GLMSettings] = None):
        self._settings = settings or get_glm_settings()
        self._client = None

    @property
    def enabled(self) -> bool:
        return bool(self._settings.api_key)

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        if not self._settings.api_key:
            raise GLMClientError("GLM key not configured")
        try:
            from openai import OpenAI  # lazy, project dependency
        except ImportError as exc:
            raise GLMClientError(
                "The 'openai' package is not installed but a GLM key is set"
            ) from exc
        self._client = OpenAI(
            api_key=self._settings.api_key,
            base_url=self._settings.base_url,
            timeout=self._settings.timeout_seconds,
            max_retries=0,  # retries handled here, with validation
        )
        return self._client

    def ask_json(
        self,
        prompt: str,
        schema: Dict[str, Any],
        system: str = "You are a careful document-verification assistant.",
    ) -> Optional[Dict[str, Any]]:
        """Ask GLM a question requiring a JSON answer matching ``schema``.

        ``schema`` is a flat description: {key: type} (int/float/str/bool/
        list). Returns None when the model is unavailable, the output is
        malformed after retries, or any key is missing/wrong-typed. Callers
        treat None as "fall back deterministically".
        """
        if not self.enabled:
            return None

        client = self._ensure_client()
        spec = "\n".join(
            f'  "{key}": <{self._render_type(t)}>' for key, t in schema.items()
        )
        instruction = (
            "Respond ONLY with a JSON object (no markdown, no prose) with "
            f"exactly these keys and types:\n{spec}"
        )

        last_error: Optional[str] = None
        for attempt in range(self._settings.max_retries + 1):
            try:
                response = client.chat.completions.create(
                    model=self._settings.model,
                    messages=[
                        {"role": "system", "content": f"{system} {instruction}"},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.0,
                )
                text = response.choices[0].message.content or ""
                parsed = self._parse(text)
                if parsed is None:
                    last_error = "unparseable output"
                    continue
                valid, reason = self._validate(parsed, schema)
                if valid:
                    return parsed
                last_error = reason
            except Exception as exc:  # API/network errors -> retry then None
                last_error = f"{type(exc).__name__}: {exc}"
                logger.debug(
                    "glm call failed attempt=%s err=%s", attempt, last_error
                )

        logger.warning(
            "glm structured output failed after retries; falling back "
            "deterministically (last_error=%s)",
            last_error,
        )
        return None

    # ── internals ───────────────────────────────────────────────────────
    @staticmethod
    def _render_type(t: Any) -> str:
        return {
            int: "integer", float: "number", str: "string", bool: "boolean",
            list: "list of strings",
        }.get(t, str(t))

    @staticmethod
    def _parse(text: str) -> Optional[Dict[str, Any]]:
        cleaned = _FENCE_RE.sub("", text.strip()).strip()
        try:
            parsed = json.loads(cleaned)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _validate(parsed: Dict[str, Any], schema: Dict[str, Any]) -> tuple:
        for key, expected in schema.items():
            if key not in parsed:
                return False, f"missing key '{key}'"
            value = parsed[key]
            if expected is int and not isinstance(value, int):
                return False, f"key '{key}' not integer"
            if expected is float and not isinstance(value, (int, float)):
                return False, f"key '{key}' not number"
            if expected is str and not isinstance(value, str):
                return False, f"key '{key}' not string"
            if expected is bool and not isinstance(value, bool):
                return False, f"key '{key}' not boolean"
            if expected is list and not isinstance(value, list):
                return False, f"key '{key}' not list"
        return True, ""

    @staticmethod
    def redact_for_prompt(payload: Any) -> Any:
        """Redact PII before anything enters a prompt."""
        return redact_payload(payload)