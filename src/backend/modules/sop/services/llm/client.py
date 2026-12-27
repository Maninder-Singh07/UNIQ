"""
Thin wrapper around the OpenAI chat-completions call.

Isolated so that:
  - the OpenAI SDK is imported lazily (this package stays importable without it),
  - every LLM call shares one place for timeout, retry, JSON-mode and parsing,
  - swapping provider later touches exactly one file.

The JSON contract (`{"sop_text": ..., "key_points": [...]}`) is enforced here so
callers never have to defend against a malformed model response.

With several provider keys configured, `FailoverLLMClient` wraps one
`LLMClient` per provider and tries them in priority order: any failure
(401/404/429/timeout/5xx, or an unparseable response) moves to the next
provider, and template mode happens only after every provider fails.
Attempts are bounded by a per-attempt timeout cap and a whole-request
deadline (`llm_deadline`) so generation + critic revisions stay inside
the frontend's 120s limit.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from ...utils.logging import get_logger

logger = get_logger(__name__)

# Absolute monotonic deadline for LLM work in the current request, set by
# SOPService.generate/revise via `llm_deadline`. A contextvar (not client
# state) because the service/client may be shared across request threads.
_llm_deadline_var: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar(
    "sop_llm_deadline", default=None
)


@contextlib.contextmanager
def llm_deadline(seconds: float) -> Iterator[None]:
    """Bounds all failover LLM attempts inside the block to `seconds` total."""
    token = _llm_deadline_var.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _llm_deadline_var.reset(token)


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
        timeout: Optional[float] = None,
        validate: Optional[Callable[[Dict[str, Any]], Optional[str]]] = None,
    ) -> Dict[str, Any]:
        """
        Runs one JSON-mode completion and returns the parsed object.

        Raises `LLMNotConfigured` when there's no key, or `LLMError` for a
        transport failure, unparseable body, or missing required keys.
        `timeout` overrides the client's timeout for this call only (used
        by failover to enforce its budget); SDK retries are disabled for
        such a call because the next provider is the retry.
        `validate` returns an error string for a parseable but unusable
        payload (e.g. a 58-word stub SOP): that is a provider failure, so
        failover moves to the next provider instead of shipping the stub.
        """
        client = self._ensure_client()
        if timeout is not None:
            client = client.with_options(timeout=timeout, max_retries=0)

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

        if validate is not None:
            problem = validate(data)
            if problem:
                raise LLMError(problem)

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


# Don't start another provider attempt with less than this much budget
# left: a sub-8s window cannot produce a full SOP, it only delays the
# template fallback the student is waiting on.
_MIN_ATTEMPT_SECONDS = 8.0


class FailoverLLMClient(LLMClient):
    """
    Tries each configured provider in priority order until one answers.

    Same interface as `LLMClient`, so the engine and service are
    unchanged: success returns the parsed dict (`generated_with_ai`
    stays True), and `LLMError` is raised only after every attempted
    provider failed -- which is what sends the caller to template mode.

    Bounds (all constructor-injected from Settings):
      - per-attempt timeout cap, further limited by remaining budget;
      - total budget: the `llm_deadline` context when set (one deadline
        spans generation + critic revisions + fact-fix), otherwise
        `total_budget_seconds` per call;
      - at most `max_attempts` providers per call;
      - a provider that just failed is tried last for
        `cooldown_seconds`, so follow-up passes in the same request go
        straight to a working provider instead of re-hitting a dead one.
        Cooled-down providers are still tried if nothing else answers.
    """

    def __init__(
        self,
        providers: List[Tuple[str, LLMClient]],
        attempt_timeout_seconds: float = 35.0,
        total_budget_seconds: float = 105.0,
        max_attempts: int = 4,
        cooldown_seconds: float = 90.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not providers:
            raise ValueError("FailoverLLMClient needs at least one provider")
        primary = providers[0][1]
        super().__init__(
            api_key=primary._api_key,
            model=primary.model,
            timeout=attempt_timeout_seconds,
            max_retries=0,
            base_url=primary._base_url,
        )
        self._providers = list(providers)
        self._attempt_timeout = attempt_timeout_seconds
        self._total_budget = total_budget_seconds
        self._max_attempts = max(1, max_attempts)
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._cooldown_until: Dict[str, float] = {}
        self._lock = threading.Lock()
        # Diagnostics only (provider name, never a key): who served the
        # most recent successful call.
        self.last_provider: Optional[str] = None
        self.last_model: Optional[str] = None

    @property
    def is_configured(self) -> bool:
        return any(client.is_configured for _, client in self._providers)

    @property
    def provider_names(self) -> List[str]:
        return [name for name, _ in self._providers]

    def _ordered_providers(self) -> List[Tuple[str, LLMClient]]:
        now = self._clock()
        with self._lock:
            cooled = {n for n, until in self._cooldown_until.items() if until > now}
        ready = [p for p in self._providers if p[0] not in cooled]
        waiting = [p for p in self._providers if p[0] in cooled]
        return ready + waiting

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        required_keys: Optional[List[str]] = None,
        timeout: Optional[float] = None,
        validate: Optional[Callable[[Dict[str, Any]], Optional[str]]] = None,
    ) -> Dict[str, Any]:
        deadline = _llm_deadline_var.get()
        if deadline is None:
            deadline = self._clock() + self._total_budget
        if timeout is not None:
            deadline = min(deadline, self._clock() + timeout)

        failures: List[str] = []
        attempts = 0
        for name, client in self._ordered_providers():
            if attempts >= self._max_attempts:
                break
            remaining = deadline - self._clock()
            if remaining <= 0 or (attempts and remaining < _MIN_ATTEMPT_SECONDS):
                failures.append(
                    f"budget exhausted ({remaining:.0f}s left, "
                    f"{len(self._providers) - attempts} provider(s) untried)"
                )
                break
            attempts += 1
            attempt_timeout = max(1.0, min(self._attempt_timeout, remaining))
            try:
                data = client.complete_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    required_keys=required_keys,
                    timeout=attempt_timeout,
                    validate=validate,
                )
            except Exception as exc:  # noqa: BLE001 - any provider failure
                # (incl. unexpected SDK/type errors) fails over; template
                # only after every provider. Never a 500 for the student.
                with self._lock:
                    self._cooldown_until[name] = self._clock() + self._cooldown
                failures.append(f"{name}: {str(exc)[:200]}")
                logger.warning(
                    "llm_provider_failed",
                    extra={
                        "provider": name,
                        "model": client.model,
                        "error": str(exc)[:200],
                        "attempt": attempts,
                    },
                )
                continue
            self.last_provider = name
            self.last_model = client.model
            if attempts > 1:
                logger.info(
                    "llm_failover_succeeded",
                    extra={"provider": name, "model": client.model,
                           "attempt": attempts},
                )
            return data

        raise LLMError(
            f"All {attempts} attempted AI provider(s) failed "
            f"({'; '.join(failures)})"
        )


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
