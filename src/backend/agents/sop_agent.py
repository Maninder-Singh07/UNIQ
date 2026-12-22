"""Wrapper that adapts the SOP module's :class:`SOPService` to :class:`BaseAgent`.

The actual logic lives in
``src/backend/modules/sop/services/sop_service.py`` and is exposed to FastAPI
by ``src/backend/modules/sop/api/routers/sop.py``. This wrapper simply
dispatches :class:`AgentRequest` calls into ``SOPService.check_completeness``,
``.generate`` and ``.revise`` so other layers of the platform can talk to the
SOP capability uniformly.

Supported actions:

  ``sop.health``       -> ``GET /api/v1/sop/health``
  ``sop.fields``       -> ``GET /api/v1/sop/fields``   (dynamic form schema)
  ``sop.completeness`` -> ``POST /api/v1/sop/requirements``
  ``sop.generate``     -> ``POST /api/v1/sop/generate``
  ``sop.revise``       -> ``POST /api/v1/sop/revise``
"""

from __future__ import annotations

from typing import Any, Dict, List

from ._sop_adapters import (
    _completeness_to_dict,
    _field_to_dict,
    _outcome_to_dict,
    _to_generation_options,
    _to_student_answers,
    _to_university_insights,
    _to_university_target,
)
from .base import AgentRequest, AgentResponse, BaseAgent


class SOPAgent(BaseAgent):
    """Adapter exposing the SOP module via the agent contract."""

    name = "sop"
    version = "1.0.0"
    description = (
        "Statement-of-Purpose generation agent (LLM with deterministic "
        "template fallback) embedded from src/backend/modules/sop."
    )

    def __init__(self) -> None:
        # Imported lazily so the agents package can be imported in environments
        # where the SOP module's heavy deps (openai, dotenv) are absent.
        from ..modules.sop.config.settings import get_settings
        from ..modules.sop.services.sop_service import SOPService

        self._settings = get_settings()
        self._service = SOPService(self._settings)

    @property
    def supported_actions(self) -> List[str]:
        return [
            "sop.health",
            "sop.fields",
            "sop.completeness",
            "sop.generate",
            "sop.revise",
        ]

    async def execute(self, request: AgentRequest) -> AgentResponse:
        action = request.action
        payload: Dict[str, Any] = request.payload or {}

        try:
            if action == "sop.health":
                return AgentResponse(
                    success=True,
                    data={
                        "status": "ok",
                        "ai_enabled": self._settings.ai_enabled,
                        "research_enabled": self._settings.research_enabled,
                        "environment": self._settings.environment,
                    },
                )

            if action == "sop.fields":
                from ..modules.sop.services.completeness import list_fields

                fields = list_fields()
                return AgentResponse(
                    success=True,
                    data={"fields": [_field_to_dict(f) for f in fields]},
                )

            if action == "sop.completeness":
                answers = _to_student_answers(payload.get("answers") or {})
                target = _to_university_target(payload.get("target"))
                report = self._service.check_completeness(
                    answers,
                    target,
                    include_optional_questions=bool(
                        payload.get("include_optional_questions", False)
                    ),
                )
                return AgentResponse(
                    success=True,
                    data={"completeness": _completeness_to_dict(report)},
                )

            if action == "sop.generate":
                answers = _to_student_answers(payload.get("answers") or {})
                target = _to_university_target(payload.get("target"))
                insights = _to_university_insights(payload.get("insights") or {})
                options_payload = payload.get("options") or {}
                options = _to_generation_options(options_payload)
                outcome = self._service.generate(
                    target=target, answers=answers, options=options, insights=insights
                )
                return AgentResponse(
                    success=True,
                    data={"outcome": _outcome_to_dict(outcome)},
                    metadata={"model": outcome.model},
                )

            if action == "sop.revise":
                sop_text = str(payload.get("sop_text") or "")
                key_points = list(payload.get("key_points") or [])
                feedback = str(payload.get("feedback") or "")
                target = _to_university_target(payload.get("target"))
                options = _to_generation_options(payload.get("options") or {})
                outcome = self._service.revise(
                    sop_text=sop_text,
                    key_points=key_points,
                    feedback=feedback,
                    target=target,
                    options=options,
                )
                return AgentResponse(
                    success=True,
                    data={"outcome": _outcome_to_dict(outcome)},
                    metadata={"model": outcome.model},
                )

            return AgentResponse(
                success=False,
                error=f"sop agent does not implement '{action}'",
            )
        except Exception as exc:  # pragma: no cover - defensive envelope
            return AgentResponse(success=False, error=repr(exc))

    async def health_check(self) -> bool:
        try:
            # Touching the settings accessor fails fast if the embedded SOP
            # module cannot initialise (missing .env, missing deps, etc.).
            _ = self._settings.ai_enabled
            return True
        except Exception:
            return False
