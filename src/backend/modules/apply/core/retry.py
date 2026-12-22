"""Retry & Recovery Manager.

Implements the 'Recover if needed' step of the AI thinking loop. Wraps any
recoverable operation with exponential backoff + jitter, and routes terminal
vs recoverable vs student-action failures differently so the orchestrator can
keep moving whenever possible.
"""

from __future__ import annotations

import random
import time
from typing import Any, Callable, TypeVar

from .audit import AuditLogger
from .config import get_settings
from .exceptions import RecoverableAutomationError, StudentActionRequired

T = TypeVar("T")


class RetryManager:
    def __init__(self, audit: AuditLogger) -> None:
        self._settings = get_settings()
        self._audit = audit

    def run(
        self,
        application_id: str,
        step: str,
        fn: Callable[[], T],
        *,
        max_attempts: int | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> T:
        """Execute `fn`, retrying recoverable failures with backoff.

        `StudentActionRequired` and non-recoverable exceptions propagate
        immediately — retrying those wastes time and hides real problems.
        """
        attempts = max_attempts or self._settings.task_max_retries
        base = self._settings.retry_base_delay_seconds
        cap = self._settings.retry_max_delay_seconds
        jitter = self._settings.retry_jitter

        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                if attempt > 1:
                    self._audit.log(
                        application_id, "retry", f"{step} attempt {attempt}/{attempts}"
                    )
                return fn()
            except StudentActionRequired:
                raise
            except RecoverableAutomationError as exc:
                last_exc = exc
                self._audit.log(
                    application_id,
                    "recoverable_failure",
                    f"{step}: {exc} (attempt {attempt})",
                    level="warning",
                )
                if attempt < attempts:
                    delay = min(cap, base * (2 ** (attempt - 1)))
                    delay += random.uniform(0, jitter)
                    sleep(delay)
        # exhausted
        self._audit.log(
            application_id, "retry_exhausted", f"{step}: {last_exc}", level="error"
        )
        assert last_exc is not None
        raise last_exc
