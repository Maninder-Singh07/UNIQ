"""Typed errors used across the Application Agent."""


class ApplicationAgentError(Exception):
    """Base error for the module."""


class IntegrationError(ApplicationAgentError):
    """An upstream platform service (University/SOP/DocVerification) failed."""


class NotFoundError(ApplicationAgentError):
    """A requested entity (application, student, university) was not found."""


class RecoverableAutomationError(ApplicationAgentError):
    """Automation failed in a way the Retry & Recovery Manager may fix."""


class StudentActionRequired(ApplicationAgentError):
    """Genuine human input needed (CAPTCHA, OTP, payment authorization)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class ValidationFailed(ApplicationAgentError):
    """Entered application data failed validation and cannot be auto-fixed."""
