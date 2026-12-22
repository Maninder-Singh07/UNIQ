"""Application lifecycle statuses.

These are the canonical states surfaced to the dashboard. `simulated` on the
Application record distinguishes demo-produced states from live university
responses; the enum itself is source-agnostic.
"""

from __future__ import annotations

from enum import Enum


class ApplicationStatus(str, Enum):
    PREPARING = "Preparing Application"
    CHECKING_ELIGIBILITY = "Checking Eligibility"
    CHECKING_DOCUMENTS = "Checking Documents"
    READY_TO_APPLY = "Ready to Apply"
    APPLICATION_STARTED = "Application Started"
    FILLING_APPLICATION = "Filling Application"
    UPLOADING_DOCUMENTS = "Uploading Documents"
    WAITING_FOR_STUDENT_ACTION = "Waiting for Student Action"
    WAITING_FOR_DOCUMENT = "Waiting for Document"
    SUBMITTED = "Submitted"
    UNDER_REVIEW = "Under Review"
    ADDITIONAL_DOCUMENTS_REQUESTED = "Additional Documents Requested"
    INTERVIEW_REQUESTED = "Interview Requested"
    CONDITIONAL_OFFER = "Conditional Offer"
    OFFER_LETTER = "Offer Letter"
    ACCEPTED = "Accepted"
    REJECTED = "Rejected"
    COMPLETED = "Completed"
    FAILED = "Failed"

    @property
    def is_terminal(self) -> bool:
        return self in {
            ApplicationStatus.ACCEPTED,
            ApplicationStatus.REJECTED,
            ApplicationStatus.COMPLETED,
            ApplicationStatus.FAILED,
        }


# Ordered progress pipeline used by the dashboard progress bar. Post-submission
# states branch (review -> offer/interview/rejection), so only the linear
# pre-submission spine is fixed; later states map to a progress percentage.
STATUS_PROGRESS: dict[ApplicationStatus, int] = {
    ApplicationStatus.PREPARING: 5,
    ApplicationStatus.CHECKING_ELIGIBILITY: 15,
    ApplicationStatus.CHECKING_DOCUMENTS: 25,
    ApplicationStatus.READY_TO_APPLY: 35,
    ApplicationStatus.APPLICATION_STARTED: 45,
    ApplicationStatus.FILLING_APPLICATION: 55,
    ApplicationStatus.UPLOADING_DOCUMENTS: 65,
    ApplicationStatus.WAITING_FOR_STUDENT_ACTION: 70,
    ApplicationStatus.WAITING_FOR_DOCUMENT: 70,
    ApplicationStatus.SUBMITTED: 75,
    ApplicationStatus.UNDER_REVIEW: 80,
    ApplicationStatus.ADDITIONAL_DOCUMENTS_REQUESTED: 80,
    ApplicationStatus.INTERVIEW_REQUESTED: 85,
    ApplicationStatus.CONDITIONAL_OFFER: 90,
    ApplicationStatus.OFFER_LETTER: 95,
    ApplicationStatus.ACCEPTED: 100,
    ApplicationStatus.REJECTED: 100,
    ApplicationStatus.COMPLETED: 100,
    ApplicationStatus.FAILED: 100,
}
