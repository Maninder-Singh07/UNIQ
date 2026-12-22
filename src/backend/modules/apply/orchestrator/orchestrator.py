"""Application Orchestrator.

Owns the end-to-end application workflow and implements the AI thinking loop
at every stage:

    Observe -> Understand -> Plan -> Act -> Verify -> Recover -> Continue

The orchestrator never talks to storage, integrations, or the browser engine
directly — it composes the injected modules. That keeps it testable and keeps
every module reusable elsewhere.
"""

from __future__ import annotations

import time
from typing import Optional

from ..automation.browser_engine import BrowserAutomationEngine
from ..core.audit import AuditLogger
from ....core.security import id_file_path
from ..core.exceptions import NotFoundError
from ..core.retry import RetryManager
from ..core.schemas import (
    ApplicationRecord,
    AutomationResult,
    StudentActionRequest,
    StudentProfile,
    UniversityRequirements,
)
from ..core.state import StateManager
from ..core.statuses import ApplicationStatus
from ..domain.agent import ApplyingAgent
from ..domain.document_manager import DocumentManager
from ..domain.profile_loader import StudentProfileLoader
from ..domain.readiness import ApplicationReadinessChecker
from ..domain.requirement_analyzer import UniversityRequirementAnalyzer


class ApplicationOrchestrator:
    def __init__(
        self,
        state: StateManager,
        profile_loader: StudentProfileLoader,
        requirement_analyzer: UniversityRequirementAnalyzer,
        readiness_checker: ApplicationReadinessChecker,
        document_manager: DocumentManager,
        automation: BrowserAutomationEngine,
        retry: RetryManager,
        audit: AuditLogger,
    ) -> None:
        self._state = state
        self._profiles = profile_loader
        self._requirements = requirement_analyzer
        self._readiness = readiness_checker
        self._documents = document_manager
        self._automation = automation
        self._retry = retry
        self._audit = audit
        self._agent = ApplyingAgent()

    # ------------------------------------------------------------------
    # Entry point: run the full workflow for one application
    # ------------------------------------------------------------------
    def run(self, record: ApplicationRecord) -> ApplicationRecord:
        aid = record.application_id
        record.attempt_count += 1
        record.last_error = None
        try:
            # OBSERVE: load everything we know about student + university.
            profile, requirements = self._observe(record)

            # UNDERSTAND: eligibility + documents + readiness.
            if not self._understand(record, profile, requirements):
                return record  # blocked on student; status already set

            # PLAN + ACT + VERIFY + RECOVER: automation with human gates.
            self._act(record, profile, requirements, resume=False)
            return record
        except NotFoundError as exc:
            record.last_error = str(exc)
            self._state.transition(record, ApplicationStatus.FAILED, str(exc))
            self._plan(record)
            return record
        except Exception as exc:  # never let one failure kill the worker silently
            self._audit.log(aid, "orchestrator_error", repr(exc), level="error")
            record.last_error = "Interrupted — your saved answers and documents are kept. Retry to continue."
            self._state.transition(record, ApplicationStatus.FAILED, repr(exc))
            self._plan(record)
            return record

    # ------------------------------------------------------------------
    # AI loop stages
    # ------------------------------------------------------------------
    def _observe(
        self, record: ApplicationRecord
    ) -> tuple[StudentProfile, UniversityRequirements]:
        self._state.transition(record, ApplicationStatus.PREPARING, "Loading student profile")
        profile = self._profiles.load(
            record.application_id, record.student_id, record.university_id
        )
        requirements = self._requirements.load(record.application_id, record.university_id)
        record.program = record.program or requirements.program
        record.deadline = requirements.deadline or record.deadline
        record.application_url = requirements.application_url or record.application_url
        self._state.save(record)
        return profile, requirements

    def _plan(self, record, profile=None, requirements=None) -> None:
        """Refresh checklist + one next action via the Applying Agent."""
        try:
            if profile is None or requirements is None:
                profile, requirements = self._observe_quiet(record)
            documents = self._documents.collect(record.application_id, profile)
            self._agent.plan(record, profile, requirements, documents)
        except Exception as exc:  # planning must never break the workflow
            self._audit.log(record.application_id, "plan_error", repr(exc), level="warning")
        self._state.save(record)

    def _observe_quiet(self, record):
        profile = self._profiles.load(record.application_id, record.student_id, record.university_id)
        requirements = self._requirements.load(record.application_id, record.university_id)
        return profile, requirements

    def _understand(
        self,
        record: ApplicationRecord,
        profile: StudentProfile,
        requirements: UniversityRequirements,
    ) -> bool:
        aid = record.application_id

        self._state.transition(record, ApplicationStatus.CHECKING_ELIGIBILITY)
        self._state.transition(record, ApplicationStatus.CHECKING_DOCUMENTS)
        documents = self._documents.collect(aid, profile)

        report = self._readiness.check(profile, requirements, documents)
        record.readiness = report
        self._state.save(record)

        # Eligibility (GPA/tests) and missing profile fields still block.
        # Missing documents do NOT block — they are requested just-in-time
        # during the automation phase (_act), one at a time.
        has_eligibility_issue = bool(report.eligibility_notes)
        has_missing_fields = bool(report.missing_fields)

        if has_eligibility_issue or has_missing_fields:
            reasons = report.eligibility_notes[:]
            if report.missing_fields:
                reasons.append("missing fields: " + ", ".join(report.missing_fields))
            self._state.transition(
                record,
                ApplicationStatus.WAITING_FOR_STUDENT_ACTION,
                "; ".join(reasons) or "not eligible",
            )
            record.pending_student_action = "provide_missing_information"
            record.missing_fields = list(report.missing_fields)
            self._plan(record, profile, requirements)
            return False

        self._state.transition(record, ApplicationStatus.READY_TO_APPLY, "All checks passed")
        self._plan(record, profile, requirements)
        return True

    def _next_missing_document(
        self,
        record: ApplicationRecord,
        profile: StudentProfile,
        requirements: UniversityRequirements,
    ) -> Optional[str]:
        """Return the first required document that is missing or unverified.

        Documents already verified are skipped. SOP is satisfied by the SOP
        agent's text on the profile. Returns None when all requirements are met.
        """
        documents = self._documents.collect(record.application_id, profile)
        by_type = {d.doc_type: d for d in documents}
        for req_doc in requirements.required_documents:
            if req_doc.doc_type == "sop" and profile.sop_text:
                continue
            doc = by_type.get(req_doc.doc_type)
            if doc is None or doc.status in {"missing", "rejected"}:
                return req_doc.doc_type
        return None

    def _act(
        self,
        record: ApplicationRecord,
        profile: StudentProfile,
        requirements: UniversityRequirements,
        *,
        resume: bool,
        human_gate_resolved: bool = False,
    ) -> None:
        aid = record.application_id

        # Just-in-time document check: if a required document is still
        # missing, pause and ask for exactly that one document.
        missing_doc = self._next_missing_document(record, profile, requirements)
        if missing_doc is not None:
            self._state.transition(
                record,
                ApplicationStatus.WAITING_FOR_DOCUMENT,
                f"Document required: {missing_doc}",
            )
            record.pending_student_action = "document_required"
            record.pending_document = missing_doc
            self._plan(record, profile, requirements)
            return

        record.pending_document = None
        self._state.transition(record, ApplicationStatus.APPLICATION_STARTED, "Launching browser agent")

        # Prepare field mappings (PLAN) and the upload set.
        documents = self._documents.collect(aid, profile)
        uploadable = self._documents.uploadable(documents)
        mappings = self._automation._matcher.map_profile(  # PLAN: match fields
            profile, requirements.application_fields
        )
        if profile.sop_text:
            from ..core.schemas import FieldMapping

            mappings.append(
                FieldMapping(canonical_field="sop", value=profile.sop_text, confidence=1.0)
            )

        def on_step(step: str) -> None:
            if step.startswith("fill:"):
                self._state.transition(record, ApplicationStatus.FILLING_APPLICATION, step)
            elif step.startswith("upload:"):
                self._state.transition(record, ApplicationStatus.UPLOADING_DOCUMENTS, step)

        # ACT with recoverable-error handling (RECOVER).
        result: AutomationResult = self._retry.run(
            aid,
            "browser_automation",
            lambda: self._automation.run(
                aid,
                profile,
                requirements,
                mappings,
                uploadable,
                resume_after_student_action=(resume or human_gate_resolved),
                step_callback=on_step,
            ),
        )
        record.automation = result
        self._state.save(record)

        # VERIFY the outcome.
        if result.needs_student_action:
            self._state.transition(
                record,
                ApplicationStatus.WAITING_FOR_STUDENT_ACTION,
                result.student_action_reason,
            )
            # Normalised action CODE for the UI; human text stays in history.
            reason = (result.student_action_reason or "").lower()
            record.pending_student_action = (
                "captcha_required" if "captcha" in reason
                else "provide_missing_information" if "validation" in reason
                else "review_and_submit"
            )
            self._plan(record, profile, requirements)
            return

        if result.submitted:
            record.confirmation_id = result.confirmation_id
            self._state.transition(
                record, ApplicationStatus.SUBMITTED, f"confirmation {result.confirmation_id}"
            )
            self._post_submission(record)
            self._plan(record, profile, requirements)
            return

        record.last_error = "Preparation did not finish. Retry — saved work is kept."
        self._state.transition(record, ApplicationStatus.FAILED, "automation incomplete")
        self._plan(record, profile, requirements)

    # ------------------------------------------------------------------
    # Post-submission tracking (demo simulates the university's decision)
    # ------------------------------------------------------------------
    def _post_submission(self, record: ApplicationRecord) -> None:
        if not record.simulated:
            # In live mode, university decisions arrive via webhooks/polling;
            # here we simply move to UNDER_REVIEW and stop.
            self._state.transition(record, ApplicationStatus.UNDER_REVIEW)
            return

        # Simulated decision pipeline, clearly flagged simulated=True so the
        # dashboard can distinguish it from a real university response.
        for status, detail, delay in [
            (ApplicationStatus.UNDER_REVIEW, "University is reviewing the application", 1.0),
            (ApplicationStatus.CONDITIONAL_OFFER, "Conditional offer issued (simulated)", 1.0),
            (ApplicationStatus.OFFER_LETTER, "Offer letter available (simulated)", 1.0),
        ]:
            time.sleep(delay)
            self._state.transition(record, status, detail)

    # ------------------------------------------------------------------
    # Resume after the student completes a human gate
    # ------------------------------------------------------------------
    def resume(self, application_id: str, action: StudentActionRequest) -> ApplicationRecord:
        record = self._state.get(application_id)
        if record is None:
            raise NotFoundError(f"application '{application_id}' not found")

        self._audit.log(application_id, "student_action", action.action)
        # Student submitted themselves on the official portal (the only
        # submission path — UniQ never submits or handles credentials).
        if action.action == "mark_submitted" and record.status.is_terminal:
            return record
        if action.action == "mark_submitted":
            record.confirmation_id = str(
                (action.payload or {}).get("confirmation_id") or record.confirmation_id or ""
            ) or None
            record.pending_student_action = None
            record.pending_document = None
            self._state.transition(
                record, ApplicationStatus.SUBMITTED,
                f"Submitted by student on official portal; confirmation {record.confirmation_id or 'not provided'}",
            )
            self._plan(record)
            self._state.transition(record, ApplicationStatus.UNDER_REVIEW)
            self._plan(record)
            return record
        if record.status.is_terminal and action.action != "retry":
            return record  # terminal applications are not silently re-run
        record.pending_student_action = None

        # Document provided: the student uploaded and verified a document
        # (the verify pipeline's package_writer already persisted the result
        # to the apply document store). Clear the pending document and re-run
        # the workflow to check for the next requirement.
        if action.action == "document_provided":
            record.pending_document = None
            self._state.save(record)
            return self.run(record)

        # Apply any inline field values the student provided (e.g. filling a gap
        # directly from the missing-info modal) into their stored profile extras,
        # so the profile loader picks them up on the next _observe.
        # Accept both {fields: {...}} and a flat {name: value} payload.
        if isinstance(action.payload, dict):
            fields = action.payload.get("fields") if isinstance(action.payload.get("fields"), dict) else action.payload
        else:
            fields = None
        if isinstance(fields, dict) and fields:
            from datetime import datetime, timezone

            import json as _json
            import os as _os

            # Write into the file-based profile store that LiveProfileService
            # reads from (integrations/live.py _PROFILES_DIR), so the next
            # _observe picks up the answers the student provided here.
            from ..integrations.live import _PROFILES_DIR

            _os.makedirs(_PROFILES_DIR, exist_ok=True)
            _safe = id_file_path(_PROFILES_DIR, record.student_id)
            if _safe is None:
                raise ValueError("Invalid student_id")
            _path = str(_safe)
            pdata: dict = {}
            try:
                with open(_path, "r", encoding="utf-8") as fh:
                    loaded = _json.load(fh)
                if isinstance(loaded, dict):
                    pdata = loaded
            except (OSError, ValueError):
                pass
            # Promote well-known profile keys to top-level; the rest go to extras.
            _TOP_KEYS = {
                "full_name", "name", "email", "phone", "date_of_birth",
                "nationality", "address", "highest_qualification", "gpa",
            }
            extras = dict(pdata.get("extras") or {})
            import re as _re
            for k, v in fields.items():
                if not isinstance(k, str) or not isinstance(v, (str, int, float)):
                    continue  # never poison the profile with nested objects
                v = str(v).strip()
                if not v:
                    continue
                if k == "email" and not _re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
                    continue
                if k == "date_of_birth" and not _re.match(r"^\d{4}-\d{2}-\d{2}$", v):
                    continue
                if k == "gpa":
                    try:
                        float(v)
                    except ValueError:
                        continue
                if k in _TOP_KEYS:
                    pdata[k] = v
                else:
                    extras[k] = v
            pdata["extras"] = extras
            pdata["updated_at"] = datetime.now(timezone.utc).isoformat()
            with open(_path, "w", encoding="utf-8") as fh:
                _json.dump(pdata, fh, indent=2, default=str)
            record.missing_fields = [f for f in record.missing_fields if f not in fields]

        self._state.save(record)

        human_gate = action.action in ("captcha_solved", "otp_submitted", "human_gate_resolved")

        # If we never got past readiness, re-run from the top; otherwise resume
        # automation past the human gate.
        if record.readiness is None or not record.readiness.eligible:
            return self.run(record)

        profile, requirements = self._observe(record)
        self._act(record, profile, requirements, resume=True, human_gate_resolved=human_gate)
        return record
