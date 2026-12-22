"""Stage contract + the canonical 19-stage pipeline order.

A stage is a pure ``run(ctx) -> StageResult`` unit. It must NEVER raise --
the engine wraps every call in :func:`safe_run`, and a crash becomes a failed
StageResult that fails safe to REVIEW_REQUIRED (never SUSPICIOUS: missing
tooling is a gap, not fraud).

Stages communicate only through the shared :class:`DocumentContext` data bus
(the deterministic data path); they never call each other or the network
directly (issuer/QR network work lives behind adapters in later loops).
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Tuple

from ...core.evidence import DocumentContext, StageResult

# The canonical pipeline (spec order). The engine executes the implemented
# subset in this exact order; the remainder is recorded as not-implemented
# (transparent, never silently skipped).
CANONICAL_STAGE_ORDER: Tuple[str, ...] = (
    "upload",                   # 1  intake + upload policy (API layer)
    "file_inspection",          # 2  magic bytes / size / structure / hash
    "identification",           # 3  declared vs detected document type
    "ocr",                      # 4  text extraction (native PDF -> raster OCR)
    "field_extraction",         # 5  per-field parsing (deterministic)
    "internal_consistency",     # 6  in-document arithmetic/date logic
    "cross_document_identity",  # 7  name/DOB/ID matching across documents
    "academic_logic",           # 8  totals, GPA/percentage, timelines
    "visual_forensics",         # 9  ELA / splicing / font anomalies
    "metadata_analysis",        # 10 EXIF / XMP / PDF producer
    "qr_barcode",               # 11 QR + barcode decode, SSRF-safe link check
    "digital_signature",        # 12 embedded/attached signature detection
    "synthetic_content_risk",   # 13 AI-generated / templated heuristics
    "issuer_verification",      # 14 authority adapters (DigiLocker, IELTS, ...)
    "evidence_fusion",          # 15 dedupe + merge + weight evidence
    "risk_scoring",             # 16 explainable factor score
    "decision",                 # 17 five-state decision with overrides
    "packaging",                # 18 verification package assembly
    "apply_handoff",            # 19 Applying Agent document-store writer
)


class Stage(ABC):
    """Base class for all pipeline stages."""

    name: str = "stage"

    @abstractmethod
    def run(self, ctx: DocumentContext) -> StageResult:
        """Execute the stage. Must not raise; return a failed result instead."""


def safe_run(stage: Stage, ctx: DocumentContext) -> StageResult:
    """Run ``stage`` with crash containment + wall-clock timing."""
    started = time.perf_counter()
    try:
        result = stage.run(ctx)
    except Exception as exc:  # noqa: BLE001 -- containment is the whole point
        result = StageResult(
            stage=stage.name,
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
        )
    result.duration_ms = int((time.perf_counter() - started) * 1000)
    return result
