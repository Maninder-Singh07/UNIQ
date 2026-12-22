"""UniQ Applying Agent — the 4th agent's brain.

A deterministic, explainable planner (no LLM dependency, works offline):
given profile + university requirements + documents + current status it
produces

  * a complete checklist (fields, documents, SOP, review, submit, track),
  * exactly ONE next action for the student, in priority order,
  * a readiness percentage,
  * per-field filling guidance (label, help, format hint).

Hard rules baked in:
  * NEVER submits to a university portal automatically and never handles
    portal credentials/OTP/payment. The final step is always
    "review and submit yourself on the official portal", then the student
    marks it submitted with their confirmation id.
  * One blocking question at a time — never dump every missing item as a
    wall; the checklist shows everything, next_action shows the one step.
  * Every state is recoverable: FAILED always yields a retry next-action.
"""

from __future__ import annotations

from typing import Optional

from ..core.schemas import (
    ApplicationRecord,
    ChecklistItem,
    DocumentRecord,
    NextAction,
    StudentProfile,
    UniversityRequirements,
)
from ..core.statuses import ApplicationStatus
from .systems import compose_system, deadline_info, essay_check, resolve_system, system_summary

FIELD_GUIDANCE: dict[str, dict[str, str]] = {
    "full_name": {"label": "Full name", "help": "Exactly as printed on your passport / Class 10 certificate."},
    "email": {"label": "Email", "help": "The email you check daily — university decisions land here."},
    "phone": {"label": "Phone", "help": "With country code, e.g. +91 98XXXXXXXX."},
    "date_of_birth": {"label": "Date of birth", "help": "YYYY-MM-DD, exactly as on your ID."},
    "nationality": {"label": "Nationality", "help": "As on your passport, e.g. Indian."},
    "address": {"label": "Home address", "help": "Full postal address with PIN/ZIP code."},
    "highest_qualification": {"label": "Highest qualification", "help": "e.g. BCA (2027), Class 12, B.Tech."},
    "gpa": {"label": "GPA / percentage", "help": "Your latest overall GPA or percentage, as on your marksheet."},
}

DOC_GUIDANCE: dict[str, str] = {
    "transcript": "Official transcript / marksheet PDF from your school or university.",
    "tenth_marksheet": "Class 10 marksheet, clear scan or PDF.",
    "twelfth_marksheet": "Class 12 marksheet, clear scan or PDF.",
    "passport": "Passport bio page. No passport yet? Upload government ID and apply for a passport in parallel.",
    "id_proof": "Government photo ID (Aadhaar / passport / driving licence).",
    "sop": "Statement of Purpose — generate it with UniQ's SOP agent, then review it yourself.",
    "lor": "Letter of Recommendation from a teacher/employer who knows your work.",
    "test_ielts": "IELTS score report. Not taken yet? Book the test and upload the report when it arrives.",
    "transfer_certificate": "Transfer / migration certificate from your last institution.",
    "aps_certificate": "APS certificate verifying your Indian qualification - start 2-4 months early, Germany needs it before admission.",
    "cv": "Signed, dated CV with no gaps (month/year for every period).",
    "financial_proof": "Proof of funds for the visa stage (blocked account / GIC / bank statements) - after admission.",
}

DOC_LABELS: dict[str, str] = {
    "transcript": "Transcript", "passport": "Passport", "sop": "Statement of Purpose",
    "lor": "Letter of Recommendation", "test_ielts": "IELTS score report",
    "id_proof": "ID proof", "tenth_marksheet": "Class 10 marksheet",
    "twelfth_marksheet": "Class 12 marksheet",
    "transfer_certificate": "Transfer certificate",
    "aps_certificate": "APS certificate", "cv": "CV",
    "financial_proof": "Proof of funds",
}


def field_label(field: str) -> str:
    return FIELD_GUIDANCE.get(field, {}).get("label", field.replace("_", " ").title())


def doc_label(doc_type: str) -> str:
    return DOC_LABELS.get(doc_type, doc_type.replace("_", " ").title())


