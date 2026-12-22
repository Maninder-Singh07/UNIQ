"""
Runs the full verification pipeline for an entire admission application:
one student, one target university, and however many required documents
they uploaded. Each document is pushed through 5 steps; the application's
overall verdict is the weakest-link result across all of its documents.

Embedded-module note: ``run_application_pipeline`` now accepts an optional
``applicant_record``. The host platform already knows the student (name,
grades, scores, course) and passes it straight in, so the application-form
cross-check compares documents against the LIVE profile -- the student is
never re-asked. When omitted (demos / no profile yet) it falls back to the
bundled mock ``applications_db.json`` keyed by ``student_id``, preserving the
original standalone behaviour.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from .tamper_check import check_tampering
from .qr_check import check_qr
from .ocr_extract import extract_text
from .llm_crosscheck import crosscheck
from .national_registry import verify_with_registry
from ..services.university_catalogue import (
    GENERIC_REGISTRY_KEY,
    GENERIC_REGISTRY_NAME,
    resolve_university,
)

BASE_DIR = os.path.dirname(os.path.dirname(__file__))
UNIVERSITIES_PATH = os.path.join(BASE_DIR, "mock_data", "universities.json")
DOCUMENT_TYPES_PATH = os.path.join(BASE_DIR, "mock_data", "document_types.json")
APPLICATIONS_DB_PATH = os.path.join(BASE_DIR, "mock_data", "applications_db.json")

# Weighted contribution of each step toward a single document's trust score.
WEIGHTS = {
    "tamper_check": 25,
    "qr_check": 15,
    "form_crosscheck": 35,
    "national_registry_check": 25,
}


def _load_json(path: str) -> Dict[str, Any]:
    with open(path, "r") as f:
        return json.load(f)


def _verdict_from_score(score: int) -> tuple[str, str]:
    if score >= 80:
        return "VERIFIED", "Verified"
    if score >= 50:
        return "FLAGGED", "Flagged for Manual Review"
    return "REJECTED", "Rejected - High Fraud Risk"


def _run_single_document(student_id: str, university_id: str, doc_type: str, file_path: str,
                          applicant_record: Dict[str, Any], doc_meta: Dict[str, Any],
                          registry_key: str) -> Dict[str, Any]:
    steps: List[Dict[str, Any]] = []
    t_start = time.time()

    def _guard(step_name, fn):
        """One broken step must never 500 the whole verification."""
        t = time.time()
        try:
            out = fn()
        except Exception as e:
            out = {"step": step_name, "suspicious": False, "inconclusive": True,
                   "flags": [f"{step_name} could not run ({e}); skipped, not penalised."]}
            if step_name == "ocr_extract":
                out.update({"raw_text": "", "char_count": 0, "extracted_fields": {}})
        out["duration_ms"] = int((time.time() - t) * 1000)
        steps.append(out)
        return out

    s3 = _guard("ocr_extract", lambda: extract_text(file_path))
    s1 = _guard("tamper_check", lambda: check_tampering(file_path, ocr_text=s3.get("raw_text", "")))
    s2 = _guard("qr_check", lambda: check_qr(file_path))
    s4 = _guard("form_crosscheck", lambda: crosscheck(
        applicant_record, doc_meta["fields"], s3.get("raw_text", ""), doc_meta["label"]))
    s5 = _guard("national_registry_check", lambda: verify_with_registry(
        registry_key, student_id, doc_type, file_path))

    penalty = 0
    if s1.get("suspicious"):
        penalty += WEIGHTS["tamper_check"]
    if s2.get("suspicious"):
        penalty += WEIGHTS["qr_check"]
    if s4.get("suspicious"):
        penalty += WEIGHTS["form_crosscheck"]
    elif s4.get("inconclusive"):
        penalty += 25  # unreadable doc -> manual review, never auto-reject
    if s5.get("suspicious"):
        penalty += WEIGHTS["national_registry_check"]

    trust_score = max(0, 100 - penalty)
    # Honesty cap: without a trusted QR or live registry confirmation this is
    # "checks passed", not source-verified - never claim a perfect 100.
    if not s2.get("qr_trusted_domain") and s5.get("registry_status") in ("not_connected", "no_record", None) and not s5.get("govt_marked_verified"):
        trust_score = min(trust_score, 90)
    verdict, verdict_label = _verdict_from_score(trust_score)

    all_flags = []
    student_alerts = []
    for s in steps:
        all_flags.extend(f"[{s['step']}] {f}" for f in s.get("flags", []))

    if s1.get("suspicious"):
        student_alerts.append(f"{doc_meta['label']}: signs of digital editing detected.")
    if s2.get("suspicious"):
        student_alerts.append(f"{doc_meta['label']}: QR code missing or points to an unverified source.")
    if s4.get("student_alert"):
        student_alerts.append(s4["student_alert"])
    if s5.get("suspicious"):
        student_alerts.append(f"{doc_meta['label']}: could not be confirmed with official records.")

    evidence = {
        "extracted_fields": s3.get("extracted_fields", {}),
        "ocr_method": s3.get("method"),
        "ocr_confidence": s3.get("ocr_confidence"),
        "field_scores": s4.get("field_scores", {}),
        "qr_found": s2.get("qr_found", False),
        "qr_payloads": s2.get("payloads", []),
        "file_sha256": s5.get("uploaded_file_sha256"),
    }
    next_actions = []
    if s4.get("inconclusive"):
        next_actions.append("Re-upload a clear, straight, full-page scan or photo (all corners visible, no glare).")
    if s4.get("mismatched_fields"):
        next_actions.append("Check the mismatched fields against your application form; correct whichever side is wrong.")
    if not s2.get("qr_found"):
        next_actions.append("If available, upload the DigiLocker-issued copy - its QR/Document ID verifies at source.")
    if verdict == "VERIFIED":
        next_actions.append("No action needed for this document.")

    return {
        "evidence": evidence,
        "next_actions": next_actions,
        "doc_type": doc_type,
        "doc_label": doc_meta["label"],
        "trust_score": trust_score,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "steps": steps,
        "flags": all_flags,
        "student_alerts": student_alerts,
        "duration_ms": int((time.time() - t_start) * 1000),
    }


def run_application_pipeline(student_id: str, university_id: str,
                              uploaded_documents: List[Dict[str, str]],
                              applicant_record: Optional[Dict[str, Any]] = None,
                              required_documents: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    uploaded_documents: [{"doc_type": "tenth_marksheet", "file_path": "/tmp/xyz.jpg"}, ...]
    applicant_record: the student's live profile from the host platform. When
        None, falls back to the bundled demo record keyed by ``student_id``.
    """
    universities = _load_json(UNIVERSITIES_PATH)
    document_types = _load_json(DOCUMENT_TYPES_PATH)

    university = universities.get(university_id)
    if not university:
        # Not in the bundled catalogue. The frontend synthesizes
        # "generic-<key>" ids for real universities outside the demo
        # catalogue (see VerifyFlow), so resolve those instead of 404-ing.
        university = resolve_university(university_id)
    if not university:
        raise ValueError(f"Unknown university_id '{university_id}'")

    if applicant_record is None:
        applications = _load_json(APPLICATIONS_DB_PATH)
        applicant_record = applications.get(student_id, {})

    registry_key = university["registry"]
    # University-specific profile (country/system/degree) wins over the
    # catalogue/generic list, so "missing" means missing for THIS
    # university's applying pattern - and a Bachelor's applicant is never
    # blocked on a bachelor transcript they cannot have.
    required = set(required_documents) if required_documents else set(university["required_documents"])
    submitted_types = {d["doc_type"] for d in uploaded_documents}

    t_start = time.time()
    document_results = []
    for doc in uploaded_documents:
        doc_type = doc["doc_type"]
        doc_meta = document_types.get(doc_type, {"label": doc_type, "fields": ["name"]})
        result = _run_single_document(
            student_id, university_id, doc_type, doc["file_path"],
            applicant_record, doc_meta, registry_key,
        )
        document_results.append(result)

    missing = sorted(required - submitted_types)
    missing_labels = [document_types.get(m, {}).get("label", m) for m in missing]

    if document_results:
        overall_trust_score = min(d["trust_score"] for d in document_results)
    else:
        overall_trust_score = 0

    if missing:
        overall_verdict = "INCOMPLETE"
        overall_verdict_label = f"Incomplete Application - {len(missing)} Document(s) Missing"
    else:
        overall_verdict, overall_verdict_label = _verdict_from_score(overall_trust_score)

    all_student_alerts = []
    for d in document_results:
        all_student_alerts.extend(d["student_alerts"])
    if missing_labels:
        all_student_alerts.append(f"Missing required document(s): {', '.join(missing_labels)}.")

    return {
        "student_id": student_id,
        "university_id": university_id,
        "university_name": university["name"],
        "university_country": university["country"],
        "registry_name": (
            GENERIC_REGISTRY_NAME
            if registry_key == GENERIC_REGISTRY_KEY
            else registry_key
        ),
        "overall_trust_score": overall_trust_score,
        "overall_verdict": overall_verdict,
        "overall_verdict_label": overall_verdict_label,
        "missing_documents": missing_labels,
        "documents": document_results,
        "student_alerts": all_student_alerts,
        "total_duration_ms": int((time.time() - t_start) * 1000),
    }
