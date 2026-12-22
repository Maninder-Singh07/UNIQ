"""Background Task Manager.

Runs long application workflows off the request thread so the API stays
responsive. Thread-pool backed with per-task lifecycle tracking and retry
metadata; the orchestrator submits a workflow and the API polls status.

The interface (submit/get) is what a Celery/RQ adapter would implement, so
scaling out later doesn't change call-sites.
"""

from __future__ import annotations

import threading
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from .audit import AuditLogger
from .config import get_settings


class TaskRecord:
    def __init__(self, task_id: str, name: str) -> None:
        self.task_id = task_id
        self.name = name
        self.state = "queued"  # queued|running|done|error
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.finished_at: Optional[str] = None
        self.result: Any = None
        self.error: Optional[str] = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "state": self.state,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
        }


class BackgroundTaskManager:
    def __init__(self, audit: AuditLogger) -> None:
        settings = get_settings()
        self._audit = audit
        self._pool = ThreadPoolExecutor(max_workers=settings.task_workers)
        self._tasks: dict[str, TaskRecord] = {}
        self._lock = threading.RLock()

    def submit(self, name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        record = TaskRecord(task_id, name)
        with self._lock:
            self._tasks[task_id] = record

        def _runner() -> Any:
            record.state = "running"
            try:
                result = fn(*args, **kwargs)
                record.result = result
                record.state = "done"
                return result
            except Exception as exc:  # surfaced via record; never kills the pool
                record.state = "error"
                record.error = f"{exc}\n{traceback.format_exc(limit=5)}"
                self._audit.log("system", "task_error", f"{name}: {exc}", level="error")
                return None
            finally:
                record.finished_at = datetime.now(timezone.utc).isoformat()

        future: Future[Any] = self._pool.submit(_runner)
        record.result_future = future  # type: ignore[attr-defined]
        self._audit.log("system", "task_submitted", f"{name} -> {task_id}")
        return task_id

    def get(self, task_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            record = self._tasks.get(task_id)
        return record.as_dict() if record else None

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
