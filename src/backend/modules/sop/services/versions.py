"""
SOP Version Control (Phase 13).

Every meaningful generate/revise result can be persisted per
(student, university-target), so no approved draft is ever destroyed by the
next revision. Plain JSON files under one directory -- same storage philosophy
as the apply module (no database in this project).

Layout: <versions_dir>/<student_id>__<target_key>.json
Content: {"versions": [{"version_id", "timestamp", "instruction",
                        "overall_score", "generated_with_ai",
                        "sop_text", "key_points"}]}
Newest last. Restore = read an entry; nothing is deleted automatically.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional


class VersionStoreError(Exception):
    pass


def student_key(name: Optional[str]) -> str:
    """Same identity convention as the rest of UniQ: derived from the name."""
    raw = (name or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    return cleaned[:60] or "anonymous_student"


def target_key(university_name: str, course_name: str) -> str:
    raw = f"{university_name}_{course_name}".strip().lower()
    return re.sub(r"[^a-z0-9]+", "_", raw).strip("_")[:80] or "unknown_target"


@dataclass
class VersionMeta:
    version_id: int
    timestamp: str
    instruction: Optional[str]
    overall_score: Optional[int]
    generated_with_ai: bool
    word_count: int

    def to_dict(self) -> dict:
        return {
            "version_id": self.version_id,
            "timestamp": self.timestamp,
            "instruction": self.instruction,
            "overall_score": self.overall_score,
            "generated_with_ai": self.generated_with_ai,
            "word_count": self.word_count,
        }


class VersionStore:
    def __init__(self, base_dir: str | os.PathLike) -> None:
        self._base = Path(base_dir)

    def _path_for(self, sid: str, tid: str) -> Path:
        return self._base / f"{sid}__{tid}.json"

    def _load(self, path: Path) -> dict:
        if not path.exists():
            return {"versions": []}
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("versions"), list):
                return data
        except (json.JSONDecodeError, OSError):
            # Corrupt file: refuse to overwrite blindly.
            raise VersionStoreError(f"Version file unreadable: {path.name}")
        return {"versions": []}

    def _write(self, path: Path, data: dict) -> None:
        self._base.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def save(
        self,
        student_name: Optional[str],
        university_name: str,
        course_name: str,
        sop_text: str,
        key_points: List[str],
        instruction: Optional[str] = None,
        overall_score: Optional[int] = None,
        generated_with_ai: bool = False,
    ) -> VersionMeta:
        sid = student_key(student_name)
        tid = target_key(university_name, course_name)
        path = self._path_for(sid, tid)
        data = self._load(path)
        versions = data["versions"]
        meta = VersionMeta(
            version_id=(max((v.get("version_id", 0) for v in versions), default=0) + 1),
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            instruction=instruction,
            overall_score=overall_score,
            generated_with_ai=generated_with_ai,
            word_count=len(sop_text.split()),
        )
        versions.append({
            **meta.to_dict(),
            "sop_text": sop_text,
            "key_points": list(key_points),
        })
        self._write(path, data)
        return meta

    def list(self, student_name: Optional[str], university_name: str,
             course_name: str) -> List[dict]:
        path = self._path_for(student_key(student_name),
                              target_key(university_name, course_name))
        data = self._load(path)
        out = []
        for v in data["versions"]:
            out.append({
                k: v[k] for k in
                ("version_id", "timestamp", "instruction",
                 "overall_score", "generated_with_ai", "word_count")
                if k in v
            })
        return out

    def get(self, student_name: Optional[str], university_name: str,
            course_name: str, version_id: int) -> Optional[dict]:
        path = self._path_for(student_key(student_name),
                              target_key(university_name, course_name))
        for v in self._load(path)["versions"]:
            if v.get("version_id") == version_id:
                return {
                    "version_id": v.get("version_id"),
                    "sop_text": v.get("sop_text", ""),
                    "key_points": v.get("key_points", []),
                    "word_count": v.get("word_count"),
                    "timestamp": v.get("timestamp"),
                }
        return None