class ApplyingAgent:
    """Plans one application: checklist + next action + readiness."""

    def plan(
        self,
        record: ApplicationRecord,
        profile: StudentProfile,
        requirements: UniversityRequirements,
        documents: list[DocumentRecord],
    ) -> ApplicationRecord:
        lookup = profile.as_field_lookup()
        by_type = {d.doc_type: d for d in documents}
        items: list[ChecklistItem] = []

        # 1) Profile fields the portal will ask for.
        missing_fields: list[str] = []
        for f in requirements.application_fields:
            if f == "sop":
                continue
            done = lookup.get(f) not in (None, "")
            if not done:
                missing_fields.append(f)
            items.append(ChecklistItem(
                key=f"field:{f}", label=field_label(f), kind="field",
                state="done" if done else "todo",
                guidance=FIELD_GUIDANCE.get(f, {}).get("help"),
            ))

        # 2) Required documents (SOP linked from the SOP agent).
        missing_docs: list[str] = []
        for req in requirements.required_documents:
            doc = by_type.get(req.doc_type)
            if req.doc_type == "sop" and profile.sop_text:
                state, detail = "done", "Linked from your UniQ SOP"
            elif doc is not None and doc.status == "verified":
                state, detail = "done", "Verified"
            elif doc is not None and doc.status == "pending":
                state, detail = "waiting", "Uploaded — verification pending"
            elif doc is not None and doc.status == "rejected":
                state, detail = "blocked", "Rejected — please re-upload a clearer copy"
                missing_docs.append(req.doc_type)
            else:
                state, detail = "todo", None
                if req.mandatory:
                    missing_docs.append(req.doc_type)
            items.append(ChecklistItem(
                key=f"doc:{req.doc_type}", label=doc_label(req.doc_type),
                kind="sop" if req.doc_type == "sop" else "document",
                state=state, detail=detail,
                guidance=DOC_GUIDANCE.get(req.doc_type),
            ))

        # 2b) System-specific requirements (v2): every country/system asks
        # for different things - UCAS statement limits, uni-assist APS +
        # certified docs, Common App recommendations, visa-stage funds.
        system = compose_system(resolve_system((requirements.extras or {}).get("country")),
                                requirements.university_name)
        record.application_system = system_summary(system)
        record.deadline_info = deadline_info(
            system, requirements.deadline or record.deadline)
        known_docs = {r.doc_type for r in requirements.required_documents}
        for spec in system.documents:
            if spec.doc_type in known_docs or spec.doc_type == "sop":
                continue
            doc = by_type.get(spec.doc_type)
            if doc is not None and doc.status == "verified":
                state, detail = "done", "Verified"
            elif spec.stage == "visa":
                state = "blocked"
                detail = "Visa stage - after offer/admission, does not block applying."
            elif doc is not None and doc.status == "pending":
                state, detail = "waiting", "Uploaded - verification pending"
            else:
                state, detail = "todo", None
                if spec.mandatory:
                    missing_docs.append(spec.doc_type)
            items.append(ChecklistItem(
                key=f"sysdoc:{spec.doc_type}", label=spec.label, kind="document",
                state=state, detail=detail,
                guidance=f"{spec.label}: " + (spec.notes + " " if spec.notes else "")
                + f"Spec for {system.portal_name}: {'/'.join(spec.formats).upper()}, max {spec.max_mb:g} MB"
                + (f", max {spec.max_pages} pages." if spec.max_pages else "."),
            ))
        # Essay must fit THIS system's limit (UCAS chars vs Common App words).
        essay = essay_check(system, profile.sop_text)
        if profile.sop_text and not essay["ok"]:
            items.append(ChecklistItem(
                key="essay_limit", label=f"Fit your {system.essay_label.lower()} to {system.essay_limit}",
                kind="sop", state="blocked", detail="; ".join(essay["issues"]),
                guidance="; ".join(system.quirks) or None,
            ))
            if "sop" not in missing_docs:
                missing_docs.append("sop")

        # 3) Human review + submit-on-official-portal + track.
        submitted = record.status in {
            ApplicationStatus.SUBMITTED, ApplicationStatus.UNDER_REVIEW,
            ApplicationStatus.ADDITIONAL_DOCUMENTS_REQUESTED,
            ApplicationStatus.INTERVIEW_REQUESTED,
            ApplicationStatus.CONDITIONAL_OFFER, ApplicationStatus.OFFER_LETTER,
            ApplicationStatus.ACCEPTED, ApplicationStatus.REJECTED,
            ApplicationStatus.COMPLETED,
        }
        packet_ready = not missing_fields and not missing_docs
        items.append(ChecklistItem(
            key="review", label="Review your application packet", kind="review",
            state="done" if submitted else ("todo" if packet_ready else "blocked"),
            detail="Check every field and document before submitting." if packet_ready else "Unlocks when fields + documents are complete.",
        ))
        items.append(ChecklistItem(
            key="submit", label="Submit on the official university portal", kind="submit",
            state="done" if submitted else ("todo" if packet_ready else "blocked"),
            detail="You submit yourself — UniQ never submits or asks for portal passwords/OTP.",
            guidance=requirements.application_url,
        ))
        items.append(ChecklistItem(
            key="track", label="Track the university decision", kind="track",
            state="todo" if submitted else "blocked",
            detail=record.confirmation_id and f"Confirmation: {record.confirmation_id}" or None,
        ))

        done_count = sum(1 for i in items if i.state == "done")
        record.checklist = items
        record.readiness_percent = round(100 * done_count / len(items)) if items else 0
        record.deadline = requirements.deadline or record.deadline
        record.application_url = requirements.application_url or record.application_url
        record.missing_fields = missing_fields
        record.next_action = self._next_action(
            record, missing_fields, missing_docs, packet_ready, submitted, requirements, system
        )
        return record

    def _next_action(self, record, missing_fields, missing_docs, packet_ready, submitted, requirements, system=None) -> NextAction:
        if record.status == ApplicationStatus.FAILED:
            return NextAction(
                kind="retry", label="Retry — nothing is lost",
                detail=record.last_error or "Something interrupted the run. Your saved answers and documents are kept.",
            )
        if submitted:
            if record.status in {ApplicationStatus.ACCEPTED, ApplicationStatus.REJECTED, ApplicationStatus.COMPLETED}:
                return NextAction(kind="done", label="Application finished", blocking=False,
                                  detail=f"Final status: {record.status.value}.")
            return NextAction(kind="wait", label="Waiting for the university", blocking=False,
                              detail="Watch your email and this inbox for document/interview requests.")
        if missing_fields:
            first = missing_fields[0]
            return NextAction(
                kind="provide_fields",
                label=f"Add your {field_label(first).lower()}",
                detail=FIELD_GUIDANCE.get(first, {}).get("help")
                or f"{len(missing_fields)} detail(s) still needed.",
                fields=[first],  # one quick question at a time
            )
        if missing_docs:
            doc = missing_docs[0]
            kind = "write_sop" if doc == "sop" else "upload_document"
            spec = next((s for s in (system.documents if system else ())
                         if s.doc_type == doc), None)
            detail = DOC_GUIDANCE.get(doc)
            if spec is not None:
                detail = ((spec.notes + " ") if spec.notes else "") + \
                    f"For {system.portal_name}: {'/'.join(spec.formats).upper()}, max {spec.max_mb:g} MB" + \
                    (f", max {spec.max_pages} pages." if spec.max_pages else ".")
            if doc == "sop" and system is not None:
                detail = f"{system.essay_label} limit here: {system.essay_limit}. " + \
                    (" ".join(system.quirks))
            return NextAction(
                kind=kind,
                label=("Write your Statement of Purpose" if doc == "sop"
                       else f"Upload your {doc_label(doc).lower()}"),
                detail=detail,
                document=doc,
            )
        return NextAction(
            kind="review_and_submit",
            label="Packet ready — review and submit on the official portal",
            detail="Everything is prepared. Open the official portal, paste/upload from your packet, submit yourself, then mark it submitted here with the confirmation id.",
            url=requirements.application_url,
        )
