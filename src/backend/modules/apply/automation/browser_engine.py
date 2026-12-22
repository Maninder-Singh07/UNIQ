"""Browser Automation Engine.

Playwright-ready engine with two drivers behind one interface:

  * DemoDriver  — simulates the full navigation/fill/upload/submit sequence so
                  the complete workflow runs anywhere, without touching real
                  university sites (no CAPTCHA/legal exposure in a demo).
  * LiveDriver  — drives a real Chromium via Playwright using the Field
                  Matching Engine's selector candidates. LiveDriver is fully
                  written but only engaged when APP_AGENT_MODE=live.

The orchestrator talks only to `BrowserAutomationEngine.run()`, which returns
an AutomationResult. Where a portal genuinely requires a human (CAPTCHA, OTP,
payment authorization), the engine raises `StudentActionRequired` and the
orchestrator pauses; on resume it picks up at the same step.
"""

from __future__ import annotations

import time
from typing import Optional

from ..core.audit import AuditLogger
from ..core.config import get_settings
from ..core.exceptions import StudentActionRequired
from ..core.schemas import (
    AutomationResult,
    DocumentRecord,
    FieldMapping,
    StudentProfile,
    UniversityRequirements,
)
from .field_matcher import FieldMatchingEngine
from .validation import ValidationEngine


