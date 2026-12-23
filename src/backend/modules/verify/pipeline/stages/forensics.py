"""Stages 9 + 10 -- visual forensics & metadata analysis (deterministic).

visual_forensics: Error Level Analysis via Pillow re-compression. Missing
Pillow is a capability gap (skip with a flag), never a crash and never a
fraud verdict -- this fixes the v1 crash-on-import bug.

metadata_analysis: EXIF software tags and PDF Producer/Creator strings.
Design/editing tools in the metadata are a WEAK refute (screenshots and
legitimate exports legitimately carry them); the "no metadata" case stays
neutral. All signals here are advisory -- the evidence hierarchy means they
can never alone push a document past REVIEW_REQUIRED territory without
corroboration.
"""

from __future__ import annotations

import io
import os
from typing import Any, Dict, Optional

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage

# Software signatures that indicate a design/editing tool rather than a
# scanner, camera or official document generator.
SUSPICIOUS_SOFTWARE_TAGS = (
    "photoshop", "canva", "gimp", "illustrator", "lightroom",
    "pixelmator", "affinity", "snapseed", "picsart", "figma",
    "adobe indesign", "adobe photoshop",
)
# Scanner/official-generator signatures that actively support authenticity.
TRUSTED_PRODUCERS = (
    "scanner", "camscanner" , "canon", "epson", "hp scan", "xerox",
    "digilocker", "paperless", "fax", "crop", "microsoft office",
    "word", "excel", "openoffice", "libreoffice",
)

ELA_JPEG_QUALITY = 90
ELA_HIGH_THRESHOLD = 60
ELA_MEDIUM_THRESHOLD = 30


class VisualForensicsStage(Stage):
    """Error Level Analysis on raster images (skipped for PDFs)."""

    name = "visual_forensics"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = self._run_ela(ctx)
        # Smart-forensics core: flat patch, copy-move, noise, layout,
        # PDF font/overlay, MRZ, arithmetic. Heuristics cap at WEAK
        # evidence -- they flag review, never reject alone.
        try:
            from ..forensics_core import analyse_document
            ocr_text = str(ctx.extracted.get("raw_text") or "")
            core = analyse_document(ctx.file_path, ocr_text=ocr_text)
            result.meta["forensic_score"] = core["forensic_score"]
            result.meta["forensic_tier"] = core["tier"]
            for sig in core["signals"]:
                if sig["family"] in ("ela", "metadata", "signature", "quality"):
                    continue  # covered by ELA/metadata stages
                result.flags.append(sig["detail"])
                result.evidence.append(EvidenceItem(
                    kind=sig["kind"], stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=sig["confidence"],
                    detail=sig["detail"], payload=sig["payload"]))
        except Exception as exc:
            result.flags.append(f"Smart forensics skipped ({exc}).")
        return result

    def _run_ela(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        if ctx.sniffed_format == "pdf" or ctx.file_path.lower().endswith(".pdf"):
            result.flags.append(
                "ELA applies to raster images only; skipped for PDF."
            )
            result.skipped = True
            result.meta["skipped_reason"] = "pdf"
            return result

        try:
            from PIL import Image, ImageChops  # lazy, optional dependency
        except ImportError:
            result.flags.append(
                "Pillow not installed; visual forensics skipped "
                "(capability gap, not a fraud signal)."
            )
            result.skipped = True
            result.meta["skipped_reason"] = "pillow_missing"
            return result

        try:
            img = Image.open(ctx.file_path)
            rgb = img.convert("RGB")
            # ELA statistics survive downscale; full phone-photo resolution
            # only costs RAM/CPU on 512 MB hosts.
            if max(rgb.size) > 1600:
                rgb.thumbnail((1600, 1600))
        except Exception as exc:
            result.flags.append(f"Could not open image for ELA ({exc}).")
            result.skipped = True
            return result

        try:
            buffer = io.BytesIO()
            rgb.save(buffer, "JPEG", quality=ELA_JPEG_QUALITY)
            buffer.seek(0)
            resaved = Image.open(buffer)
            diff = ImageChops.difference(rgb, resaved)
            extrema = diff.getextrema()
            max_diff = max(channel[1] for channel in extrema)
        except Exception as exc:
            result.flags.append(f"ELA computation failed ({exc}).")
            result.skipped = True
            return result

        if max_diff >= ELA_HIGH_THRESHOLD:
            risk = "high"
        elif max_diff >= ELA_MEDIUM_THRESHOLD:
            risk = "medium"
        else:
            risk = "low"

        result.meta["ela_max_error_level"] = max_diff
        result.meta["ela_risk"] = risk
        # Phase 2 (additive): publish ELA stats on the extraction bus for
        # the later manipulation-risk stage; evidence behaviour unchanged.
        ctx.extracted["ela_stats"] = {"max_error_level": max_diff, "risk": risk}

        if risk == "high":
            result.flags.append(
                f"ELA shows a high compression inconsistency "
                f"(max delta {max_diff}), suggesting localized editing."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="ela_high_anomaly",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.7,
                    detail=(
                        f"Error Level Analysis shows high compression "
                        f"inconsistency (max delta {max_diff}), which can "
                        "indicate pasted/edited regions."
                    ),
                    payload={"max_error_level": max_diff, "risk": risk},
                )
            )
        elif risk == "medium":
            result.flags.append(
                f"ELA shows a medium compression inconsistency "
                f"(max delta {max_diff})."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="ela_medium_anomaly",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.5,
                    detail=(
                        f"Error Level Analysis shows moderate compression "
                        f"inconsistency (max delta {max_diff})."
                    ),
                    payload={"max_error_level": max_diff, "risk": risk},
                )
            )
        else:
            result.evidence.append(
                EvidenceItem(
                    kind="ela_clean",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail=(
                        f"Error Level Analysis is uniform across the image "
                        f"(max delta {max_diff})."
                    ),
                    payload={"max_error_level": max_diff, "risk": risk},
                )
            )
        return result


