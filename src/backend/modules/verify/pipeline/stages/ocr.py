"""Stage 4 -- text extraction (native PDF text first, raster OCR fallback).

Deterministic-first: pypdf native text for digital PDFs (exact, fast); OCR
only when the PDF has no text layer or the artifact is an image. OCR runs
through an injectable callable (defaults to Tesseract) so tests are fully
deterministic and the pipeline never depends on system binaries being
installed.

Missing OCR tooling is a CAPABILITY GAP, not fraud: the stage reports an
UNSUPPORTED state hint so the document fails safe to human handling, and it
never emits refuting evidence on its own.
"""

from __future__ import annotations

import os
from typing import Callable, Optional

# See ocr_extract.py: OpenMP thread thrash on a 0.1-CPU host blew the
# 30s OCR timeout live; single-threaded Tesseract is far faster there.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
OCR_MAX_PX = 1600

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from ...core.states import VerificationState
from ...core.trace import get_logger
from .base import Stage

logger = get_logger("ocr")

# Below this many non-space characters a text layer is considered absent.
NATIVE_TEXT_MIN_CHARS = 30
# Below this the whole extraction (native + OCR) is "no usable text".
USABLE_TEXT_MIN_CHARS = 15


def tesseract_available() -> bool:
    """Probe the default OCR backend without raising."""
    try:
        import pytesseract  # lazy, optional

        pytesseract.get_tesseract_version()
        return True
    except Exception:  # missing binary, missing package, PATH issues
        return False


def _tesseract_image_ocr(path: str) -> str:
    import pytesseract
    from PIL import Image

    from PIL import ImageOps

    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("L")
        if max(img.size) > OCR_MAX_PX:
            img.thumbnail((OCR_MAX_PX, OCR_MAX_PX))
        # --oem 1 = LSTM only (default oem 3 also loads the legacy engine).
        return pytesseract.image_to_string(img, config="--oem 1 --psm 6", timeout=30)


def _tesseract_pdf_ocr(path: str) -> str:
    import pytesseract
    from pdf2image import convert_from_path

    # Cap pages/DPI: every page is a full Tesseract run; evidence for the
    # documents verified here sits on the first pages.
    # 150 DPI A4 ~= 1754px long side; cap each page like images. First
    # 3 pages only: every page is a full OCR run on a weak CPU.
    pages = convert_from_path(path, dpi=150, first_page=1, last_page=3)
    chunks = []
    for page in pages:
        page = page.convert("L")
        if max(page.size) > OCR_MAX_PX:
            page.thumbnail((OCR_MAX_PX, OCR_MAX_PX))
        chunks.append(pytesseract.image_to_string(
            page, config="--oem 1 --psm 6", timeout=30))
    return "\n".join(chunks)


def _native_pdf_text(path: str) -> str:
    from pypdf import PdfReader

    reader = PdfReader(path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


class OcrStage(Stage):
    """Extracts raw text into ``ctx.extracted['raw_text']``."""

    name = "ocr"

    def __init__(
        self,
        ocr_image: Optional[Callable[[str], str]] = None,
        ocr_pdf: Optional[Callable[[str], str]] = None,
    ) -> None:
        # Injectable backends (tests pass fakes; production uses Tesseract).
        self._ocr_image = ocr_image or _tesseract_image_ocr
        self._ocr_pdf = ocr_pdf or _tesseract_pdf_ocr

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        fmt = ctx.sniffed_format or ""
        is_pdf = fmt == "pdf" or ctx.file_path.lower().endswith(".pdf")

        text: str = ""
        method: str = ""

        if is_pdf:
            # 1) native text layer -- exact for digitally generated PDFs
            try:
                text = _native_pdf_text(ctx.file_path)
                method = "native_pdf_text"
            except Exception as exc:
                result.flags.append(f"Native PDF text extraction failed ({exc}).")

            # 2) no text layer -> rasterize + OCR
            if len(text.strip()) < NATIVE_TEXT_MIN_CHARS:
                try:
                    text = self._ocr_pdf(ctx.file_path)
                    method = "ocr_rasterized_pdf"
                except ImportError:
                    result.flags.append(
                        "PDF rasterization OCR unavailable "
                        "(pdf2image/Poppler or pytesseract not installed)."
                    )
                except Exception as exc:
                    result.flags.append(f"PDF OCR failed ({exc}).")
        else:
            try:
                text = self._ocr_image(ctx.file_path)
                method = "tesseract_ocr"
            except ImportError:
                result.flags.append(
                    "Image OCR unavailable (pytesseract not installed)."
                )
            except Exception as exc:
                result.flags.append(f"Image OCR failed ({exc}).")

        stripped = text.strip()
        usable = len(stripped) >= USABLE_TEXT_MIN_CHARS

        ctx.extracted["raw_text"] = stripped
        ctx.extracted["ocr_method"] = method
        ctx.extracted["ocr_chars"] = len(stripped)
        result.meta.update(
            {
                "method": method,
                "char_count": len(stripped),
                "is_pdf": is_pdf,
                "usable": usable,
            }
        )

        if usable:
            # Text present; quantity is weak support (quantity != truth).
            result.evidence.append(
                EvidenceItem(
                    kind="text_extracted",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail=f"Extracted {len(stripped)} characters via {method}.",
                )
            )
        else:
            self._no_text_evidence(result)
        return result

    def _no_text_evidence(self, result: StageResult) -> None:
        ocr_tooling_missing = any("unavailable" in flag for flag in result.flags)
        if ocr_tooling_missing:
            # Capability gap -> UNSUPPORTED (fail safe to human handling).
            result.state_hint = VerificationState.UNSUPPORTED
            result.evidence.append(
                EvidenceItem(
                    kind="ocr_unavailable",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.MODERATE,
                    detail=(
                        "OCR tooling is unavailable in this environment, "
                        "so the document's content could not be read."
                    ),
                )
            )
        else:
            result.flags.append(
                "Very little text extracted; document may be blank, "
                "low quality, or a pure image with no OCR engine."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="no_text_extracted",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.5,
                    detail=(
                        "No readable text could be extracted from the "
                        "document, so content checks could not run."
                    ),
                )
            )