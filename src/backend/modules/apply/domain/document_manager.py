"""Document Manager.

Owns the document checklist for an application. Sources documents from the
Document Verification Agent (via adapter), tracks which are verified, and
synthesises an SOP document row when the SOP comes from the SOP agent's text.
"""

from __future__ import annotations

from ..core.audit import AuditLogger
from ..core.schemas import DocumentRecord, DocumentStatus, StudentProfile
from ..integrations.base import DocVerificationService


class DocumentManager:
    def __init__(self, doc_service: DocVerificationService, audit: AuditLogger) -> None:
        self._docs = doc_service
        self._audit = audit

    def collect(
        self, application_id: str, profile: StudentProfile
    ) -> list[DocumentRecord]:
        documents = self._docs.list_documents(profile.student_id)

        # If the SOP is present as agent-generated text, expose it as a
        # verified document so downstream upload steps treat it uniformly.
        if profile.sop_text and not any(d.doc_type == "sop" for d in documents):
            documents.append(
                DocumentRecord(
                    doc_type="sop",
                    filename="sop.txt",
                    status=DocumentStatus.VERIFIED.value,
                    verified_by="SopGenerationAgent",
                )
            )

        verified = sum(1 for d in documents if d.status == DocumentStatus.VERIFIED.value)
        self._audit.log(
            application_id,
            "documents_collected",
            f"{verified}/{len(documents)} verified",
        )
        return documents

    def uploadable(self, documents: list[DocumentRecord]) -> list[DocumentRecord]:
        """Only verified documents may be uploaded to a university portal."""
        return [d for d in documents if d.status == DocumentStatus.VERIFIED.value]
