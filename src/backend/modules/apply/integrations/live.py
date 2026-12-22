"""Live in-process adapters for the Application Automation module.

These replace the standalone Agent 4 seed adapters. They read the host
platform's REAL data — the same sources the existing UI uses — so the student
is never re-asked for information the platform already holds:

  * LiveUniversityService      -> verify module's university catalogue
                                   (``modules/verify/mock_data/universities.json``)
  * LiveDocVerificationService -> verify pipeline + uploaded-document store
  * LiveSopService             -> SOP module output (per-student saved SOP)
  * LiveProfileService         -> host student-profile store

Each adapter implements the protocol in ``integrations.base``. Everything is
defensive: a missing source degrades to ``None`` / empty rather than raising,
so the readiness report degrades gracefully instead of erroring the request.

Profile storage: the platform persists each authenticated student's profile
(and saved SOP text + uploaded document records) as JSON under the module's
``storage/data`` tree. These adapters read that tree; the profile uploader /
onboarding endpoints write it. This keeps the Apply module self-contained and
free of any hard dependency on an external DB that doesn't exist yet.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from ....core.security import id_file_path, valid_id
from ..core.schemas import (
    DocumentRecord,
    DocumentStatus,
    RequiredDocument,
    StudentProfile,
    UniversityRequirements,
)
# Canonical personal-info fields a generic university portal asks for. Mirrors
# the seed module's COMMON_FIELDS so the field matcher resolves them. Defined
# here (not imported) because the domain package exposes no such constant.
COMMON_APPLICATION_FIELDS = [
    "full_name",
    "email",
    "phone",
    "date_of_birth",
    "nationality",
    "address",
    "highest_qualification",
    "gpa",
]

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
_MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # apply/
_VERIFY_MOCK_DIR = os.path.normpath(
    os.path.join(_MODULE_DIR, "..", "verify", "mock_data")
)
_DATA_ROOT = os.path.join(_MODULE_DIR, "storage", "data")
_PROFILES_DIR = os.path.join(_DATA_ROOT, "profiles")
_SOP_DIR = os.path.join(_DATA_ROOT, "sops")
_DOCS_DIR = os.path.join(_DATA_ROOT, "documents")

# Map the verify catalogue's doc_type vocabulary onto the canonical one the
# apply module's readiness checker + field matcher understand. Anything not in
# the map passes through unchanged so new doc types don't silently vanish.
_DOC_TYPE_ALIASES: Dict[str, str] = {
    "high_school_transcript": "transcript",
    "tenth_marksheet": "tenth_marksheet",
    "twelfth_marksheet": "twelfth_marksheet",
    "english_proficiency": "test_ielts",
    "recommendation_letter": "lor",
    "sop": "sop",
    "passport": "passport",
    "id_proof": "id_proof",
    "transfer_certificate": "transfer_certificate",
}

# Trust verdicts from the verify pipeline that count as "verified" for the
# apply gate. FLAGGED (manual review) and REJECTED do not unblock applying.
_VERIFIED_VERDICTS = {"VERIFIED"}


def _read_json(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _normalize_doc_type(doc_type: str) -> str:
    return _DOC_TYPE_ALIASES.get(doc_type, doc_type)


class LiveUniversityService:
    """Build ``UniversityRequirements`` from the verify module's catalogue."""

    def get_requirements(self, university_id: str) -> Optional[UniversityRequirements]:
        universities = _read_json(os.path.join(_VERIFY_MOCK_DIR, "universities.json")) or {}
        uni = universities.get(university_id)
        if not uni:
            if university_id.startswith("generic-"):
                return self._generic_requirements(university_id)
            return None
        required_docs = [
            RequiredDocument(doc_type=_normalize_doc_type(dt), mandatory=True)
            for dt in uni.get("required_documents", [])
        ]
        return UniversityRequirements(
            university_id=university_id,
            university_name=uni.get("name", university_id),
            program=None,
            application_url=uni.get("verification_domain"),
            required_documents=required_docs,
            # Portal fields only: document types are NOT text fields.
            # (Appending them made readiness ask students to type
            # "transcript"/"passport" as fields; never ready.)
            application_fields=list(COMMON_APPLICATION_FIELDS),
            extras={
                "country": uni.get("country"),
                "location": uni.get("location"),
                "registry": uni.get("registry"),
            },
        )


    @staticmethod
    def _generic_requirements(university_id):
        """Resolve generic-<discovery key> for the 233 non-catalogue
        universities, with official URL + deadline from Discovery."""
        key = university_id[len("generic-"):]
        try:
            from src.backend.core.models import get_universities_by_keys
        except Exception:
            return None
        matches = get_universities_by_keys([key])
        if not matches:
            return None
        u = matches[0]
        return UniversityRequirements(
            university_id=university_id,
            university_name=u.name,
            program=u.course_name,
            application_url=u.official_url,
            deadline=u.deadlines or None,
            required_documents=[
                RequiredDocument(doc_type=dt, mandatory=True)
                for dt in ("transcript", "passport", "sop", "lor", "test_ielts")
            ],
            application_fields=list(COMMON_APPLICATION_FIELDS),
            extras={"country": u.country, "location": u.city,
                    "intakes": list(u.intakes or []), "source": "discovery"},
        )


