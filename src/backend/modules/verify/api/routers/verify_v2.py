"""V2 verification API -- the evidence-based pipeline's HTTP surface.

Mounted alongside (never replacing) the v1 router at ``/api/v1/verify/v2/*``
by the module's own ``api/routers/__init__.py`` -- a verify-module-owned
file, so no host file changes. The v1 endpoints stay byte-identical for the
current frontend until the UI migrates.

Endpoints:
    GET  /v2/health            pipeline + GLM + adapter status
    POST /v2/verify            multipart upload -> full verification package
    POST /v2/application-package
                               JSON-body variant for programmatic callers
                               (file_paths + applicant_record, no upload) --
                               the stable contract the Applying Agent and
                               reviewers consume.

The mutating endpoints are sync (thread pool) -- the pipeline does blocking
file/CPU work (OCR, forensics, hashing) and must not stall the event loop.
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
    UploadTypeMismatch, require_api_key, require_valid_id, safe_join,
    save_upload_capped,
)

from ...config.glm_client import GLMClient
from ...core.evidence import DocumentContext
from ...core.trace import get_logger, new_trace_id
from ...issuers import adapter_inventory
from ...pipeline.engine import VerificationEngine
from ...pipeline.stages.inspect_file import ALLOWED_EXTENSIONS
from ...services.university_catalogue import resolve_university
from ..errors import BadRequestError, NotFoundError

logger = get_logger("api.v2")

router = APIRouter(tags=["Document Readiness Check v2"])


def _load_university(university_id: str) -> Dict[str, Any]:
    """Resolve one university record: the bundled catalogue first, then the
    frontend-synthesized ``generic-<key>`` ids (VerifyFlow creates these for
    real universities outside the demo catalogue). Unknown ids resolve
    empty so ``_run`` keeps raising its 404."""
    return resolve_university(university_id) or {}


def _build_contexts(
    student_id: str,
    university_id: str,
    university: Dict[str, Any],
    doc_specs: List[Dict[str, str]],
    applicant_record: Dict[str, Any],
    trace_id: str,
) -> List[DocumentContext]:
    """Build per-document contexts; the record carries registry + university."""
    record = dict(applicant_record or {})
    record["registry"] = university.get("registry", "generic")
    record["university"] = university
    return [
        DocumentContext(
            doc_id=f"{trace_id}-{index}",
            student_id=student_id,
            university_id=university_id,
            declared_type=str(spec["doc_type"]),
            file_path=spec["file_path"],
            filename=os.path.basename(spec["file_path"]),
            trace_id=trace_id,
            applicant_record=record,
        )
        for index, spec in enumerate(doc_specs)
    ]


def _run(
    student_id: str,
    university_id: str,
    doc_specs: List[Dict[str, str]],
    applicant_record: Optional[Dict[str, Any]],
    trace_id: str,
) -> Dict[str, Any]:
    university = _load_university(university_id)
    if not university:
        raise NotFoundError(f"Unknown university_id '{university_id}'.")

    contexts = _build_contexts(
        student_id, university_id, university, doc_specs,
        applicant_record or {}, trace_id,
    )
    engine = VerificationEngine(write_apply=True)
    package = engine.run_application(
        contexts,
        required_types=list(university.get("required_documents", [])),
        trace_id=trace_id,
    )
    # Raw engine debug data stays off the wire (evidence is already in the
    # package; debug noise does not belong on the HTTP surface).
    package.pop("_engine_debug", None)
    return package


def _ocr_backend() -> str:
    try:
        from ...pipeline.stages.ocr import tesseract_available

        return "tesseract" if tesseract_available() else "unavailable"
    except Exception:
        return "unknown"


@router.get("/v2/health", summary="V2 pipeline health + capability status")
def health_v2() -> Dict[str, Any]:
    glm = GLMClient()
    return {
        "status": "ok",
        "pipeline": "v2",
        "glm_enabled": glm.enabled,
        "ocr_backend": _ocr_backend(),
        "issuer_adapters": adapter_inventory(),
        "deterministic_first": True,
    }


@router.post(
    "/v2/verify",
    dependencies=[Depends(require_document_sop_gate)],
    summary="Run the evidence pipeline over uploaded documents (v2)",
)
def verify_application_v2(
    _auth: None = Depends(require_api_key),
    student_id: str = Form(...),
    university_id: str = Form(...),
    doc_types: List[str] = Form(...),
    files: List[UploadFile] = File(...),
    applicant_record: Optional[str] = Form(None),
) -> Dict[str, Any]:
    if len(doc_types) != len(files):
        raise BadRequestError(
            "doc_types and files must be the same length and order."
        )
    if not files:
        raise BadRequestError("No documents were uploaded.")
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=413, detail=f"Too many files (max {MAX_UPLOAD_FILES}).")
    if len(set(doc_types)) != len(doc_types):
        raise BadRequestError("Duplicate doc_type in one submission is not allowed.")
    require_valid_id(student_id)

    record: Optional[Dict[str, Any]] = None
    if applicant_record:
        try:
            parsed = json.loads(applicant_record)
            if isinstance(parsed, dict):
                record = parsed
        except (ValueError, TypeError):
            record = None  # malformed -> deterministic pipeline proceeds

    trace_id = new_trace_id()
    doc_specs: List[Dict[str, str]] = []
    tmp_paths: List[str] = []
    total_bytes = 0
    try:
        for doc_type, upload in zip(doc_types, files):
            ext = os.path.splitext(upload.filename or "")[1].lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise BadRequestError(
                    f"Unsupported file type '{ext}' for '{upload.filename}'."
                )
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
            doc_specs.append({"doc_type": doc_type, "file_path": tmp_paths[-1]})
        try:
            package = _run(student_id, university_id, doc_specs, record, trace_id)
        except ValueError as exc:
            raise NotFoundError(str(exc))
    finally:
        for path in tmp_paths:
            try:
                os.remove(path)
            except OSError:
                pass

    logger.info(
        "v2 verify complete trace=%s student=%s docs=%d state=%s",
        trace_id,
        (student_id[:3] + "***") if student_id else "***",
        len(doc_specs),
        package.get("verification_state"),
    )
    return package


def _upload_root() -> str:
    """Server-owned upload directory; the ONLY place file_path may point."""
    default = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))))))),
        "storage", "uploads",
    )
    return os.getenv("UNIQ_UPLOAD_DIR", default)


@router.post(
    "/v2/application-package",
    dependencies=[Depends(require_document_sop_gate)],
    summary="Verify already-uploaded files and return the verification package",
)
def application_package_v2(
    payload: Dict[str, Any],
    _auth: None = Depends(require_api_key),
) -> Dict[str, Any]:
    """Stable contract: {student_id, university_id, documents:[{doc_type,
    file_path}], applicant_record?} -> verification package."""
    student_id = str(payload.get("student_id") or "").strip()
    university_id = str(payload.get("university_id") or "").strip()
    doc_specs = payload.get("documents") or []

    if not student_id or not university_id:
        raise BadRequestError("student_id and university_id are required.")
    require_valid_id(student_id)
    if not isinstance(doc_specs, list) or not doc_specs:
        raise BadRequestError(
            "documents must be a non-empty list of {doc_type, file_path}."
        )
    if len(doc_specs) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=413, detail=f"Too many documents (max {MAX_UPLOAD_FILES}).")

    normalized: List[Dict[str, str]] = []
    seen_types = set()
    for spec in doc_specs:
        if not isinstance(spec, dict):
            raise BadRequestError("Each document entry must be an object.")
        doc_type = str(spec.get("doc_type") or "").strip()
        file_path = str(spec.get("file_path") or "").strip()
        if not doc_type or not file_path:
            raise BadRequestError(
                "Each document needs both doc_type and file_path."
            )
        if doc_type in seen_types:
            raise BadRequestError(f"Duplicate doc_type '{doc_type}' is not allowed.")
        seen_types.add(doc_type)
        # Arbitrary local-file read guard: file_path must resolve INSIDE
        # the server-owned upload directory. Absolute paths elsewhere,
        # ".." traversal and symlinks escaping the root are rejected
        # without revealing whether the target exists.
        try:
            resolved = safe_join(_upload_root(), file_path) \
                if not os.path.isabs(file_path) else safe_join(
                    _upload_root(),
                    os.path.relpath(file_path, _upload_root()))
        except ValueError:
            raise BadRequestError("file_path is outside the upload directory.")
        if not resolved.is_file():
            raise BadRequestError("file_path not found in upload directory.")
        normalized.append({"doc_type": doc_type, "file_path": str(resolved)})

    record = payload.get("applicant_record")
    if record is not None and not isinstance(record, dict):
        raise BadRequestError("applicant_record must be an object.")

    trace_id = new_trace_id()
    try:
        return _run(student_id, university_id, normalized, record, trace_id)
    except ValueError as exc:
        raise NotFoundError(str(exc))