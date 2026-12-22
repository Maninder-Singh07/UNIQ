"""Shared schemas (stdlib-only).

These types are the contract between modules. Everything crossing a module
boundary (profile, requirements, documents, field mappings, application
record) is one of these models — no loose dicts.

Built on the internal `core.model` layer so the module runs with zero external
dependencies; the public API (`model_dump`, `parse`) matches what pydantic
call-sites used, so a future swap to real pydantic is drop-in.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from .model import Model, field
from .statuses import ApplicationStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


# --------------------------------------------------------------------------
# Student profile (as returned by the existing platform's profile service)
# --------------------------------------------------------------------------
class StudentProfile(Model):
    student_id: str
    full_name: str
    email: str
    phone: Optional[str] = None
    date_of_birth: Optional[str] = None
    nationality: Optional[str] = None
    address: Optional[str] = None
    highest_qualification: Optional[str] = None
    gpa: Optional[float] = None
    test_scores: dict[str, Any] = field(default_factory=dict)
    sop_text: Optional[str] = None
    extras: dict[str, Any] = field(default_factory=dict)

    def as_field_lookup(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "full_name": self.full_name,
            "first_name": self.full_name.split()[0] if self.full_name else None,
            "last_name": self.full_name.split()[-1] if self.full_name else None,
            "email": self.email,
            "phone": self.phone,
            "date_of_birth": self.date_of_birth,
            "nationality": self.nationality,
            "address": self.address,
            "highest_qualification": self.highest_qualification,
            "gpa": self.gpa,
            "sop": self.sop_text,
        }
        for k, v in self.test_scores.items():
            data[f"test_{k.lower()}"] = v
        data.update(self.extras)
        return {k: v for k, v in data.items() if v is not None}


# --------------------------------------------------------------------------
# University + requirements
# --------------------------------------------------------------------------
class RequiredDocument(Model):
    doc_type: str
    mandatory: bool = True


class UniversityRequirements(Model):
    university_id: str
    university_name: str
    program: Optional[str] = None
    application_url: Optional[str] = None
    deadline: Optional[str] = None
    min_gpa: Optional[float] = None
    required_tests: dict[str, float] = field(default_factory=dict)
    required_documents: list[RequiredDocument] = field(default_factory=list)
    application_fields: list[str] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------
class DocumentStatus(str, Enum):
    VERIFIED = "verified"
    PENDING = "pending"
    MISSING = "missing"
    REJECTED = "rejected"


class DocumentRecord(Model):
    doc_type: str
    doc_id: str = field(default_factory=lambda: _new_id("doc"))
    filename: Optional[str] = None
    status: str = DocumentStatus.MISSING.value
    verified_by: Optional[str] = None
    notes: Optional[str] = None


# --------------------------------------------------------------------------
# Readiness
# --------------------------------------------------------------------------
class ReadinessReport(Model):
    eligible: bool
    missing_documents: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    eligibility_notes: list[str] = field(default_factory=list)
    document_notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Automation
# --------------------------------------------------------------------------
class FieldMapping(Model):
    canonical_field: str
    value: Any
    selector: Optional[str] = None
    confidence: float = 1.0


class AutomationResult(Model):
    success: bool
    filled_fields: list[FieldMapping] = field(default_factory=list)
    uploaded_documents: list[str] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)
    needs_student_action: bool = False
    student_action_reason: Optional[str] = None
    submitted: bool = False
    confirmation_id: Optional[str] = None
    simulated: bool = True


# --------------------------------------------------------------------------
# Applying-agent plan: checklist + one next action (the agent's own output)
# --------------------------------------------------------------------------
class ChecklistItem(Model):
    key: str
    label: str
    kind: str  # field | document | sop | review | submit | track
    state: str = "todo"  # done | todo | blocked | waiting
    detail: Optional[str] = None
    guidance: Optional[str] = None


class NextAction(Model):
    kind: str  # provide_fields | upload_document | write_sop | review_and_submit | mark_submitted | wait | retry | done
    label: str
    detail: Optional[str] = None
    blocking: bool = True
    fields: list[str] = field(default_factory=list)
    document: Optional[str] = None
    url: Optional[str] = None


# --------------------------------------------------------------------------
# Application record
# --------------------------------------------------------------------------
class StatusHistoryEntry(Model):
    status: ApplicationStatus
    at: datetime = field(default_factory=_utcnow)
    detail: Optional[str] = None
    simulated: bool = True


class ApplicationRecord(Model):
    student_id: str
    university_id: str
    university_name: str
    application_id: str = field(default_factory=lambda: _new_id("app"))
    program: Optional[str] = None
    status: ApplicationStatus = ApplicationStatus.PREPARING
    simulated: bool = True
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)
    history: list[StatusHistoryEntry] = field(default_factory=list)
    readiness: Optional[ReadinessReport] = None
    automation: Optional[AutomationResult] = None
    confirmation_id: Optional[str] = None
    pending_student_action: Optional[str] = None
    missing_fields: list[str] = field(default_factory=list)
    pending_document: Optional[str] = None
    progress: int = 0
    # Applying-agent plan, refreshed at every pause/transition.
    checklist: list[ChecklistItem] = field(default_factory=list)
    next_action: Optional[NextAction] = None
    readiness_percent: int = 0
    deadline: Optional[str] = None
    application_url: Optional[str] = None
    # Applying Agent v2: per-country system profile + deadline tracker.
    application_system: Optional[dict] = None
    deadline_info: Optional[dict] = None
    last_error: Optional[str] = None
    attempt_count: int = 0

    def set_status(self, status: ApplicationStatus, detail: Optional[str] = None) -> None:
        from .statuses import STATUS_PROGRESS

        self.status = status
        self.progress = STATUS_PROGRESS.get(status, self.progress)
        self.updated_at = _utcnow()
        self.history.append(
            StatusHistoryEntry(status=status, detail=detail, simulated=self.simulated)
        )


# --------------------------------------------------------------------------
# API payloads
# --------------------------------------------------------------------------
class ApplyRequest(Model):
    student_id: str
    university_id: str
    program: Optional[str] = None


class StudentActionRequest(Model):
    action: str
    payload: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------
# Manual review
# --------------------------------------------------------------------------
class ManualReviewRequest(Model):
    """A student's request for human review of an AI verification result."""

    student_id: str
    review_id: str = field(default_factory=lambda: _new_id("review"))
    university_id: str = ""
    application_id: Optional[str] = None
    document_type: str = ""
    filename: Optional[str] = None
    ai_verification_result: Optional[str] = None
    ai_confidence: Optional[float] = None
    detected_issues: list[str] = field(default_factory=list)
    status: str = "pending"  # pending | in_review | approved | rejected
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)
