"""
Step 1: Tamper / Editing-software detection.

Two real, lightweight forensic techniques (no cloud calls needed):
  a) Metadata inspection - looks at EXIF / XMP / PDF producer fields for
     tell-tale software signatures (Photoshop, Canva, GIMP, Illustrator...).
  b) Error Level Analysis (ELA) - re-compresses the image at a known JPEG
     quality and diffs it against the original. Regions that were pasted /
     edited tend to have a different compression-error signature than the
     rest of the photo, showing up as bright patches in the ELA image.

This does NOT prove intentional fraud on its own - it produces a
suspicion score that feeds into the final verdict together with the
other pipeline steps.

Embedded-module note: ``PIL`` (and its ExifTags) is imported lazily inside
the functions that need it (per src/backend/modules rules), so importing this
module never requires Pillow.
"""
from __future__ import annotations

import io
import os
from typing import Any, Dict

SUSPICIOUS_SOFTWARE_TAGS = [
    "photoshop", "adobe", "canva", "gimp", "illustrator",
    "lightroom", "pixelmator", "affinity", "snapseed", "picsart",
]

# PDF producer/creator strings that indicate a design tool rather than a
# scanner / official document generator.
SUSPICIOUS_PDF_PRODUCERS = [
    "canva", "photoshop", "illustrator", "adobe indesign", "figma",
]


def _get_exif_software(img: Any) -> str | None:
    from PIL.ExifTags import TAGS

    try:
        exif = img.getexif()
        if not exif:
            return None
        for tag_id, value in exif.items():
            tag = TAGS.get(tag_id, tag_id)
            if tag in ("Software", "ProcessingSoftware") and value:
                return str(value)
    except Exception:
        pass
    return None


def _error_level_analysis(img: Any, quality: int = 90) -> Dict[str, Any]:
    """Re-save at fixed JPEG quality and measure the max pixel-diff magnitude.
    A very high max difference (relative to a clean photo baseline) suggests
    localized re-editing / splicing.
    """
    from PIL import Image, ImageChops

    rgb = img.convert("RGB")
    buffer = io.BytesIO()
    rgb.save(buffer, "JPEG", quality=quality)
    buffer.seek(0)
    resaved = Image.open(buffer)

    diff = ImageChops.difference(rgb, resaved)
    extrema = diff.getextrema()  # ((minR,maxR),(minG,maxG),(minB,maxB))
    max_diff = max(channel[1] for channel in extrema)

    # Rough heuristic thresholds tuned for scanned certificates / photographed docs
    if max_diff >= 60:
        risk = "high"
    elif max_diff >= 30:
        risk = "medium"
    else:
        risk = "low"

    return {"max_error_level": max_diff, "ela_risk": risk}


def check_tampering(file_path: str, ocr_text: str = "") -> Dict[str, Any]:
    """Layered forensics via forensics_core (ELA blocks, flat patch,
    copy-move, noise, metadata, PDF font/overlay, MRZ, arithmetic).
    Suspicious = flag for human review, never auto-reject alone."""
    from .forensics_core import analyse_document
    try:
        core = analyse_document(file_path, ocr_text=ocr_text)
    except Exception as e:
        return {"step": "tamper_check", "software_signature_found": None,
                "ela": None, "suspicious": False, "signals": [],
                "flags": [f"Forensics could not run ({e}); inconclusive."]}
    software = None
    for sig in core["signals"]:
        if sig["family"] == "metadata" and sig["payload"]:
            software = str(next(iter(sig["payload"].values())))
            break
    ela_sig = next((s for s in core["signals"] if s["family"] == "ela"), None)
    return {
        "step": "tamper_check",
        "software_signature_found": software,
        "ela": ({"ela_risk": "high", **ela_sig["payload"]} if ela_sig
                else {"ela_risk": "low"}),
        "signals": core["signals"],
        "forensic_score": core["forensic_score"],
        "tier": core["tier"],
        "review_recommended": core["review_recommended"],
        "flags": core["flags"] or ["No forensic editing signals found."],
        "suspicious": core["suspicious"],
    }
