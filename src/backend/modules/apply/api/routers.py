"""Embedded FastAPI router for the Application Automation module.

Mounted by the host at ``/api/v1/apply`` in ``src/backend/api/routes.py`` —
mirrors the SOP/Verify embedding pattern. This router is the SAME surface as the
standalone Agent 4 ``application_agent.api.routes`` but lives here so the host
app serves it in-process with the LIVE integrations composition root
(``modules.apply.container.get_container``).

Paths below are relative; the host adds the ``/api/v1/apply`` prefix, so the
final public surface is:

  GET    /api/v1/apply/health
  POST   /api/v1/apply/apply
  GET    /api/v1/apply/readiness/{student_id}/{university_id}
  GET    /api/v1/apply/applications
  GET    /api/v1/apply/applications/{id}
  POST   /api/v1/apply/applications/{id}/resume
  GET    /api/v1/apply/applications/{id}/audit
  GET    /api/v1/apply/applications/{id}/inbox
  GET    /api/v1/apply/inbox/{student_id}
  POST   /api/v1/apply/tasks/{task_id}
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from ....core.beta_gate import require_document_sop_gate
from ....core.security import require_api_key, require_valid_id

from ..container import get_container
from ..core.config import get_settings
from ..core.exceptions import NotFoundError
from ..core.schemas import ApplyRequest, ManualReviewRequest, StudentActionRequest
from ..core.statuses import ApplicationStatus

router = APIRouter(tags=["application-agent"])

# Statuses from which a student may NOT start a duplicate application for the
# same university (an application already exists in a non-final state).
TERMINAL_STATUSES: frozenset = frozenset(
    s for s in ApplicationStatus if s.is_terminal
)

# Maps a lifecycle status to the dashboard inbox category so the UI can group,
# filter and badge messages. Derived from the canonical ApplicationStatus enum.
INBOX_CATEGORY_BY_STATUS: dict = {
    ApplicationStatus.PREPARING: "status_update",
    ApplicationStatus.CHECKING_ELIGIBILITY: "status_update",
    ApplicationStatus.CHECKING_DOCUMENTS: "status_update",
    ApplicationStatus.READY_TO_APPLY: "status_update",
    ApplicationStatus.APPLICATION_STARTED: "status_update",
    ApplicationStatus.FILLING_APPLICATION: "status_update",
    ApplicationStatus.UPLOADING_DOCUMENTS: "status_update",
    ApplicationStatus.WAITING_FOR_STUDENT_ACTION: "action_required",
    ApplicationStatus.WAITING_FOR_DOCUMENT: "document_request",
    ApplicationStatus.SUBMITTED: "status_update",
    ApplicationStatus.UNDER_REVIEW: "status_update",
    ApplicationStatus.ADDITIONAL_DOCUMENTS_REQUESTED: "document_request",
    ApplicationStatus.INTERVIEW_REQUESTED: "interview",
    ApplicationStatus.CONDITIONAL_OFFER: "offer",
    ApplicationStatus.OFFER_LETTER: "offer",
    ApplicationStatus.ACCEPTED: "acceptance",
    ApplicationStatus.REJECTED: "rejection",
    ApplicationStatus.COMPLETED: "status_update",
    ApplicationStatus.FAILED: "status_update",
}




# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "module": "application-agent", "embedded": "true"}


# ---------------------------------------------------------------------------
# Readiness gate — drives the "Apply Now" button state in the dashboard.
# Returns the readiness report without starting any automation.
# ---------------------------------------------------------------------------
@router.get("/readiness/{student_id}/{university_id}", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def readiness(student_id: str, university_id: str, program: Optional[str] = None) -> dict:
    require_valid_id(student_id)
    container = get_container()
    try:
        requirements = container.requirement_analyzer.load("readiness", university_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        profile = container.profile_loader.load("readiness", student_id, university_id)
    except NotFoundError:
        # A student with no saved profile is a normal first-visit state, not an
        # error: degrade gracefully by reporting "not eligible — profile
        # incomplete" so the dashboard keeps the Apply button disabled without
        # a 4xx that would look like a broken request. Only the documents the
        # university requires are surfaced (none are verified yet).
        return {
            "eligible": False,
            "can_start": True,
            "university_name": requirements.university_name,
            "program": program or requirements.program,
            "missing_documents": [
                d.doc_type for d in requirements.required_documents if d.mandatory
            ],
            "missing_fields": list(requirements.application_fields),
            "eligibility_notes": [
                "Complete your profile and upload your documents to apply."
            ],
            "document_notes": [],
            "deadline": requirements.deadline,
            "application_url": requirements.application_url,
            "next_action": {"kind": "provide_fields",
                            "label": "Complete your profile",
                            "detail": "Add your details once — UniQ reuses them for every application.",
                            "blocking": True, "fields": list(requirements.application_fields),
                            "document": None, "url": None},
        }
    documents = container.document_manager.collect("readiness", profile)
    report = container.readiness_checker.check(profile, requirements, documents)
    from ..core.schemas import ApplicationRecord as _Rec
    from ..domain.agent import FIELD_GUIDANCE, ApplyingAgent
    _probe = _Rec(student_id=student_id, university_id=university_id,
                  university_name=requirements.university_name,
                  program=program or requirements.program)
    ApplyingAgent().plan(_probe, profile, requirements, documents)
    # Apply Now must work directly: documents and missing profile fields are
    # collected just-in-time DURING the application (the orchestrator pauses
    # and asks for exactly what is needed next). The readiness report stays
    # informational; can_start is always True so the student is never blocked
    # by pre-upload/pre-SOP gates.
    can_start = True
    return {
        "eligible": report.eligible,
        "can_start": can_start,
        "university_name": requirements.university_name,
        "program": program or requirements.program,
        "missing_documents": report.missing_documents,
        "missing_fields": report.missing_fields,
        "eligibility_notes": report.eligibility_notes,
        "document_notes": report.document_notes,
        "checklist": [c.model_dump() for c in _probe.checklist],
        "next_action": _probe.next_action.model_dump() if _probe.next_action else None,
        "readiness_percent": _probe.readiness_percent,
        "deadline": requirements.deadline,
        "application_url": requirements.application_url,
        "field_guidance": FIELD_GUIDANCE,
        "application_system": _probe.application_system,
        "deadline_info": _probe.deadline_info,
    }


# ---------------------------------------------------------------------------
# Apply — enqueue the full automation workflow (async, background task).
# ---------------------------------------------------------------------------
@router.post("/apply", status_code=202, dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def apply(req: ApplyRequest) -> dict[str, str]:
    require_valid_id(req.student_id)
    container = get_container()
    try:
        requirements = container.requirement_analyzer.load("api", req.university_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    # Duplicate-submission guard: refuse if an active application already exists
    # for this student+university pair.
    existing = container.state.list_all()
    for rec in existing:
        if (
            rec.student_id == req.student_id
            and rec.university_id == req.university_id
            and rec.status not in TERMINAL_STATUSES
            and rec.status != ApplicationStatus.FAILED
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "An active application already exists for this university. Resume it instead of starting a new one.",
                    "existing_application_id": rec.application_id,
                },
            )

    # Typed as the host's pydantic ApplyRequest; build the internal record.
    from ..core.schemas import ApplicationRecord as InternalApplicationRecord

    record = InternalApplicationRecord(
        student_id=req.student_id,
        university_id=req.university_id,
        university_name=requirements.university_name,
        program=req.program or requirements.program,
        simulated=get_settings().is_demo,
    )
    container.state.create(record)
    task_id = container.tasks.submit(
        f"apply:{record.application_id}", container.orchestrator.run, record
    )
    return {"application_id": record.application_id, "task_id": task_id}


# ---------------------------------------------------------------------------
# Application queries
# ---------------------------------------------------------------------------
@router.get("/applications", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def list_applications(student_id: Optional[str] = None) -> list[dict]:
    container = get_container()
    records = container.state.list_all()
    if student_id:
        records = [r for r in records if r.student_id == student_id]
    records = sorted(records, key=lambda r: r.created_at, reverse=True)
    return [r.model_dump() for r in records]


@router.get("/applications/{application_id}", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def get_application(application_id: str) -> dict:
    container = get_container()
    record = container.state.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="application not found")
    return record.model_dump()


@router.get("/applications/{application_id}/plan", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def application_plan(application_id: str) -> dict:
    """Checklist + one next action + deadline, refreshed live."""
    container = get_container()
    record = container.state.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="application not found")
    container.orchestrator._plan(record)
    return {
        "application_id": record.application_id,
        "status": record.status.value,
        "checklist": [c.model_dump() for c in record.checklist],
        "next_action": record.next_action.model_dump() if record.next_action else None,
        "readiness_percent": record.readiness_percent,
        "deadline": record.deadline,
        "application_url": record.application_url,
        "pending_student_action": record.pending_student_action,
        "pending_document": record.pending_document,
        "missing_fields": record.missing_fields,
        "application_system": record.application_system,
        "deadline_info": record.deadline_info,
    }


@router.get("/required-documents/{university_id}")
def required_documents(university_id: str) -> dict:
    """ONLY the documents this university's applying system will ask for.

    Verify stage shows exactly this list first; once verified/uploaded,
    the applying stage runs smooth with no surprise document asks.
    Visa-stage documents are returned separately and never block applying.
    """
    container = get_container()
    try:
        requirements = container.requirement_analyzer.load("required-docs", university_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    from ..domain.systems import required_documents_for
    return required_documents_for(requirements)


@router.get("/systems")
def list_systems() -> list[dict]:
    """Per-country application system profiles (UCAS, Common App, uni-assist...)."""
    from ..domain.systems import SYSTEM_PROFILES, system_summary
    return [system_summary(p) for p in SYSTEM_PROFILES.values()]


@router.get("/systems/{system_key}")
def get_system(system_key: str) -> dict:
    from ..domain.systems import SYSTEM_PROFILES, system_summary
    profile = SYSTEM_PROFILES.get(system_key)
    if profile is None:
        raise HTTPException(status_code=404, detail="unknown application system")
    return system_summary(profile)


@router.get("/applications/{application_id}/packet", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def application_packet(application_id: str) -> dict:
    """Copy-ready application packet formatted for THIS university's system.

    All answers mapped to portal labels/formats, essay checked against the
    system limit, documents checked against format/size specs, deadline
    countdown included. Student pastes/uploads into the official portal
    and submits themselves - UniQ never submits or handles credentials.
    """
    container = get_container()
    record = container.state.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="application not found")
    profile, requirements = container.orchestrator._observe_quiet(record)
    documents = container.document_manager.collect(application_id, profile)
    from ..domain.systems import build_packet
    return build_packet(record, profile, requirements, documents)


@router.get("/applications/{application_id}/preflight", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def application_preflight(application_id: str) -> dict:
    """Pre-flight verifier: green/amber/red before portal submission."""
    container = get_container()
    record = container.state.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="application not found")
    profile, requirements = container.orchestrator._observe_quiet(record)
    documents = container.document_manager.collect(application_id, profile)
    from ..domain.systems import preflight_check
    return preflight_check(record, profile, requirements, documents)


@router.post("/applications/{application_id}/document-check", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def document_check(application_id: str, payload: dict) -> dict:
    """Check document metadata against this system's format/size/page specs.

    Body: {"documents": [{"doc_type", "filename", "size_bytes"|"size_mb",
    "pages", "format"}]} - metadata only, no file upload here.
    """
    container = get_container()
    record = container.state.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="application not found")
    _, requirements = container.orchestrator._observe_quiet(record)
    from ..domain.systems import check_documents, compose_system, resolve_system
    system = compose_system(resolve_system((requirements.extras or {}).get("country")),
                            requirements.university_name)
    provided = payload.get("documents") if isinstance(payload, dict) else None
    if not isinstance(provided, list) or any(not isinstance(d, dict) for d in provided):
        raise HTTPException(status_code=422, detail="body must be {documents: [{doc_type, filename, size_mb, pages}]}")
    return {"system": system.key, "verdicts": check_documents(system, provided, strict_metadata=True)}


@router.post("/applications/{application_id}/resume", status_code=202, dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def resume(application_id: str, action: StudentActionRequest) -> dict[str, str]:
    container = get_container()
    # Validate the application exists BEFORE submitting the async resume task,
    # so an unknown id returns 404 here instead of surfacing later as a failed
    # background task (orchestrator.resume raises NotFoundError inside the
    # thread, which tasks.submit cannot translate into an HTTP status).
    if container.state.get(application_id) is None:
        raise HTTPException(status_code=404, detail="application not found")
    _KNOWN = {"document_provided", "provide_missing_information", "captcha_solved",
              "otp_submitted", "human_gate_resolved", "submit_confirmed",
              "mark_submitted", "retry"}
    if action.action not in _KNOWN:
        raise HTTPException(status_code=422,
                            detail=f"unknown action '{action.action}'; expected one of {sorted(_KNOWN)}")
    _record = container.state.get(application_id)
    _status = str(getattr(_record.status, "value", _record.status))
    if action.action == "mark_submitted" and _status in (
            "Submitted", "Under Review", "Conditional Offer", "Offer Letter",
            "Accepted", "Completed", "Rejected", "Failed"):
        raise HTTPException(status_code=409,
                            detail=f"application already {_status.lower()}; cannot mark submitted again")
    if _status in ("Submitted", "Under Review", "Conditional Offer", "Offer Letter",
                   "Accepted", "Completed", "Rejected") and action.action != "mark_submitted":
        raise HTTPException(status_code=409,
                            detail=f"application already {_status.lower()}; no further student action accepted")
    if _status == "Failed" and action.action not in ("retry", "provide_missing_information"):
        raise HTTPException(status_code=409,
                            detail="application failed; retry or correct the missing information first")
    _pending = getattr(_record, "pending_student_action", None)
    _allowed = {
        "provide_missing_information": {"provide_missing_information"},
        "document_required": {"document_provided"},
        "captcha_required": {"captcha_solved", "human_gate_resolved"},
        "review_and_submit": {"mark_submitted", "submit_confirmed"},
    }
    if _pending in _allowed and action.action not in _allowed[_pending] \
            and action.action not in ("mark_submitted", "retry"):
        raise HTTPException(status_code=409,
                            detail=f"application is waiting for '{_pending}', not '{action.action}'")
    task_id = container.tasks.submit(
        f"resume:{application_id}", container.orchestrator.resume, application_id, action
    )
    return {"application_id": application_id, "task_id": task_id}


@router.get("/applications/{application_id}/audit", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def audit_trail(application_id: str) -> list[dict]:
    return get_container().audit.trail(application_id)


# ---------------------------------------------------------------------------
# Inbox — surfaces application status updates, offers, document requests, and
# university messages to the student dashboard.
# ---------------------------------------------------------------------------


def _record_to_inbox_item(record) -> dict:
    category = INBOX_CATEGORY_BY_STATUS.get(record.status, "status_update")
    return {
        "id": record.application_id,
        "student_id": record.student_id,
        "university_id": record.university_id,
        "university_name": record.university_name,
        "program": record.program,
        "status": record.status.value,
        "category": category,
        "simulated": record.simulated,
        "updated_at": record.updated_at.isoformat(),
        "created_at": record.created_at.isoformat(),
        "confirmation_id": record.confirmation_id,
        "pending_student_action": record.pending_student_action,
        "pending_document": record.pending_document,
        "progress": record.progress,
        "title": f"{record.university_name} — {record.status.value.replace('_', ' ').title()}",
        "detail": (record.history[-1].detail if record.history else None),
        "read": False,
    }


@router.get("/inbox/{student_id}", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def inbox(student_id: str, category: Optional[str] = None, unread_only: bool = False) -> list[dict]:
    require_valid_id(student_id)
    container = get_container()
    records = [r for r in container.state.list_all() if r.student_id == student_id]
    items = [_record_to_inbox_item(r) for r in records]
    if category:
        items = [i for i in items if i["category"] == category]
    items.sort(key=lambda i: i["updated_at"], reverse=True)
    return items


@router.get("/applications/{application_id}/inbox", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def application_inbox(application_id: str) -> dict:
    container = get_container()
    record = container.state.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="application not found")
    return _record_to_inbox_item(record)


# ---------------------------------------------------------------------------
# Manual review — student requests human review of an AI verification result.
# ---------------------------------------------------------------------------
def _manual_reviews_store():
    from ..core.storage import JsonStore
    from ..container import _DEFAULT_DATA_ROOT
    from pathlib import Path
    return JsonStore(Path(_DEFAULT_DATA_ROOT) / "manual_reviews.json")


@router.post("/manual-review", status_code=201, dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def create_manual_review(req: ManualReviewRequest) -> dict:
    """Create a manual review request. The request is persisted with status
    'pending'; a human reviewer would pick it up in a production system."""
    require_valid_id(req.student_id)
    _manual_reviews_store().put("manual_reviews", req.review_id, req.model_dump(mode="json"))
    return {
        "review_id": req.review_id,
        "status": req.status,
        "message": "Manual review request created. A reviewer will examine your document.",
    }


@router.get("/manual-review/{student_id}", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def list_manual_reviews(student_id: str) -> list[dict]:
    """List manual review requests for a student."""
    require_valid_id(student_id)
    return [r for r in _manual_reviews_store().query("manual_reviews")
            if r.get("student_id") == student_id]


# ---------------------------------------------------------------------------
# Background task status
# ---------------------------------------------------------------------------
@router.get("/tasks/{task_id}", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def task_status(task_id: str) -> dict:
    task = get_container().tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return task
