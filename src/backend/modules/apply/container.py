"""Embedded composition root for the Application Automation module.

Mirrors the standalone Agent 4 ``application_agent.container``, with two
intentional changes for in-process hosting:

  * Integrations — seed adapters are replaced by the LIVE adapters in
    ``integrations/live.py``, which read the host's real student profile,
    university catalogue, SOP text, and document-verification results.
  * Storage — the JSON store root is resolved to an ABSOLUTE path anchored to
    this file so it is independent of the host's process working directory
    (the standalone app relied on a relative ``storage/data`` path).

Everything else (orchestrator, domain, automation, core state/retry/audit/
security/storage wiring) is identical to the standalone engine, so the
workflow, pause/resume semantics, and audit trail match exactly.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from .automation.browser_engine import BrowserAutomationEngine
from .automation.field_matcher import FieldMatchingEngine
from .automation.validation import ValidationEngine
from .core.audit import AuditLogger
from .core.notifications import NotificationManager
from .core.retry import RetryManager
from .core.security import SecurityLayer
from .core.state import StateManager
from .core.storage import JsonStore
from .core.tasks import BackgroundTaskManager
from .domain.document_manager import DocumentManager
from .domain.profile_loader import StudentProfileLoader
from .domain.readiness import ApplicationReadinessChecker
from .domain.requirement_analyzer import UniversityRequirementAnalyzer
from .integrations.live import (
    LiveDocVerificationService,
    LiveProfileService,
    LiveSopService,
    LiveUniversityService,
)
from .orchestrator.orchestrator import ApplicationOrchestrator

# Absolute data root for the embedded module's persistence (applications,
# profiles, notifications, audit). Anchored to this file, NOT the process CWD.
_MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DATA_ROOT = os.path.join(_MODULE_DIR, "storage", "data")


class Container:
    def __init__(self, data_root: str | None = None) -> None:
        # core services
        self.audit = AuditLogger()
        self.storage = JsonStore(Path(data_root or _DEFAULT_DATA_ROOT) / "applications.json")
        self.security = SecurityLayer()
        self.notifications = NotificationManager(self.audit)
        self.tasks = BackgroundTaskManager(self.audit)
        self.retry = RetryManager(self.audit)
        self.state = StateManager(self.storage, self.notifications, self.audit)

        # LIVE integrations — read the host's real services. Swap here only.
        profile_service = LiveProfileService()
        university_service = LiveUniversityService()
        sop_service = LiveSopService()
        doc_service = LiveDocVerificationService()

        # domain modules
        self.profile_loader = StudentProfileLoader(profile_service, sop_service, self.audit)
        self.requirement_analyzer = UniversityRequirementAnalyzer(university_service, self.audit)
        self.readiness_checker = ApplicationReadinessChecker()
        self.document_manager = DocumentManager(doc_service, self.audit)

        # automation
        self.field_matcher = FieldMatchingEngine()
        self.validator = ValidationEngine()
        self.automation = BrowserAutomationEngine(self.field_matcher, self.validator, self.audit)

        # orchestrator
        self.orchestrator = ApplicationOrchestrator(
            state=self.state,
            profile_loader=self.profile_loader,
            requirement_analyzer=self.requirement_analyzer,
            readiness_checker=self.readiness_checker,
            document_manager=self.document_manager,
            automation=self.automation,
            retry=self.retry,
            audit=self.audit,
        )


@lru_cache
def get_container() -> Container:
    return Container()
