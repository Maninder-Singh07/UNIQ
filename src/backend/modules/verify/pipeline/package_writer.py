"""Stage 19 -- the Applying Agent handoff (verify-owned writer).

FIXES THE BROKEN INTEGRATION: apply's ``LiveDocVerificationService``
(modules/apply/integrations/live.py -- a file this rebuild must NOT edit)
reads ``modules/apply/storage/data/documents/{student_id}.json``, but nothing
ever wrote it, so even a VERIFIED report never unblocked the Apply gate.

This writer is verify-owned and additive: it writes the file apply already
knows how to read, using exactly the record shape apply honours. apply's
reader honours ``verdict`` first, then ``status``; we set BOTH to the same
value so either path resolves identically. The five-state vocabulary rides
along under ``verification_state`` (apply ignores it; the frontend and
reviewers consume it). No apply-module file is touched.

Mapping (core/states.APPLY_STATUS_MAP):
    VERIFIED/ACCEPTABLE -> status "verified"  (gate OPENS)
    REVIEW_REQUIRED     -> "pending"          (gate blocked, human review)
    SUSPICIOUS          -> "rejected"         (gate blocked)
    UNSUPPORTED         -> "pending"          (gate blocked, capability gap)
"""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional

from ....core.security import id_file_path
from ..core.decision import DocumentDecision
from ..core.states import APPLY_STATUS_MAP, VerificationState
from ..core.trace import get_logger, new_trace_id

logger = get_logger("package_writer")

# modules/verify/pipeline/package_writer.py -> modules/apply/storage/data
_APPLY_MODULE_DIR = os.path.normpath(
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "..",
        "apply",
    )
)
_DOCS_DIR = os.path.join(_APPLY_MODULE_DIR, "storage", "data", "documents")

# One writer process-wide; the JSON store is read-modify-write.
_LOCK = threading.RLock()


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _safe_id(student_id: str) -> str:
    """Log-safe student id: never log more than the shape of the id."""
    return student_id[:3] + "***" if student_id else "***"


def write_apply_documents(
    student_id: str,
    university_id: str,
    documents: List[Dict[str, Any]],
    decisions: Dict[str, DocumentDecision],
    trace_id: Optional[str] = None,
    docs_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Persist verification results where the Applying Agent reads them.

    ``documents`` are the engine's per-document reports; ``decisions`` maps
    doc_type -> DocumentDecision. Existing records for OTHER doc types are
    preserved (merge by doc_type), so re-running verification for one
    document never wipes the rest.
    """
    trace = trace_id or new_trace_id()
    target_dir = docs_dir or _DOCS_DIR

    records: Dict[str, Dict[str, Any]] = {}
    with _LOCK:
        os.makedirs(target_dir, exist_ok=True)
        _safe = id_file_path(target_dir, student_id)
        if _safe is None:
            return {"written": False, "error": "invalid student_id",
                    "trace_id": trace}
        path = str(_safe)

        # Merge with whatever exists (list-of-records shape apply reads).
        try:
            with open(path, "r", encoding="utf-8") as fh:
                existing = json.load(fh)
            if isinstance(existing, list):
                for record in existing:
                    if isinstance(record, dict) and record.get("doc_type"):
                        records[str(record["doc_type"])] = record
        except (OSError, ValueError):
            pass  # absent/corrupt -> start fresh

        for report in documents:
            doc_type = str(report.get("doc_type", ""))
            if not doc_type:
                continue
            decision = decisions.get(doc_type)
            if decision is None:
                continue
            apply_status = APPLY_STATUS_MAP[decision.state]
            records[doc_type] = {
                # Fields apply's LiveDocVerificationService reads:
                "doc_type": doc_type,
                "filename": report.get("filename"),
                "verdict": decision.v1_verdict,      # honoured first
                "status": apply_status,               # honoured second
                # "uploaded" means the file reached us and is awaiting a
                # final verdict: True for everything except SUSPICIOUS
                # (rejected), so REVIEW_REQUIRED/UNSUPPORTED map to "pending"
                # in apply's vocabulary rather than "missing".
                "uploaded": decision.state
                is not VerificationState.SUSPICIOUS,
                "notes": "; ".join(decision.reasons[:3]) or None,
                # Verify-owned extras (ignored by apply, consumed by UI):
                "verification_state": decision.state.value,
                "risk_score": decision.risk_score,
                "verified_by": "DocumentVerificationAgent"
                if apply_status == "verified"
                else None,
                "university_id": university_id,
                "trace_id": trace,
                "updated_at": _now_iso(),
            }

        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(list(records.values()), fh, indent=2, default=str)
        except OSError as exc:
            logger.error(
                "apply package write failed student=%s err=%s",
                _safe_id(student_id),
                exc,
            )
            return {"written": False, "error": str(exc), "trace_id": trace}

    logger.info(
        "apply package written student=%s docs=%d",
        _safe_id(student_id),
        len(records),
    )
    return {
        "written": True,
        "path": path,
        "documents": len(records),
        "trace_id": trace,
        "gate_opens": (
            bool(decisions)
            and all(
                APPLY_STATUS_MAP.get(d.state) == "verified"
                for d in decisions.values()
            )
        ),
    }


def read_apply_documents(
    student_id: str, docs_dir: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Read back what apply will see (verification-package transparency)."""
    target_dir = docs_dir or _DOCS_DIR
    try:
        _safe = id_file_path(target_dir, student_id)
        if _safe is None:
            return []
        with open(_safe, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
        if isinstance(data, dict):
            return [dict(v, doc_type=k) for k, v in data.items()]
    except (OSError, ValueError):
        pass
    return []