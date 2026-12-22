"""Storage + lookup for reference-document profiles (Phase 2).

The :class:`ReferenceLibrary` is a versioned, in-process store of
:class:`PageProfile` records, seeded from the mock JSON file and extendable
at runtime (admin ingestion). It is deliberately a dumb, deterministic store:
matching/scoring logic lives in the comparison stage, not here.

Failure policy mirrors the rest of the verify module: a missing or corrupt
library file is a capability gap (empty library, logged), never a crash and
never a fraud signal downstream.
"""

from __future__ import annotations

import copy
import json
import os
import re
from typing import Any, Dict, List, Optional

from ..core.trace import get_logger
from .profiles import PageProfile

logger = get_logger("references")

# references/ -> pipeline/ -> modules/verify
_MODULE_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
DEFAULT_LIBRARY_PATH = os.path.join(
    _MODULE_DIR, "mock_data", "reference_library.json"
)

SCHEMA_VERSION = 1

_VERSION_RE = re.compile(r"^v(\d+)$")


class ReferenceLibrary:
    """Versioned store of anonymized issuer document profiles."""

    def __init__(
        self,
        profiles: Optional[List[PageProfile]] = None,
        path: Optional[str] = None,
    ) -> None:
        self._profiles: List[PageProfile] = list(profiles or [])
        self._path = path

    # ------------------------------------------------------------------
    # Loading / persistence
    # ------------------------------------------------------------------
    @classmethod
    def load(cls, path: str) -> "ReferenceLibrary":
        """Load a library file; missing/corrupt file -> empty library."""
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            logger.warning("Reference library load failed (%s): %s", path, exc)
            return cls(profiles=[], path=path)

        raw = data.get("profiles", []) if isinstance(data, dict) else data
        profiles = [
            PageProfile.from_dict(p) for p in raw if isinstance(p, dict)
        ]
        return cls(profiles=profiles, path=path)

    def save(self, path: Optional[str] = None) -> bool:
        """Persist the library as JSON. Returns False on I/O failure."""
        target = path or self._path
        if not target:
            return False
        try:
            parent = os.path.dirname(target)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                json.dump(self.to_dict(), fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            self._path = target
            return True
        except OSError as exc:
            logger.warning("Reference library save failed (%s): %s", target, exc)
            return False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "profiles": [p.to_dict() for p in self._profiles],
        }

    def __len__(self) -> int:
        return len(self._profiles)

    # ------------------------------------------------------------------
    # Queries (pure, deterministic)
    # ------------------------------------------------------------------
    def all_profiles(self) -> List[PageProfile]:
        return list(self._profiles)

    def lookup(
        self,
        institution: Optional[str] = None,
        doc_type: Optional[str] = None,
        year: Optional[int] = None,
    ) -> List[PageProfile]:
        """Filter by institution (case-insensitive) / doc_type / year.

        Any criterion left as None matches everything, so ``lookup()``
        with no arguments returns the full library -- the comparison stage
        then scores candidates by content, not by declared labels.
        """
        out: List[PageProfile] = []
        for profile in self._profiles:
            if institution is not None and profile.institution.lower() != str(
                institution
            ).lower():
                continue
            if doc_type is not None and profile.doc_type != doc_type:
                continue
            if not profile.covers_year(year):
                continue
            out.append(profile)
        return out

    def institutions(self) -> List[str]:
        return sorted({p.institution for p in self._profiles})

    def inventory(self) -> List[Dict[str, Any]]:
        """Transparent summary (mock-labelling visible, mirroring the
        adapter-inventory house style)."""
        return [
            {
                "institution": p.institution,
                "doc_type": p.doc_type,
                "version_id": p.version_id,
                "years": list(p.years),
                "regions": len(p.regions),
                "is_mock": p.is_mock,
            }
            for p in self._profiles
        ]

    # ------------------------------------------------------------------
    # Ingestion (admin router / tests)
    # ------------------------------------------------------------------
    def add_reference(
        self, profile: PageProfile, persist: bool = False
    ) -> PageProfile:
        """Store a new profile, versioning it against existing records.

        Version policy: a (institution, doc_type) pair may carry multiple
        versions. If the incoming version_id collides with an existing one,
        the next free ``vN`` is assigned (history is kept -- old versions
        stay valid for their year ranges). ``persist=True`` writes the file.
        """
        if not profile.institution.strip() or not profile.doc_type.strip():
            raise ValueError(
                "Reference profile needs a non-empty institution and doc_type."
            )
        stored = copy.deepcopy(profile)
        self._assign_version(stored)
        self._profiles.append(stored)
        if persist:
            self.save()
        return stored

    def _assign_version(self, profile: PageProfile) -> None:
        existing = [
            p
            for p in self._profiles
            if p.institution.lower() == profile.institution.lower()
            and p.doc_type == profile.doc_type
        ]
        if not existing:
            if not profile.version_id:
                profile.version_id = "v1"
            return
        taken = {p.version_id for p in existing}
        if profile.version_id not in taken:
            return  # explicit fresh slot (e.g. v2 for a redesign)
        numbers = [
            int(m.group(1))
            for v in taken
            if (m := _VERSION_RE.match(v or ""))
        ]
        profile.version_id = f"v{(max(numbers) if numbers else 0) + 1}"


def load_default_library() -> ReferenceLibrary:
    """The seeded mock library (empty-safe if the file is absent)."""
    return ReferenceLibrary.load(DEFAULT_LIBRARY_PATH)


def library_inventory() -> List[Dict[str, Any]]:
    """Convenience for the admin router's GET endpoint."""
    return load_default_library().inventory()

