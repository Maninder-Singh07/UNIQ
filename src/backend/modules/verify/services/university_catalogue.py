"""University-catalogue resolution shared by the v1 and v2 verify surfaces.

The bundled catalogue (``mock_data/universities.json``) holds the demo
universities. Real users, however, arrive from the University Agent's search
results, and almost every real institution is outside that catalogue. When
no catalogue entry matches, the frontend synthesizes a ``generic-<key>``
university id from the platform's university key (see VerifyFlow.tsx and
lib/apply.ts) and sends it to the verify endpoints.

This module resolves both kinds of id:

* exact catalogue ids return the bundled record unchanged;
* ``generic-<key>`` ids resolve to a synthesized record that keeps the
  pipeline running (verification is document-driven, not
  university-driven) with the generic registry treatment -- a capability
  gap, never a fraud signal;
* any other id resolves to ``None`` so unknown ids keep 404-ing exactly as
  before.

The synthesized record's document checklist mirrors the frontend's generic
entry (VerifyFlow's fallback list) verbatim, so backend "missing documents"
reports always match what the student was actually shown.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

# services/university_catalogue.py -> modules/verify/
_MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CATALOGUE_PATH = os.path.join(_MODULE_DIR, "mock_data", "universities.json")

#: Prefix the frontend uses for universities outside the bundled catalogue.
GENERIC_ID_PREFIX = "generic-"

#: Registry key for universities with no known national-registry backing.
GENERIC_REGISTRY_KEY = "generic"

#: Human-facing name for that registry treatment (matches the frontend label
#: shown in VerifyFlow's generic entry).
GENERIC_REGISTRY_NAME = "Standard Document Verification"

#: Document checklist the frontend shows for generic universities; mirrored
#: here so backend "missing documents" reports match the UI exactly.
GENERIC_REQUIRED_DOCUMENTS = (
    "tenth_marksheet",
    "twelfth_marksheet",
    "bachelor_transcript",
    "passport",
    "english_proficiency",
)

# Short connector words stay lowercase when humanizing a key; other short
# tokens (mit, usa, iit, nyu) are treated as acronyms and uppercased.
_LOWER_WORDS = frozenset({"of", "at", "in", "on", "and", "for", "the"})


def load_universities() -> Dict[str, Any]:
    """Load the bundled demo catalogue (missing/corrupt file -> empty dict)."""
    try:
        with open(_CATALOGUE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _humanize_key(key: str) -> str:
    """Make a platform key presentable: ``mit-usa`` -> ``MIT USA``,
    ``university-of-california-berkeley-usa`` -> ``University of California
    Berkeley USA``. Only a display fallback -- the live applicant record
    still carries the real university name from the University Agent."""
    tokens = [t for t in key.replace("_", "-").split("-") if t]
    if not tokens:
        return key
    return " ".join(
        t if t in _LOWER_WORDS
        else (t.upper() if len(t) <= 3 else t.capitalize())
        for t in tokens
    )


def _synthetic_university(key: str) -> Dict[str, Any]:
    """A catalogue-shaped record for a university known only by its key."""
    return {
        "name": _humanize_key(key),
        "country": "Unknown",
        "location": "Outside the bundled verification catalogue",
        "verification_domain": None,
        "registry": GENERIC_REGISTRY_KEY,
        "required_documents": list(GENERIC_REQUIRED_DOCUMENTS),
        "synthetic": True,
    }


def resolve_university(university_id: str) -> Optional[Dict[str, Any]]:
    """Resolve a university id to a record the pipeline can run against.

    Returns the bundled catalogue record for known ids, a synthesized
    record for ``generic-<key>`` ids, and ``None`` for anything else --
    callers keep raising their own unknown-id errors so the existing 404
    behaviour for genuinely unknown ids is preserved.
    """
    uid = (university_id or "").strip()
    if not uid:
        return None

    universities = load_universities()
    if uid in universities:
        return universities[uid]

    if uid.startswith(GENERIC_ID_PREFIX):
        key = uid[len(GENERIC_ID_PREFIX):].strip()
        if key:
            return _synthetic_university(key)
    return None
