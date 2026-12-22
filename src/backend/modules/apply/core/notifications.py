"""Notification Manager.

Broadcasts status changes to interested parties. Version 1 fans out to:
  * an in-memory subscriber list (the dashboard polls/subscribes via API), and
  * the audit log.

Email/SMS/push are intentionally behind the same `notify()` interface so they
slot in later without touching the orchestrator.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from .audit import AuditLogger
from .statuses import ApplicationStatus

Subscriber = Callable[[dict[str, Any]], None]


class NotificationManager:
    def __init__(self, audit: AuditLogger) -> None:
        self._audit = audit
        self._subscribers: list[Subscriber] = []
        self._events: list[dict[str, Any]] = []  # ring buffer for the dashboard
        self._lock = threading.RLock()
        self._max_events = 500

    # -- pub/sub -------------------------------------------------------------
    def subscribe(self, callback: Subscriber) -> None:
        with self._lock:
            self._subscribers.append(callback)

    def notify(
        self,
        application_id: str,
        status: ApplicationStatus,
        message: str,
        **extra: Any,
    ) -> None:
        event: dict[str, Any] = {
            "application_id": application_id,
            "status": status.value,
            "message": message,
            **extra,
        }
        with self._lock:
            self._events.append(event)
            if len(self._events) > self._max_events:
                self._events = self._events[-self._max_events :]
            subscribers = list(self._subscribers)
        self._audit.log(application_id, "notify", message, status=status.value)
        for cb in subscribers:
            try:
                cb(event)
            except Exception:  # a broken subscriber must never break the agent
                self._audit.log(
                    application_id, "notify_subscriber_error", repr(cb), level="warning"
                )

    def recent_events(self, application_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            events = list(self._events)
        if application_id is None:
            return events
        return [e for e in events if e.get("application_id") == application_id]
