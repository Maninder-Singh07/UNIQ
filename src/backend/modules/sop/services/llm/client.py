"""
Thin wrapper around the OpenAI chat-completions call.

Isolated so that:
  - the OpenAI SDK is imported lazily (this package stays importable without it),
  - every LLM call shares one place for timeout, retry, JSON-mode and parsing,
  - swapping provider later touches exactly one file.

The JSON contract (`{"sop_text": ..., "key_points": [...]}`) is enforced here so
callers never have to defend against a malformed model response.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ...utils.logging import get_logger

logger = get_logger(__name__)


class LLMNotConfigured(Exception):
    """No API key configured -- callers should fall back to template mode."""


class LLMError(Exception):
    """The LLM was called but did not return a usable result."""


class LLMClient:
    """
    Synchronous OpenAI client wrapper.

    Deliberately sync: FastAPI runs sync endpoints in a threadpool, and the SOP
    workload is a handful of long blocking calls rather than thousands of
    concurrent ones. Sync keeps the code simple and avoids accidentally blocking
    the event loop, which an `async def` endpoint doing sync I/O would do.
    """

    def __init__(
        self,
        api_key: Optional[str],
        model: str,
        timeout: float = 90.0,
        max_retries: int = 2,
        base_url: Optional[str] = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._max_retries = max_retries
        self._base_url = base_url
        self._client: Any = None

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    @property
    def model(self) -> str:
        return self._model

    def _ensure_client(self) -> Any:
        if not self._api_key:
            raise LLMNotConfigured("OPENAI_API_KEY is not set")
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:  # pragma: no cover - deployment issue
                raise LLMError(
                    "The 'openai' package is not installed but an API key is configured"
                ) from exc
            self._client = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                max_retries=self._max_retries,
            )
        return self._client

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        required_keys: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Runs one JSON-mode completion and returns the parsed object.

        Raises `LLMNotConfigured` when there's no key, or `LLMError` for a
        transport failure, unparseable body, or missing required keys.
        """
        client = self._ensure_client()

        try:
            response = client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=temperature,
            )
        except Exception as exc:  # noqa: BLE001 - SDK raises many transport types
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc

        choices = getattr(response, "choices", None) or []
        if not choices or getattr(choices[0], "message", None) is None:
            raise LLMError("The AI returned no choices.")
        raw = choices[0].message.content
        if not raw:
            raise LLMError("The AI returned an empty response.")

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LLMError(f"The AI response was not valid JSON: {exc}") from exc

        if not isinstance(data, dict):
            raise LLMError("The AI response was not a JSON object.")

        if required_keys:
            missing = [k for k in required_keys if k not in data]
            if missing:
                raise LLMError(
                    f"The AI response was missing expected fields: {', '.join(missing)}."
                )

        usage = getattr(response, "usage", None)
        logger.info(
            "llm_call_complete",
            extra={
                "model": self._model,
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
            },
        )
        return data


def normalize_key_points(value: Any) -> List[str]:
    """
    Coerces the model's `key_points` into a clean list of strings.

    Models occasionally return a single string or nested values despite JSON
    mode; this keeps a cosmetic deviation from becoming a 500.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        out: List[str] = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, (list, dict)):
                continue
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, str):
                continue  # whitespace-only: skip
            else:
                out.append(str(item))
        return out
    return []
