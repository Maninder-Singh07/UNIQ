"""Stage 2 -- file inspection (deterministic, stdlib-only core).

Verifies the uploaded artifact is what it claims to be BEFORE any expensive
processing: extension policy, size policy, magic-byte sniffing, structural
sanity, and content hashing. Optional deepening (PDF page count, image
dimensions) engages only when pypdf / Pillow are installed and degrades to an
advisory flag otherwise -- never a crash, never a fraud verdict from missing
tooling. This fixes the v1 defect where lazy imports still crashed at call
time when the libraries were absent.
"""

from __future__ import annotations

import hashlib
import os
from typing import Optional, Tuple

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from ...core.states import VerificationState
from .base import Stage

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf", ".webp", ".bmp", ".tiff"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"}
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # aligned with host MAX_REQUEST_SIZE
_SNIFF_SIZE = 32

# (prefix, format, mime) signatures for supported formats.
_SIGNATURES: Tuple[Tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpeg", "image/jpeg"),
    (b"%PDF-", "pdf", "application/pdf"),
    (b"BM", "bmp", "image/bmp"),
)


# Exact extension -> expected binary format. A file whose magic bytes
# disagree with its extension (e.g. JPEG bytes named .png) is a mismatch
# worth a moderate signal -- the family-level check (image vs pdf) is too
# coarse to catch a re-named screenshot.
EXT_FORMAT = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".pdf": "pdf",
    ".webp": "webp",
    ".bmp": "bmp",
    ".tiff": "tiff",
}


def sniff_format(head: bytes) -> Optional[Tuple[str, str]]:
    """Return ``(format, mime)`` from magic bytes, or None when unknown.

    WEBP (RIFF....WEBP) and TIFF (II/MM byte-order marks) need offset checks
    beyond a simple prefix.
    """
    for prefix, fmt, mime in _SIGNATURES:
        if head.startswith(prefix):
            return fmt, mime
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "image/webp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff", "image/tiff"
    return None


def sha256_file(path: str) -> str:
    """Content hash used for duplicate detection and package fingerprints."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8192), b""):
            digest.update(chunk)
    return digest.hexdigest()


class FileInspectionStage(Stage):
    """Policy + structural checks on the raw uploaded artifact."""

    name = "file_inspection"

    def __init__(self, max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES) -> None:
        self.max_upload_bytes = max_upload_bytes

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        path = ctx.file_path
        filename = ctx.filename or os.path.basename(path)
        ext = os.path.splitext(filename)[1].lower()

        # ── extension policy ────────────────────────────────────────────
        if ext not in ALLOWED_EXTENSIONS:
            result.flags.append(
                f"Extension '{ext or '(none)'}' is not in the supported set."
            )
            result.state_hint = VerificationState.UNSUPPORTED
            result.evidence.append(
                EvidenceItem(
                    kind="unsupported_extension",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail=f"File extension '{ext}' is outside the supported catalogue.",
                    payload={"extension": ext},
                )
            )
            return result

        # ── readability / size / magic bytes ────────────────────────────
        try:
            ctx.file_size = os.path.getsize(path)
            with open(path, "rb") as fh:
                head = fh.read(_SNIFF_SIZE)
        except OSError as exc:
            result.ok = False
            result.error = f"Cannot read uploaded file: {exc}"
            return result

        if ctx.file_size == 0:
            result.flags.append("Uploaded file is empty.")
            result.state_hint = VerificationState.UNSUPPORTED
            result.evidence.append(
                EvidenceItem(
                    kind="empty_file",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.MODERATE,
                    detail="The uploaded file contains no data.",
                )
            )
            return result

        if ctx.file_size > self.max_upload_bytes:
            result.flags.append(
                f"File exceeds the {self.max_upload_bytes // (1024 * 1024)} MB "
                f"upload policy ({ctx.file_size} bytes)."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="oversized_upload",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.MODERATE,
                    detail="File size exceeds the configured upload policy.",
                    payload={
                        "size_bytes": ctx.file_size,
                        "policy_bytes": self.max_upload_bytes,
                    },
                )
            )

        sniffed = sniff_format(head)
        if sniffed is None:
            result.flags.append(
                "Unrecognized binary signature; relying on extension only."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="unknown_signature",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail="Magic bytes did not match any supported format.",
                )
            )
            ctx.sniffed_format = "unknown"
        else:
            fmt, mime = sniffed
            ctx.sniffed_format = fmt
            ctx.mime = mime
            expected = EXT_FORMAT.get(ext)
            if expected is not None and expected != fmt:
                result.flags.append(
                    f"File content is a {fmt.upper()} but the extension claims {ext}."
                )
                result.evidence.append(
                    EvidenceItem(
                        kind="extension_content_mismatch",
                        stage=self.name,
                        polarity=EvidencePolarity.REFUTES,
                        strength=EvidenceStrength.MODERATE,
                        detail=f"Container is {fmt} while the filename claims {ext}.",
                        payload={"sniffed_format": fmt, "extension": ext},
                    )
                )
            else:
                result.evidence.append(
                    EvidenceItem(
                        kind="format_consistent",
                        stage=self.name,
                        polarity=EvidencePolarity.SUPPORTS,
                        strength=EvidenceStrength.WEAK,
                        detail=f"Container structure is valid {fmt.upper()}.",
                        payload={"sniffed_format": fmt},
                    )
                )
            self._deepen(result, ctx, fmt)

        ctx.file_hash = sha256_file(path)
        result.meta["file_hash"] = ctx.file_hash
        result.meta["size_bytes"] = ctx.file_size
        result.meta["sniffed_format"] = ctx.sniffed_format
        return result

    def _deepen(self, result: StageResult, ctx: DocumentContext, fmt: str) -> None:
        """Optional structural checks; degrade to a flag when libs are absent."""
        if fmt == "pdf":
            try:
                from pypdf import PdfReader  # lazy, optional dependency
            except ImportError:
                result.flags.append(
                    "pypdf not installed; PDF page-count check skipped."
                )
                return
            try:
                reader = PdfReader(ctx.file_path)
                pages = len(reader.pages)
                result.meta["pdf_pages"] = pages
                if pages == 0:
                    result.evidence.append(
                        EvidenceItem(
                            kind="empty_pdf",
                            stage=self.name,
                            polarity=EvidencePolarity.REFUTES,
                            strength=EvidenceStrength.MODERATE,
                            detail="PDF declares zero pages.",
                        )
                    )
                if getattr(reader, "is_encrypted", False):
                    result.flags.append(
                        "PDF is encrypted; downstream text extraction may be limited."
                    )
            except Exception as exc:  # malformed PDF -> advisory, OCR decides later
                result.flags.append(
                    f"PDF structure check failed ({exc}); continuing."
                )
        else:
            try:
                from PIL import Image  # lazy, optional dependency
            except ImportError:
                result.flags.append(
                    "Pillow not installed; image-dimension check skipped."
                )
                return
            try:
                with Image.open(ctx.file_path) as img:
                    width, height = img.size
                result.meta["image_dimensions"] = [width, height]
                if width < 50 or height < 50:
                    result.evidence.append(
                        EvidenceItem(
                            kind="tiny_image",
                            stage=self.name,
                            polarity=EvidencePolarity.REFUTES,
                            strength=EvidenceStrength.WEAK,
                            detail=f"Abnormally small raster ({width}x{height}px).",
                            payload={"width": width, "height": height},
                        )
                    )
            except Exception as exc:
                result.flags.append(
                    f"Image structure check failed ({exc}); continuing."
                )
