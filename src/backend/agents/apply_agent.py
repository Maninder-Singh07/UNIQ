"""Wrapper that adapts the Application Automation module to :class:`BaseAgent`.

The orchestrator and state machine live in
``src/backend/modules/apply/orchestrator/orchestrator.py`` + ``core/state.py``
and are exposed to FastAPI by ``src/backend/modules/apply/api/routers.py``.
This wrapper delegates :class:`AgentRequest` calls to the module's container
so other layers of the platform can drive the same workflow.

Supported actions:

  ``apply.health``    -> ``GET /api/v1/apply/health``
  ``apply.readiness`` -> ``GET /api/v1/apply/readiness/{s}/{u}``
  ``apply.run``       -> ``POST /api/v1/apply/apply``
  ``apply.list``      -> ``GET /api/v1/apply/applications``
  ``apply.get``       -> ``GET /api/v1/apply/applications/{id}``
  ``apply.resume``    -> ``POST /api/v1/apply/applications/{id}/resume``
  ``apply.audit``     -> ``GET /api/v1/apply/applications/{id}/audit``
  ``apply.inbox``     -> ``GET /api/v1/apply/inbox/{student_id}``
  ``apply.task``      -> ``GET /api/v1/apply/tasks/{task_id}``
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import AgentRequest, AgentResponse, BaseAgent


class ApplyAgent(BaseAgent):
    """Adapter exposing the application-automation module via the agent contract."""

    name = "apply"
    version = "1.0.0"
    description = (
        "Application automation agent (orchestrator, readiness checker, "
        "state machine, browser automation) embedded from "
        "src/backend/modules/apply."
    )

    def __init__(self) -> None:
        # Container holds every dependency the orchestrator needs; creating
        # it once at agent-construction time matches the FastAPI router
        # behaviour exactly.
        from ..modules.apply.container import get_container

        self._container = get_container()

    @property
    def supported_actions(self) -> List[str]:
        return [
            "apply.health",
            "apply.readiness",
            "apply.run",
            "apply.list",
            "apply.get",
            "apply.resume",
            "apply.audit",
            "apply.inbox",
            "apply.task",
        ]

    async def execute(self, request: AgentRequest) -> AgentResponse:
        action = request.action
        payload: Dict[str, Any] = request.payload or {}

        try:
            c = self._container

            if action == "apply.health":
                return AgentResponse(
                    success=True,
                    data={"status": "ok", "module": "application-agent", "embedded": "true"},
                )

            if action == "apply.readiness":
                return await self._readiness(payload)

            if action == "apply.run":
                return await self._run_application(payload)

            if action == "apply.list":
                records = [r.model_dump() for r in c.state.list_all()]
                student_id = payload.get("student_id")
                if student_id:
                    records = [r for r in records if r.get("student_id") == student_id]
                records = sorted(
                    records,
                    key=lambda r: r.get("created_at", ""),
                    reverse=True,
                )
                return AgentResponse(success=True, data={"applications": records})

            if action == "apply.get":
                application_id = str(payload.get("application_id") or "")
                record = c.state.get(application_id)
                if record is None:
                    return AgentResponse(
                        success=False, error=f"application '{application_id}' not found"
                    )
                return AgentResponse(success=True, data={"application": record.model_dump()})


            if action == "apply.resume":
                application_id = str(payload.get("application_id") or "")
                if c.state.get(application_id) is None:
                    return AgentResponse(
                        success=False, error=f"application '{application_id}' not found"
                    )
                from ..modules.apply.core.exceptions import NotFoundError
                from ..modules.apply.core.schemas import StudentActionRequest

                action_req = StudentActionRequest(**(payload.get("action") or {}))
                try:
                    task_id = c.tasks.submit(
                        f"resume:{application_id}",
                        c.orchestrator.resume,
                        application_id,
                        action_req,
                    )
                except NotFoundError as exc:
                    return AgentResponse(success=False, error=str(exc))
                return AgentResponse(
                    success=True,
                    data={"application_id": application_id, "task_id": task_id},
                )


            if action == "apply.audit":
                application_id = str(payload.get("application_id") or "")
                trail = c.audit.trail(application_id)
                return AgentResponse(success=True, data={"audit": trail})

            if action == "apply.inbox":
                student_id = str(payload.get("student_id") or "")
                if not student_id:
                    return AgentResponse(
                        success=False, error="payload.student_id is required"
                    )
                items = [
                    _record_to_inbox(r)
                    for r in c.state.list_all()
                    if r.student_id == student_id
                ]
                items.sort(key=lambda i: i.get("updated_at", ""), reverse=True)
                return AgentResponse(success=True, data={"inbox": items})

            if action == "apply.task":
                task_id = str(payload.get("task_id") or "")
                task = c.tasks.get(task_id)
                if task is None:
                    return AgentResponse(success=False, error=f"task '{task_id}' not found")
                return AgentResponse(success=True, data={"task": task})

            return AgentResponse(
                success=False,
                error=f"apply agent does not implement '{action}'",
            )
        except Exception as exc:  # pragma: no cover - defensive envelope
            return AgentResponse(success=False, error=repr(exc))

    async def health_check(self) -> bool:
        try:
            _ = self._container.state  # container built successfully
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Mirrors src/backend/modules/apply/api/routers.py
    # ------------------------------------------------------------------
    async def _readiness(self, payload: Dict[str, Any]) -> AgentResponse:
        from ..modules.apply.core.exceptions import NotFoundError

        c = self._container
        student_id = str(payload.get("student_id") or "")
        university_id = str(payload.get("university_id") or "")
        program: Optional[str] = payload.get("program")
        if not student_id or not university_id:
            return AgentResponse(
                success=False,
                error="payload.student_id and payload.university_id are required",
            )

        try:
            requirements = c.requirement_analyzer.load("readiness", university_id)
        except NotFoundError as exc:
            return AgentResponse(success=False, error=str(exc))

        try:
            profile = c.profile_loader.load("readiness", student_id, university_id)
        except NotFoundError:
            return AgentResponse(
                success=True,
                data={
                    "readiness": {
                        "eligible": False,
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
                    }
                },
            )

        documents = c.document_manager.collect("readiness", profile)
        report = c.readiness_checker.check(profile, requirements, documents)
        return AgentResponse(
            success=True,
            data={
                "readiness": {
                    "eligible": report.eligible,
                    "university_name": requirements.university_name,
                    "program": program or requirements.program,
                    "missing_documents": report.missing_documents,
                    "missing_fields": report.missing_fields,
                    "eligibility_notes": report.eligibility_notes,
                    "document_notes": report.document_notes,
                }
            },
        )

    async def _run_application(self, payload: Dict[str, Any]) -> AgentResponse:
        from ..modules.apply.core.config import get_settings
        from ..modules.apply.core.exceptions import NotFoundError
        from ..modules.apply.core.schemas import ApplicationRecord, ApplyRequest
        from ..modules.apply.core.statuses import ApplicationStatus

        c = self._container
        try:
            req = ApplyRequest(**payload)
        except Exception as exc:
            return AgentResponse(
                success=False,
                error=f"invalid apply payload: {exc}",
            )

        try:
            requirements = c.requirement_analyzer.load("api", req.university_id)
        except NotFoundError as exc:
            return AgentResponse(success=False, error=str(exc))

        # Duplicate-submission guard — matches the FastAPI router.
        for rec in c.state.list_all():
            if (
                rec.student_id == req.student_id
                and rec.university_id == req.university_id
                and rec.status not in _TERMINAL_STATUSES()
                and rec.status != ApplicationStatus.FAILED
            ):
                return AgentResponse(
                    success=False,
                    error=(
                        "An active application already exists for this university "
                        f"(id {rec.application_id}). Resume it instead of starting a new one."
                    ),
                )

        record = ApplicationRecord(
            student_id=req.student_id,
            university_id=req.university_id,
            university_name=requirements.university_name,
            program=req.program or requirements.program,
            simulated=get_settings().is_demo,
        )
        c.state.create(record)
        task_id = c.tasks.submit(
            f"apply:{record.application_id}",
            c.orchestrator.run,
            record,
        )
        return AgentResponse(
            success=True,
            data={
                "application_id": record.application_id,
                "task_id": task_id,
                "application": record.model_dump(),
            },
        )


# ---- Helpers ----------------------------------------------------------------
def _record_to_inbox(record) -> Dict[str, Any]:
    """Mirror the FastAPI router's inbox-projection shape."""
    status = getattr(record, "status", None)
    status_value = getattr(status, "value", str(status) if status else "")
    history = getattr(record, "history", []) or []
    title_university = getattr(record, "university_name", "") or ""
    return {
        "id": getattr(record, "application_id", None),
        "student_id": getattr(record, "student_id", None),
        "university_id": getattr(record, "university_id", None),
        "university_name": title_university,
        "program": getattr(record, "program", None),
        "status": status_value,
        "simulated": getattr(record, "simulated", None),
        "updated_at": _iso(getattr(record, "updated_at", None)),
        "created_at": _iso(getattr(record, "created_at", None)),
        "confirmation_id": getattr(record, "confirmation_id", None),
        "pending_student_action": getattr(record, "pending_student_action", None),
        "progress": getattr(record, "progress", None),
        "title": (
            f"{title_university} - "
            f"{str(status_value).replace('_', ' ').title() if status_value else ''}"
        ),
        "detail": getattr(history[-1], "detail", None) if history else None,
        "read": False,
    }


def _iso(value) -> Optional[str]:
    if value is None:
        return None
    iso = getattr(value, "isoformat", None)
    return iso() if callable(iso) else str(value)


def _TERMINAL_STATUSES():  # noqa: N802 (matches module-level constant naming)
    from ..modules.apply.core.statuses import ApplicationStatus

    return frozenset(s for s in ApplicationStatus if s.is_terminal)
