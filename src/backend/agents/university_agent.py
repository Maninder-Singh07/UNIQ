"""Wrapper that adapts the eligibility-first recommendation engine to
:class:`BaseAgent`.

The actual logic lives in :mod:`src.backend.core.models` (8-pillar ranking,
eligibility checks, budget/grading parsing) and is exposed to the FastAPI app
by :mod:`src.backend.services.university_service`. This module adds nothing
to that logic — it just routes :class:`AgentRequest` calls into the same
service-layer functions, so any other layer of the platform can talk to the
University Agent uniformly.

Supported actions:

  ``university.meta``       -> ``GET /api/meta``        (countries, courses, etc.)
  ``university.validate``   -> ``POST /api/validate``    (live profile validation)
  ``university.search``     -> ``POST /api/search``      (full ranked results)
  ``university.detail``     -> ``POST /api/university/{key}``
  ``university.roadmap``    -> ``POST /api/university/{key}/roadmap``
  ``university.rerank``     -> ``POST /api/rerank``
  ``university.compare``    -> ``POST /api/compare``
"""

from __future__ import annotations

from typing import Any, Dict, List

from ..services import university_service
from .base import AgentRequest, AgentResponse, BaseAgent


class UniversityAgent(BaseAgent):
    """Adapter exposing the recommendation engine via the agent contract."""

    name = "university"
    version = "1.0.0"
    description = (
        "Eligibility-first university recommendation engine (8-pillar ranking "
        "across 237 institutions, with budget and grading parsers)."
    )

    @property
    def supported_actions(self) -> List[str]:
        return [
            "university.meta",
            "university.validate",
            "university.search",
            "university.detail",
            "university.roadmap",
            "university.rerank",
            "university.compare",
        ]

    async def execute(self, request: AgentRequest) -> AgentResponse:
        action = request.action
        payload: Dict[str, Any] = request.payload or {}

        try:
            if action == "university.meta":
                return AgentResponse(success=True, data=university_service.get_meta())

            if action == "university.validate":
                data = university_service.validate_profile(payload)
                return AgentResponse(success=True, data=data)

            if action == "university.search":
                data = university_service.search(payload)
                return AgentResponse(success=True, data=data)

            if action == "university.detail":
                key = payload.get("key")
                profile = payload.get("profile") or {}
                if not key:
                    return AgentResponse(
                        success=False,
                        error="payload.key is required for university.detail",
                    )
                data = university_service.university_detail(key, profile)
                if data is None:
                    return AgentResponse(
                        success=False, error=f"university '{key}' not found"
                    )
                return AgentResponse(success=True, data=data)

            if action == "university.roadmap":
                key = payload.get("key")
                profile = payload.get("profile") or {}
                if not key:
                    return AgentResponse(
                        success=False,
                        error="payload.key is required for university.roadmap",
                    )
                data = university_service.admission_roadmap(key, profile)
                if data is None:
                    return AgentResponse(
                        success=False, error=f"university '{key}' not found"
                    )
                return AgentResponse(success=True, data=data)

            if action == "university.rerank":
                data = university_service.rerank(payload)
                return AgentResponse(success=True, data=data)

            if action == "university.compare":
                data = university_service.compare(payload)
                return AgentResponse(success=True, data=data)

            return AgentResponse(
                success=False,
                error=f"university agent does not implement '{action}'",
            )
        except Exception as exc:  # pragma: no cover - defensive envelope
            return AgentResponse(success=False, error=repr(exc))

    async def health_check(self) -> bool:
        # The recommendation engine is pure-Python + stdlib. Health = the
        # meta endpoint returns a dict (it always does in the current
        # implementation, so we treat any non-exception as healthy).
        try:
            university_service.get_meta()
            return True
        except Exception:
            return False