class BrowserAutomationEngine:
    def __init__(
        self,
        matcher: FieldMatchingEngine,
        validator: ValidationEngine,
        audit: AuditLogger,
    ) -> None:
        self._matcher = matcher
        self._validator = validator
        self._audit = audit
        self._settings = get_settings()

    def run(
        self,
        application_id: str,
        profile: StudentProfile,
        requirements: UniversityRequirements,
        mappings: list[FieldMapping],
        documents: list[DocumentRecord],
        *,
        resume_after_student_action: bool = False,
        step_callback=None,
    ) -> AutomationResult:
        if self._settings.is_demo:
            return self._run_demo(
                application_id,
                profile,
                requirements,
                mappings,
                documents,
                resume_after_student_action=resume_after_student_action,
                step_callback=step_callback,
            )
        return self._run_live(
            application_id, profile, requirements, mappings, documents,
            resume_after_student_action=resume_after_student_action,
            step_callback=step_callback,
        )

    # ------------------------------------------------------------------
    # Demo driver — simulated automation, realistic pacing
    # ------------------------------------------------------------------
    def _run_demo(
        self,
        application_id: str,
        profile: StudentProfile,
        requirements: UniversityRequirements,
        mappings: list[FieldMapping],
        documents: list[DocumentRecord],
        *,
        resume_after_student_action: bool,
        step_callback=None,
    ) -> AutomationResult:
        delay = self._settings.demo_step_delay_seconds

        def step(name: str) -> None:
            self._audit.log(application_id, "automation_step", name)
            if step_callback:
                step_callback(name)
            time.sleep(delay)

        result = AutomationResult(success=False, simulated=True)

        step("launch_browser")
        step(f"navigate:{requirements.application_url or 'about:blank'}")

        # Fill fields
        filled: list[FieldMapping] = []
        for m in mappings:
            step(f"fill:{m.canonical_field}")
            filled.append(m)
        result.filled_fields = filled

        # Upload documents
        uploaded: list[str] = []
        for doc in documents:
            step(f"upload:{doc.doc_type}")
            uploaded.append(doc.doc_type)
        result.uploaded_documents = uploaded

        # Validate before submit
        required = [f for f in requirements.application_fields if f != "sop"]
        errors = self._validator.validate(filled, required)
        result.validation_errors = errors
        if errors:
            self._audit.log(
                application_id, "validation_failed", "; ".join(errors), level="warning"
            )
            result.needs_student_action = True
            result.student_action_reason = "Resolve validation errors: " + "; ".join(errors)
            return result

        # Simulated human gate (CAPTCHA) — demonstrate pause/resume once,
        # unless this run is itself the resume after the student acted.
        if not resume_after_student_action:
            self._audit.log(application_id, "human_gate", "captcha_required")
            result.needs_student_action = True
            result.student_action_reason = (
                "CAPTCHA presented by the university portal — student action required"
            )
            return result

        step("submit")
        result.submitted = True
        result.success = True
        result.confirmation_id = f"CONF-{application_id[-8:].upper()}"
        self._audit.log(application_id, "submitted", result.confirmation_id)
        return result

    # ------------------------------------------------------------------
    # Live driver — Playwright against the real portal
    # ------------------------------------------------------------------
    def _run_live(
        self,
        application_id: str,
        profile: StudentProfile,
        requirements: UniversityRequirements,
        mappings: list[FieldMapping],
        documents: list[DocumentRecord],
        *,
        resume_after_student_action: bool,
        step_callback=None,
    ) -> AutomationResult:
        """Drive a real browser. Kept import-light so demo mode has no Playwright
        dependency; import happens here only when live mode is selected."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - depends on env
            raise RuntimeError(
                "Playwright is required for live mode. "
                "Install with `pip install playwright && playwright install chromium`."
            ) from exc

        result = AutomationResult(success=False, simulated=False)
        filled: list[FieldMapping] = []

        with sync_playwright() as pw:  # pragma: no cover - exercised in live env
            browser = pw.chromium.launch(headless=self._settings.browser_headless)
            page = browser.new_page()
            page.set_default_timeout(self._settings.browser_timeout_ms)
            try:
                if not requirements.application_url:
                    raise RuntimeError("university has no application_url configured")
                page.goto(requirements.application_url)
                self._dismiss_overlays(page)

                for m in mappings:
                    selector = self._resolve_selector(page, m.canonical_field)
                    if selector is None:
                        continue
                    try:
                        page.fill(selector, str(m.value))
                    except Exception as exc:
                        self._audit.log(
                            application_id,
                            "fill_retry",
                            f"{m.canonical_field}: overlay intercept ({exc!r}); retrying",
                            level="warning",
                        )
                        self._dismiss_overlays(page)
                        try:
                            page.fill(selector, str(m.value))
                        except Exception as exc2:
                            self._audit.log(
                                application_id,
                                "fill_failed",
                                f"{m.canonical_field}: {exc2!r}",
                                level="error",
                            )
                            continue
                    m.selector = selector
                    filled.append(m)
                    if step_callback:
                        step_callback(f"fill:{m.canonical_field}")
                result.filled_fields = filled

                # CAPTCHA / OTP detection: pause rather than attempt to bypass.
                if self._detect_human_gate(page) and not resume_after_student_action:
                    result.needs_student_action = True
                    result.student_action_reason = (
                        "Portal presented a CAPTCHA/OTP — student action required"
                    )
                    return result

                required = [f for f in requirements.application_fields if f != "sop"]
                errors = self._validator.validate(filled, required)
                result.validation_errors = errors
                if errors:
                    result.needs_student_action = True
                    result.student_action_reason = "Resolve validation errors"
                    return result

                # HARD RULE: never submit automatically, never handle portal
                # credentials/OTP/payment. Hand the prepared packet to the
                # student, who reviews and submits on the official portal.
                result.success = True
                result.needs_student_action = True
                result.student_action_reason = (
                    "Packet prepared — review and submit yourself on the official portal"
                )
            finally:
                browser.close()
        return result

    def _resolve_selector(self, page, field: str) -> Optional[str]:  # pragma: no cover
        for candidate in self._matcher.guess_selectors(field):
            try:
                if page.query_selector(candidate):
                    return candidate
            except Exception:
                continue
        return None

    def _dismiss_overlays(self, page) -> None:  # pragma: no cover
        """Close cookie banners / modal overlays that intercept pointer events.

        Best-effort: every selector is optional and guarded by try/except so an
        absent banner never breaks the flow.
        """
        candidates = [
            "button[aria-label*='close' i]",
            "button:has-text('Accept')",
            "button:has-text('I agree')",
            "button:has-text('Got it')",
            "button:has-text('Dismiss')",
            "button.cookie-accept", "#onetrust-accept-btn-handler",
            ".modal .close", "[data-dismiss='modal']",
        ]
        for sel in candidates:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    el.click(timeout=500)
            except Exception:
                continue

    def _detect_human_gate(self, page) -> bool:  # pragma: no cover
        markers = ["captcha", "recaptcha", "otp", "one-time password", "verify you are human"]
        html = page.content().lower()
        return any(m in html for m in markers)

    def _resolve_submit(self, page):  # pragma: no cover
        for sel in ["button[type='submit']", "input[type='submit']", "button:has-text('Submit')"]:
            el = page.query_selector(sel)
            if el:
                return el
        return None

    def _extract_confirmation(self, page) -> Optional[str]:  # pragma: no cover
        # Heuristic: look for an element mentioning 'confirmation' or 'reference'.
        try:
            el = page.query_selector("[class*='confirm'], [id*='confirm'], [class*='reference']")
            return el.inner_text().strip() if el else None
        except Exception:
            return None
