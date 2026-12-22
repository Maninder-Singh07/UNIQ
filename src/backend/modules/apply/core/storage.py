"""Storage Layer.

A tiny, dependency-free JSON document store. It exists so the demo runs with
zero infrastructure, but the interface (get/put/query/update) mirrors what a
real repository would expose, so swapping in Postgres/Redis later means
changing this one file, not the callers.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from .config import get_settings


class JsonStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        settings = get_settings()
        self._path = path or settings.storage_path()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self._path.exists():
            self._write_raw({})

    # -- internal helpers ---------------------------------------------------
    # Unlocked variants: callers that already hold ``self._lock`` use these so a
    # compound read-modify-write is ATOMIC. The public mutators (put/delete/
    # update) each hold the lock across the whole operation; previously the read
    # and write took separate lock acquisitions, so a concurrent thread's write
    # could be clobbered by a stale snapshot (lost-update race).
    def _read_raw_unlocked(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        try:
            return json.loads(self._path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            return {}

    def _write_raw_unlocked(self, data: dict[str, Any]) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        tmp.replace(self._path)

    def _read_raw(self) -> dict[str, Any]:
        with self._lock:
            return self._read_raw_unlocked()

    def _write_raw(self, data: dict[str, Any]) -> None:
        with self._lock:
            self._write_raw_unlocked(data)

    # -- collection API -------------------------------------------------------
    def _collection(self, name: str) -> dict[str, Any]:
        return self._read_raw().get(name, {})

    def put(self, collection: str, key: str, value: dict[str, Any]) -> None:
        with self._lock:
            data = self._read_raw_unlocked()
            data.setdefault(collection, {})[key] = value
            self._write_raw_unlocked(data)

    def get(self, collection: str, key: str) -> Optional[dict[str, Any]]:
        return self._collection(collection).get(key)

    def delete(self, collection: str, key: str) -> bool:
        with self._lock:
            data = self._read_raw_unlocked()
            coll = data.get(collection, {})
            if key in coll:
                del coll[key]
                self._write_raw_unlocked(data)
                return True
            return False

    def query(
        self, collection: str, predicate: Optional[Callable[[dict[str, Any]], bool]] = None
    ) -> list[dict[str, Any]]:
        items = list(self._collection(collection).values())
        if predicate is None:
            return items
        return [i for i in items if predicate(i)]

    def update(
        self, collection: str, key: str, updates: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            data = self._read_raw_unlocked()
            coll = data.setdefault(collection, {})
            if key not in coll:
                return None
            coll[key].update(updates)
            self._write_raw_unlocked(data)
            return coll[key]
