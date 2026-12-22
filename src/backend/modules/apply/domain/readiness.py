"""Application Readiness Checker.

Combines eligibility (GPA/tests) with document completeness and field
availability to decide whether the agent may proceed, and exactly what is
missing if it may not. This is the 'Understand' gate before any automation.
"""

from __future__ import annotations

from ..core.schemas import (
    DocumentRecord,
    DocumentStatus,
    ReadinessReport,
    StudentProfile,
    UniversityRequirements,
)


class ApplicationReadinessChecker:
    def check(
        self,
        profile: StudentProfile,
        requirements: UniversityRequirements,
        documents: list[DocumentRecord],
    ) -> ReadinessReport:
        report = ReadinessReport(eligible=True)

        # -- Eligibility --------------------------------------------------
        if requirements.min_gpa is not None:
            if profile.gpa is None:
                report.eligible = False
                report.eligibility_notes.append("GPA not on profile")
            elif profile.gpa < requirements.min_gpa:
                report.eligible = False
                report.eligibility_notes.append(
                    f"GPA {profile.gpa} below required {requirements.min_gpa}"
                )

        for test, minimum in requirements.required_tests.items():
            score = profile.test_scores.get(test)
            if score is None:
                report.eligible = False
                report.eligibility_notes.append(f"missing test score: {test}")
            elif float(score) < float(minimum):
                report.eligible = False
                report.eligibility_notes.append(
                    f"{test} {score} below required {minimum}"
                )

        # -- Documents -------------------------------------------------------
        by_type = {d.doc_type: d for d in documents}
        has_sop = bool(profile.sop_text)
        for req_doc in requirements.required_documents:
            doc = by_type.get(req_doc.doc_type)
            if req_doc.doc_type == "sop" and has_sop and doc is None:
                continue  # SOP satisfied via the SOP agent's text
            if doc is None or doc.status in {
                DocumentStatus.MISSING.value,
                DocumentStatus.REJECTED.value,
            }:
                if req_doc.mandatory:
                    report.missing_documents.append(req_doc.doc_type)
                    report.document_notes.append(f"missing document: {req_doc.doc_type}")
            elif doc.status == DocumentStatus.PENDING.value:
                report.document_notes.append(f"document pending verification: {req_doc.doc_type}")

        # -- Fields ------------------------------------------------------------
        # Document types are never text fields, even if a catalogue lists
        # them under application_fields.
        doc_types = {d.doc_type for d in requirements.required_documents}
        lookup = profile.as_field_lookup()
        for field in requirements.application_fields:
            if field == "sop" or field in doc_types:
                continue  # covered above
            if lookup.get(field) in (None, ""):
                report.missing_fields.append(field)

        if report.missing_documents or report.missing_fields:
            report.eligible = False

        return report