class MetadataAnalysisStage(Stage):
    """EXIF software tags + PDF Producer/Creator inspection."""

    name = "metadata_analysis"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        is_pdf = ctx.sniffed_format == "pdf" or ctx.file_path.lower().endswith(".pdf")

        if is_pdf:
            self._inspect_pdf(ctx, result)
        else:
            self._inspect_image(ctx, result)
        return result

    # ── PDF ────────────────────────────────────────────────────────────
    def _inspect_pdf(self, ctx: DocumentContext, result: StageResult) -> None:
        try:
            from pypdf import PdfReader  # lazy, optional dependency
        except ImportError:
            result.flags.append(
                "pypdf not installed; PDF metadata inspection skipped."
            )
            result.skipped = True
            result.meta["skipped_reason"] = "pypdf_missing"
            return

        try:
            meta = PdfReader(ctx.file_path).metadata or {}
        except Exception as exc:
            result.flags.append(f"Could not read PDF metadata ({exc}).")
            result.skipped = True
            return

        producer = str(meta.get("/Producer", "") or "")
        creator = str(meta.get("/Creator", "") or "")
        combined = f"{producer} {creator}".lower()
        result.meta["pdf_producer"] = producer
        result.meta["pdf_creator"] = creator
        # Phase 2 (additive): observed software strings on the extraction
        # bus ([] = inspected, nothing observed; absent = stage skipped).
        ctx.extracted["metadata_software"] = [s for s in (producer, creator) if s]

        self._classify_software(
            result,
            combined,
            evidence_kind="pdf_design_tool_metadata",
            label=f"PDF Producer/Creator ('{producer or creator}')",
        )

    # ── image ──────────────────────────────────────────────────────────
    def _inspect_image(self, ctx: DocumentContext, result: StageResult) -> None:
        try:
            from PIL import Image  # lazy, optional dependency
            from PIL.ExifTags import TAGS
        except ImportError:
            result.flags.append(
                "Pillow not installed; EXIF inspection skipped."
            )
            result.skipped = True
            result.meta["skipped_reason"] = "pillow_missing"
            return

        try:
            img = Image.open(ctx.file_path)
            exif = img.getexif()
            software = None
            if exif:
                for tag_id, value in exif.items():
                    tag = TAGS.get(tag_id, tag_id)
                    if tag in ("Software", "ProcessingSoftware") and value:
                        software = str(value)
                        break
        except Exception as exc:
            result.flags.append(f"Could not read image metadata ({exc}).")
            result.skipped = True
            return

        # Phase 2 (additive): observed EXIF software on the extraction bus
        # ([] = inspected, nothing observed; absent = stage skipped).
        ctx.extracted["metadata_software"] = [software] if software else []

        if software:
            result.meta["exif_software"] = software
            self._classify_software(
                result,
                software.lower(),
                evidence_kind="exif_design_tool",
                label=f"EXIF Software tag ('{software}')",
            )
        else:
            # No metadata is the common case for clean screenshots/scans:
            # neutral, never a fraud signal.
            result.flags.append(
                "No EXIF software tag present (common for clean scans and "
                "screenshots); inconclusive."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="no_exif_software",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail="The image carries no EXIF software tag.",
                )
            )

    # ── shared classification ─────────────────────────────────────────
    def _classify_software(
        self, result: StageResult, lowered: str, evidence_kind: str, label: str
    ) -> None:
        suspicious_hits = [
            tag for tag in SUSPICIOUS_SOFTWARE_TAGS if tag in lowered
        ]
        trusted_hits = [tag for tag in TRUSTED_PRODUCERS if tag in lowered]

        if suspicious_hits:
            hit = suspicious_hits[0]
            result.flags.append(
                f"{label} indicates the design/editing tool '{hit}'."
            )
            result.evidence.append(
                EvidenceItem(
                    kind=evidence_kind,
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail=(
                        f"{label} indicates the document was processed with "
                        f"the design/editing tool '{hit}' rather than a "
                        "scanner or official generator."
                    ),
                    payload={"tool": hit},
                )
            )
        elif trusted_hits:
            hit = trusted_hits[0]
            result.evidence.append(
                EvidenceItem(
                    kind="metadata_trusted_producer",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.7,
                    detail=(
                        f"{label} is consistent with a scanner or official "
                        f"document generator ('{hit}')."
                    ),
                    payload={"producer": hit},
                )
            )