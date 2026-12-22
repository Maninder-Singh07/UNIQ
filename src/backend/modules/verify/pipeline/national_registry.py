"""
Step 5: National / institutional document registry check.

India uses DigiLocker as the backbone for verifying government-issued
educational and identity documents. Other countries have their own
equivalents (the US National Student Clearinghouse, the UK's HESA, etc).

Since we don't have access to any of these real APIs, this module mocks
ALL of them behind one interface, keyed by a `registry` field on each
university record (see mock_data/universities.json). Swapping in a real
integration later means only touching this file — the pipeline and
frontend don't need to know which registry backs a given university.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict

from ..services.university_catalogue import (
    GENERIC_REGISTRY_KEY,
    GENERIC_REGISTRY_NAME,
)

BASE_DIR = os.path.dirname(os.path.dirname(__file__))
REGISTRIES_PATH = os.path.join(BASE_DIR, "mock_data", "national_registries.json")


def _load_registries() -> Dict[str, Any]:
    with open(REGISTRIES_PATH, "r") as f:
        return json.load(f)


def _sha256_of_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_with_registry(registry_key: str, student_id: str, doc_type: str, file_path: str) -> Dict[str, Any]:
    registries = _load_registries()
    registry = registries.get(registry_key)

    result: Dict[str, Any] = {
        "step": "national_registry_check",
        "registry_key": registry_key,
        "registry_name": registry.get("display_name") if registry else registry_key,
        "country": registry.get("country") if registry else None,
        "uploaded_file_sha256": _sha256_of_file(file_path),
        "flags": [],
        "suspicious": False,
    }

    if not registry:
        if registry_key == GENERIC_REGISTRY_KEY:
            # Frontend-synthesized "generic-<key>" universities sit outside
            # every bundled national registry. That is a capability gap,
            # never a fraud signal: report it neutrally with no penalty.
            result["registry_name"] = GENERIC_REGISTRY_NAME
            result["flags"].append(
                "This university is not covered by any bundled national "
                "registry; no registry-level check was possible."
            )
            return result
        result["flags"].append(f"Unknown registry '{registry_key}' - cannot verify.")
        result["suspicious"] = True
        return result

    student_record = registry.get("records", {}).get(student_id)
    if not student_record:
        # No live DigiLocker/registry API is connected, so a real student is
        # never in the bundled mock records. Absence here is a capability
        # gap, NOT a fraud signal - penalising it rejected every real user.
        result["flags"].append(
            f"No live {registry['display_name']} lookup is connected yet, so this "
            "document could not be confirmed at source. For Indian board "
            "documents, a DigiLocker-issued copy (with QR / Document ID) is "
            "the strongest proof; upload that where possible.")
        result["registry_status"] = "not_connected"
        return result

    doc_record = student_record.get("documents", {}).get(doc_type)
    if not doc_record:
        result["flags"].append(f"{registry['display_name']} has no on-file record for this specific document type; inconclusive, not penalised.")
        result["registry_status"] = "no_record"
        return result

    result["issuer"] = student_record.get("issuer")
    result["issued_date"] = doc_record.get("issued_date")
    result["govt_marked_verified"] = doc_record.get("verified", False)
    result["hash_on_registry_record"] = doc_record.get("doc_sha256")

    hash_match = result["uploaded_file_sha256"] == doc_record.get("doc_sha256")
    result["hash_matches_uploaded_file"] = hash_match

    if not doc_record.get("verified", False):
        result["flags"].append(f"{registry['display_name']} has NOT marked this document as verified.")
        result["suspicious"] = True

    if not hash_match:
        result["flags"].append(
            f"Uploaded file hash does not byte-match the pristine document on file with {registry['display_name']} "
            "(expected for a photographed/re-scanned copy - real deployments compare embedded document IDs/tokens instead)."
        )
        # Not auto-flagged suspicious on hash mismatch alone - see docstring above.

    return result
