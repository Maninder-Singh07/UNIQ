"""University Requirement Analyzer.

Pulls the target university's requirements via the injected UniversityService
adapter (backed by the Discovery/Recommendation/Comparison agents in the full
platform) and normalises them for the Readiness Checker and Field Matcher.
"""

from __future__ import annotations

from ..core.audit import AuditLogger
from ..core.exceptions import NotFoundError
from ..core.schemas import UniversityRequirements
from ..integrations.base import UniversityService


class UniversityRequirementAnalyzer:
    def __init__(self, university_service: UniversityService, audit: AuditLogger) -> None:
        self._universities = university_service
        self._audit = audit

    def load(self, application_id: str, university_id: str) -> UniversityRequirements:
        req = self._universities.get_requirements(university_id)
        if req is None:
            self._audit.log(application_id, "university_missing", university_id, level="error")
            raise NotFoundError(f"university '{university_id}' not found")
        self._audit.log(
            application_id,
            "requirements_loaded",
            f"{req.university_name}: {len(req.application_fields)} fields, "
            f"{len(req.required_documents)} docs",
        )
        return req
