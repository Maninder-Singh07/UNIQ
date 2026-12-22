"""State Manager + Application Tracker.

Single authority for ApplicationRecord persistence and status transitions.
Every status change goes through `transition()` so that:
  * the record's history is appended,
  * storage is updated,
  * a notification is emitted, and
  * an audit line is written — always, in one place.

The Application Tracker's read methods are what the dashboard consumes.
"""

from __future__ import annotations

from typing import Optional

from .audit import AuditLogger
from .notifications import NotificationManager
from .schemas import ApplicationRecord
from .statuses import ApplicationStatus
from .storage import JsonStore

COLLECTION = "applications"


class StateManager:
    def __init__(
        self,
        store: JsonStore,
        notifications: NotificationManager,
        audit: AuditLogger,
    ) -> None:
        self._store = store
        self._notifications = notifications
        self._audit = audit

    # -- write ---------------------------------------------------------------
    def create(self, record: ApplicationRecord) -> ApplicationRecord:
        self._store.put(COLLECTION, record.application_id, record.model_dump(mode="json"))
        self._audit.log(record.application_id, "application_created", record.university_name)
        return record

    def save(self, record: ApplicationRecord) -> ApplicationRecord:
        self._store.put(COLLECTION, record.application_id, record.model_dump(mode="json"))
        return record

    def transition(
        self,
        record: ApplicationRecord,
        status: ApplicationStatus,
        detail: Optional[str] = None,
        notify: bool = True,
    ) -> ApplicationRecord:
        record.set_status(status, detail)
        self.save(record)
        self._audit.log(record.application_id, "status_change", f"{status.value} | {detail or ''}")
        if notify:
            self._notifications.notify(
                record.application_id,
                status,
                detail or status.value,
                university=record.university_name,
                simulated=record.simulated,
            )
        return record

    # -- read (tracker) ---------------------------------------------------------
    # Nested structures (readiness, automation, history) arrive from storage as
    # raw dicts, so always go through parse() to coerce them back into models.
    def get(self, application_id: str) -> Optional[ApplicationRecord]:
        raw = self._store.get(COLLECTION, application_id)
        return ApplicationRecord.parse(raw) if raw else None

    def list_all(self) -> list[ApplicationRecord]:
        return [ApplicationRecord.parse(r) for r in self._store.query(COLLECTION)]

    def list_for_student(self, student_id: str) -> list[ApplicationRecord]:
        return [
            ApplicationRecord.parse(r)
            for r in self._store.query(COLLECTION, lambda d: d.get("student_id") == student_id)
        ]


# Alias so the module list reads naturally: the Tracker is the StateManager's
# read-side, exposed under the requested name.
ApplicationTracker = StateManager