class LiveProfileService:
    """Read the student's stored profile from the module's profile store."""

    def get_profile(self, student_id: str) -> Optional[StudentProfile]:
        _p = id_file_path(_PROFILES_DIR, student_id)
        data = _read_json(str(_p)) if _p else None
        if not isinstance(data, dict):
            return None
        test_scores = {
            k: v for k, v in (data.get("test_scores") or {}).items() if v is not None
        }
        return StudentProfile(
            student_id=student_id,
            full_name=data.get("full_name") or data.get("name") or "",
            email=data.get("email") or "",
            phone=data.get("phone"),
            date_of_birth=data.get("date_of_birth"),
            nationality=data.get("nationality"),
            address=data.get("address"),
            highest_qualification=data.get("highest_qualification"),
            gpa=data.get("gpa"),
            test_scores=test_scores,
            extras=data.get("extras") or {},
        )


class LiveSopService:
    """Read the student's saved SOP text produced by the SOP module."""

    def get_sop(self, student_id: str, university_id: str) -> Optional[str]:
        # A student may keep a per-university SOP; fall back to their latest
        # generic one. Both are written by the SOP save flow.
        if not valid_id(student_id):
            return None
        names = [f"{student_id}.json"]
        if valid_id(university_id):
            names.insert(0, f"{student_id}__{university_id}.json")
        for name in names:
            _p = id_file_path(_SOP_DIR, name[:-5])
            data = _read_json(str(_p)) if _p else None
            if isinstance(data, dict):
                text = data.get("sop_text") or data.get("text")
                if text:
                    return str(text)
        return None


class LiveDocVerificationService:
    """Surface the results of the verify pipeline as DocumentRecords.

    Reads the per-student document store (the uploaded + verified documents the
    verify flow wrote). Status maps the verify verdict onto the apply module's
    DocumentStatus vocabulary so the readiness checker's gate is driven by the
    REAL 5-step pipeline outcome, not a hardcoded stub.
    """

    def _load_all(self, student_id: str) -> List[Dict[str, Any]]:
        _p = id_file_path(_DOCS_DIR, student_id)
        data = _read_json(str(_p)) if _p else None
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
        if isinstance(data, dict):  # keyed by doc_type
            return [dict(v, doc_type=k) for k, v in data.items() if isinstance(v, dict)]
        return []

    @staticmethod
    def _status_for(raw: Dict[str, Any]) -> str:
        verdict = str(raw.get("verdict") or raw.get("status") or "").upper()
        if verdict in _VERIFIED_VERDICTS:
            return DocumentStatus.VERIFIED.value
        if verdict in {"REJECTED"}:
            return DocumentStatus.REJECTED.value
        if raw.get("uploaded"):
            return DocumentStatus.PENDING.value
        return DocumentStatus.MISSING.value

    def _to_record(self, raw: Dict[str, Any]) -> DocumentRecord:
        doc_type = _normalize_doc_type(str(raw.get("doc_type") or "unknown"))
        status = self._status_for(raw)
        return DocumentRecord(
            doc_type=doc_type,
            filename=raw.get("filename"),
            status=status,
            verified_by=(
                "DocumentVerificationAgent"
                if status == DocumentStatus.VERIFIED.value
                else None
            ),
            notes=raw.get("notes"),
        )

    def list_documents(self, student_id: str) -> List[DocumentRecord]:
        return [self._to_record(d) for d in self._load_all(student_id)]

    def verify_document(self, student_id: str, doc_type: str) -> DocumentRecord:
        wanted = _normalize_doc_type(doc_type)
        for raw in self._load_all(student_id):
            if _normalize_doc_type(str(raw.get("doc_type") or "")) == wanted:
                return self._to_record(raw)
        return DocumentRecord(doc_type=wanted, status=DocumentStatus.MISSING.value)
