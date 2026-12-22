"""Audit Logger.

Structured, append-only record of every meaningful action the agent takes.
Each entry is one JSON line; the log is both human-inspectable and machine
queryable. Every module receives the same logger instance and records against
an application_id so the full trail for one application is reconstructable.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .config import get_settings

logger = logging.getLogger("application_agent.audit")


class AuditLogger:
    def __init__(self, path: Optional[Path] = None) -> None:
        settings = get_settings()
        self._path = path or settings.audit_path()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        application_id: str,
        action: str,
        detail: Optional[str] = None,
        level: str = "info",
        **extra: Any,
    ) -> None:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "application_id": application_id,
            "action": action,
            "level": level,
            "detail": detail,
            **extra,
        }
        line = json.dumps(entry, default=str)
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        getattr(logger, level if level in {"debug", "info", "warning", "error"} else "info")(
            "%s | %s | %s", application_id, action, detail or ""
        )

    def trail(self, application_id: str) -> list[dict[str, Any]]:
        """Return the ordered audit trail for one application."""
        if not self._path.exists():
            return []
        out: list[dict[str, Any]] = []
        with self._path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("application_id") == application_id:
                    out.append(entry)
        return out
