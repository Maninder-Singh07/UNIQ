"""
Document Verification endpoints (embedded module).

This router is mounted by the host FastAPI app under the prefix
``/api/v1/verify`` (see ``src/backend/api/routes.py``). The route paths below
are therefore RELATIVE and resolve to:

    GET  /health         -> /api/v1/verify/health
    GET  /universities   -> /api/v1/verify/universities
    GET  /applications   -> /api/v1/verify/applications
    POST /verify         -> /api/v1/verify/verify   (multipart document upload)

There is deliberately NO static frontend mount and NO CORSMiddleware here: the
browser reaches these routes same-origin through the Next.js ``/api`` proxy, the
host app owns CORS, and the UI is rendered by extending the host frontend. Only
the verification logic was ported from the standalone app.

Student data flow: ``POST /verify`` accepts an optional ``applicant_record``
JSON form field carrying the student's live profile (name, grades, scores,
course) from the University Agent. When present it is used verbatim for the
application-form cross-check, so the student is never re-asked. When absent the
pipeline falls back to its bundled demo record (preserving standalone demos).

The mutating ``/verify`` endpoint is sync (not async) so FastAPI runs it in a
thread pool -- the pipeline does blocking file/CPU work (OCR, image forensics)
and must not stall the event loop.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from .....core.beta_gate import require_document_sop_gate
from .....core.security import (
    MAX_TOTAL_UPLOAD_BYTES, MAX_UPLOAD_FILES, UploadTooLarge,
    UploadTypeMismatch, require_api_key, require_valid_id,
    save_upload_capped,
)

from ...config.settings import Settings, get_settings
from ...pipeline.orchestrator import run_application_pipeline
from ...services.requirements import requirements_for, requirements_for_university_key
from ..errors import BadRequestError, NotFoundError

# V2 evidence pipeline router, mounted as a child of this (v1) router so the
# host's routes.py import keeps working untouched. Relative v2 paths resolve
# to /api/v1/verify/v2/{health,verify,application-package}. All v1 endpoints
# above stay byte-identical for the existing frontend.
from .verify_v2 import router as verify_v2_router

router = APIRouter(tags=["Document Readiness Check"])
router.include_router(verify_v2_router)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MOCK_DATA_DIR = os.path.join(BASE_DIR, "mock_data")

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf", ".webp", ".bmp", ".tiff"}


def _load_json(name: str) -> Any:
    with open(os.path.join(MOCK_DATA_DIR, name), "r") as f:
        return json.load(f)


# ── Health ───────────────────────────────────────────────────────────────────


@router.get("/health", summary="Verification service health check")
def health() -> Dict[str, Any]:
    # Resolve through the cached accessor so the repo-root .env is loaded and
    # the reported flag reflects what the cross-check will actually do.
    settings: Settings = get_settings()
    return {
        "status": "ok",
        "ai_enabled": settings.ai_enabled,
        "environment": settings.environment,
    }


# ── Catalogues (drive the dynamic UI) ───────────────────────────────────────


@router.get("/universities", summary="List universities + required-document checklists")
def list_universities() -> List[Dict[str, Any]]:
    """Each university plus its required-document checklist, for the frontend to
    render once the student picks a target university."""
    universities = _load_json("universities.json")
    document_types = _load_json("document_types.json")
    registries = _load_json("national_registries.json")

    out = []
    for uid, u in universities.items():
        registry_meta = registries.get(u["registry"], {})
        out.append({
            "id": uid,
            "name": u["name"],
            "country": u["country"],
            "location": u["location"],
            "registry_name": registry_meta.get("display_name", u["registry"]),
            "required_documents": [
                {"doc_type": dt, "label": document_types.get(dt, {}).get("label", dt)}
                for dt in u["required_documents"]
            ],
        })
    return out


@router.get("/requirements", summary="Documents this university will ask for")
def university_requirements(
    key: str = "",
    country: str = "",
    degree_level: str = "",
    course_category: str = "",
    course_name: str = "",
    home_country: str = "",
) -> Dict[str, Any]:
    """University-specific document checklist from its applying pattern.

    Pass the Discovery ``key`` (name|||degree|||course) for an exact
    university, or country + degree_level directly. Verify shows ONLY
    these documents, so applying is smooth with docs already verified.
    """
    if key:
        profile = requirements_for_university_key(key, home_country)
        if profile:
            return profile
    if not country:
        raise BadRequestError("Pass a university key, or country + degree_level.")
    return requirements_for(country, degree_level, course_category,
                            course_name, home_country)


@router.get("/applications", summary="List demo applicants (beta gated)", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def list_applications() -> List[Dict[str, Any]]:
    """Demo applicant picker. Used only when the host has no live student profile
    to hand over; the normal platform flow passes applicant_record to /verify
    directly and never needs this."""
    data = _load_json("applications_db.json")
    return [
        {
            "student_id": sid,
            "name": rec["name"],
            "university_id": rec["university_id"],
            "course_applied": rec["course_applied"],
        }
        for sid, rec in data.items()
    ]


# ── Verify (multipart) ───────────────────────────────────────────────────────


@router.post("/verify", summary="Document readiness check over uploaded documents (beta gated)", dependencies=[Depends(require_document_sop_gate)])
def verify_application(
    _auth: None = Depends(require_api_key),
    student_id: str = Form(...),
    university_id: str = Form(...),
    doc_types: List[str] = Form(...),
    files: List[UploadFile] = File(...),
    applicant_record: Optional[str] = Form(None),
    country: str = Form(""),
    degree_level: str = Form(""),
    course_category: str = Form(""),
    home_country: str = Form(""),
) -> Dict[str, Any]:
    if len(doc_types) != len(files):
        raise BadRequestError("doc_types and files must be the same length and order.")
    if not files:
        raise BadRequestError("No documents were uploaded.")
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=413, detail=f"Too many files (max {MAX_UPLOAD_FILES}).")
    if len(set(doc_types)) != len(doc_types):
        raise BadRequestError("Duplicate doc_type in one submission is not allowed.")
    require_valid_id(student_id)

    # The host platform hands over the student's live profile as a JSON string so
    # the cross-check compares documents against real data, not the demo record.
    record: Optional[Dict[str, Any]] = None
    if applicant_record:
        try:
            parsed = json.loads(applicant_record)
        except (ValueError, TypeError):
            raise BadRequestError("applicant_record must be valid JSON.")
        if not isinstance(parsed, dict):
            raise BadRequestError("applicant_record must be a JSON object.")
        record = parsed

    tmp_paths = []
    uploaded_documents = []
    total_bytes = 0
    try:
        for doc_type, upload in zip(doc_types, files):
            ext = os.path.splitext(upload.filename or "")[1].lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise BadRequestError(f"Unsupported file type '{ext}' for '{upload.filename}'.")
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
            tmp.close()
            tmp_paths.append(tmp.name)
            try:
                total_bytes += save_upload_capped(upload.file, tmp.name, ext)
            except UploadTooLarge as exc:
                raise HTTPException(status_code=413, detail=str(exc))
            except UploadTypeMismatch as exc:
                raise BadRequestError(str(exc))
            if total_bytes > MAX_TOTAL_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="Total upload size exceeded.")
            uploaded_documents.append({"doc_type": doc_type, "file_path": tmp_paths[-1]})

        # Mandatory docs for THIS university's pattern drive the verdict;
        # optional docs never block VERIFIED.
        required_docs = None
        if country:
            profile = requirements_for(country, degree_level, course_category,
                                       "", home_country)
            required_docs = [d["doc_type"] for d in profile["required_documents"]]
        try:
            result = run_application_pipeline(
                student_id, university_id, uploaded_documents,
                applicant_record=record, required_documents=required_docs,
            )
        except ValueError as e:
            # Unknown university_id from the catalogue lookup.
            raise NotFoundError(str(e))
    finally:
        for p in tmp_paths:
            try:
                os.remove(p)
            except OSError:
                pass

    return result
