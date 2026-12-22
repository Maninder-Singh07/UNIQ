"""Stage -- structural layout analysis (Phase 2, slice 2).

Measures the document's coarse geometry (page aspect ratio, page count)
and derived text-line structure (line counts, headline shape), and
publishes them on the extraction bus (``ctx.extracted['layout']``) for the
later reference-comparison stage. This stage only MEASURES; interpreting
the measurements against a reference profile is the comparator's job.

Deterministic + fail-safe by house rules:
* missing tooling (Pillow/pypdf) or an unreadable file is a capability
  gap (skipped with a flag), never a crash and never fraud;
* every published metric is a derived number/boolean -- no raw text is
  stored, so the bus stays PII-safe by construction;
* the only refuting signal is an implausible page aspect ratio, and it is
  capped at WEAK: legitimate documents come in many shapes.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage

# Aspect ratios (width / height) outside this range are implausible for a
# document page (A4 portrait ~0.707, landscape ~1.414, ID cards ~1.585).
# Receipts and screenshots can legitimately be extreme -- hence the WEAK
# ceiling on the anomaly evidence.
PLAUSIBLE_ASPECT_MIN = 0.25
PLAUSIBLE_ASPECT_MAX = 4.0

ASPECT_ANOMALY_CONFIDENCE = 0.6


def pdf_geometry(path: str) -> Optional[Dict[str, Any]]:
    """First-page aspect + page count from the PDF mediabox, or None.

    Never raises: a missing pypdf or an unreadable file is a capability
    gap for the caller to flag.
    """
    try:
        from pypdf import PdfReader  # lazy, optional dependency

        reader = PdfReader(path)
        pages = reader.pages
        if not pages:
            return None
        box = pages[0].mediabox
        width, height = float(box.width), float(box.height)
        if width <= 0 or height <= 0:
            return None
        return {"aspect": round(width / height, 4), "pages": len(pages)}
    except Exception:  # noqa: BLE001 -- measurement is best-effort
        return None


def image_aspect(path: str) -> Optional[float]:
    """Width/height aspect of a raster image, or None (never raises)."""
    try:
        from PIL import Image  # lazy, optional dependency

        with Image.open(path) as img:
            width, height = float(img.width), float(img.height)
        if width <= 0 or height <= 0:
            return None
        return round(width / height, 4)
    except Exception:  # noqa: BLE001 -- measurement is best-effort
        return None


def text_line_metrics(text: str) -> Dict[str, Any]:
    """Derived line-structure metrics (numbers/booleans only, PII-safe)."""
    lines = [ln.strip() for ln in text.splitlines()]
    non_empty = [ln for ln in lines if ln]
    if not non_empty:
        return {
            "text_lines": 0,
            "total_lines": len(lines),
            "whitespace_ratio": 1.0 if lines else 0.0,
            "headline_len": 0,
            "headline_is_caps": False,
            "max_line_len": 0,
            "mean_line_len": 0.0,
            "long_line_ratio": 0.0,
        }

    max_len = max(len(ln) for ln in non_empty)
    headline = non_empty[0]
    long_lines = sum(1 for ln in non_empty if len(ln) >= 0.6 * max_len)
    return {
        "text_lines": len(non_empty),
        "total_lines": len(lines),
        "whitespace_ratio": round(1.0 - len(non_empty) / len(lines), 3),
        "headline_len": len(headline),
        # A short ALL-CAPS first line is the classic issuer headline.
        "headline_is_caps": headline.upper() == headline
        and any(ch.isalpha() for ch in headline),
        "max_line_len": max_len,
        "mean_line_len": round(
            sum(len(ln) for ln in non_empty) / len(non_empty), 1
        ),
        "long_line_ratio": round(long_lines / len(non_empty), 3),
    }


class LayoutAnalysisStage(Stage):
    """Measures coarse geometry + text-line structure onto the bus."""

    name = "layout_analysis"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        path = ctx.file_path
        is_pdf = ctx.sniffed_format == "pdf" or path.lower().endswith(".pdf")

        aspect: Optional[float] = None
        pages = 1

        if is_pdf:
            geometry = pdf_geometry(path)
            if geometry is not None:
                aspect = float(geometry["aspect"])
                pages = int(geometry["pages"])
        else:
            aspect = image_aspect(path)

        if aspect is None:
            # Unreadable file / missing Pillow or pypdf: a measurement gap,
            # never a crash and never a verdict.
            result.flags.append(
                "Page geometry could not be measured (missing imaging "
                "tooling or unreadable file)."
            )

        text = str(ctx.extracted.get("raw_text", "") or "")
        text_metrics = text_line_metrics(text) if text.strip() else None

        implausible = aspect is not None and not (
            PLAUSIBLE_ASPECT_MIN <= aspect <= PLAUSIBLE_ASPECT_MAX
        )

        layout: Dict[str, Any] = {
            "aspect": aspect,
            "pages": pages,
            "geometry_measured": aspect is not None,
            "aspect_implausible": implausible,
        }
        if text_metrics is not None:
            layout.update(text_metrics)
            layout["has_text_metrics"] = True
        else:
            layout["has_text_metrics"] = False

        ctx.extracted["layout"] = layout
        result.meta.update(
            {
                "aspect": aspect,
                "pages": pages,
                "geometry_measured": aspect is not None,
                "has_text_metrics": text_metrics is not None,
            }
        )

        if aspect is None and text_metrics is None:
            # Nothing at all could be measured for this artifact.
            result.skipped = True
            return result

        if implausible:
            # The only refuting signal this stage owns, capped at WEAK:
            # legitimate documents legitimately come in many shapes.
            result.flags.append(
                f"Page aspect ratio {aspect} is outside the plausible "
                "document range."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="aspect_ratio_anomaly",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=ASPECT_ANOMALY_CONFIDENCE,
                    detail=(
                        f"The page aspect ratio ({aspect}) is outside the "
                        f"plausible document range "
                        f"({PLAUSIBLE_ASPECT_MIN}-{PLAUSIBLE_ASPECT_MAX}), "
                        "which is unusual for an issued document."
                    ),
                    payload={"aspect": aspect, "pages": pages},
                )
            )

        return result

