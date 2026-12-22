"""Stage 12 -- digital-signature detection (deterministic).

Detects embedded signatures in PDFs (pypdf AcroForm signature fields + the
document-level /SigFlags). NO cryptographic validation happens here --
crypto-validating adapters belong to issuer verification. A present,
well-formed signature field is MODERATE support; a flags/content
contradiction is a STRONG refute (tamper-after-sign).
"""

from __future__ import annotations

import re

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from .base import Stage


class DigitalSignatureStage(Stage):
    """Detect PDF signature fields; classify presence/absence/invalidity."""

    name = "digital_signature"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        is_pdf = ctx.sniffed_format == "pdf" or ctx.file_path.lower().endswith(".pdf")

        # C2PA Content Credentials apply to images AND PDFs (and office
        # docs): validate cryptographically when a manifest exists.
        # Absence stays NEUTRAL/silent -- most genuine scans have none.
        self._check_c2pa(result, ctx.file_path)

        if not is_pdf:
            if not result.evidence:
                result.flags.append(
                    "No PDF signature (not a PDF) and no C2PA manifest; "
                    "absence is the expected case for raster documents."
                )
                result.skipped = True
                result.meta["skipped_reason"] = "not_pdf_no_c2pa"
            return result

        try:
            from pypdf import PdfReader  # lazy, optional dependency
        except ImportError:
            result.flags.append(
                "pypdf not installed; signature detection skipped."
            )
            result.skipped = True
            result.meta["skipped_reason"] = "pypdf_missing"
            return result

        try:
            reader = PdfReader(ctx.file_path)
        except Exception as exc:
            result.flags.append(f"Could not open PDF for signature scan ({exc}).")
            result.skipped = True
            return result

        fields = []
        try:
            acroform = reader.get_fields() or {}
            fields = [
                (name, spec)
                for name, spec in acroform.items()
                if spec.get("/FT") == "/Sig"
            ]
        except Exception:
            fields = []

        sig_flags = 0
        try:
            root = reader.trailer["/Root"]
            sig_flags = int((root.get("/AcroForm") or {}).get("/SigFlags") or 0)
        except Exception:
            pass

        result.meta["signature_fields"] = len(fields)
        result.meta["doc_sig_flags"] = sig_flags
        self._emit(result, fields, sig_flags)
        if fields:
            self._check_integrity(result, ctx.file_path)
        return result

    def _check_c2pa(self, result, file_path) -> None:
        """C2PA Content Credentials validation (contentauth c2pa-python).

        Invalid manifest (asset edited after signing) = STRONG refute.
        Intact+trusted signer = STRONG support. Intact but untrusted
        signer = MODERATE support (integrity proven, identity not).
        Signer-declared AI generation = MODERATE refute for a document
        presented as an issuer original. No manifest = silent neutral.
        """
        try:
            from ..c2pa_check import validate_c2pa
            outcome = validate_c2pa(file_path)
        except Exception:
            return
        status = outcome.get("status")
        result.meta["c2pa_status"] = status
        if status in ("no_manifest", "unavailable", "error", None):
            return
        payload = {
            "signer": outcome.get("signer"),
            "issuer": outcome.get("issuer"),
            "claim_generator": outcome.get("claim_generator"),
            "failure_codes": outcome.get("failure_codes"),
        }
        if status == "invalid":
            result.flags.append(
                "C2PA Content Credentials present but INVALID -- the "
                "file was modified after signing.")
            result.evidence.append(EvidenceItem(
                kind="c2pa_manifest_invalid", stage=self.name,
                polarity=EvidencePolarity.REFUTES,
                strength=EvidenceStrength.STRONG, confidence=0.95,
                detail=outcome.get("detail", ""), payload=payload))
        elif status == "intact_trusted":
            result.evidence.append(EvidenceItem(
                kind="c2pa_manifest_trusted", stage=self.name,
                polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.STRONG, confidence=0.95,
                detail=outcome.get("detail", ""), payload=payload))
        elif status == "intact_untrusted":
            result.evidence.append(EvidenceItem(
                kind="c2pa_manifest_intact_untrusted", stage=self.name,
                polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.MODERATE, confidence=0.8,
                detail=outcome.get("detail", ""), payload=payload))
        if outcome.get("ai_generated_declared"):
            result.flags.append(
                "C2PA signer declares AI-generated content "
                "(trainedAlgorithmicMedia).")
            result.evidence.append(EvidenceItem(
                kind="c2pa_ai_generated_declared", stage=self.name,
                polarity=EvidencePolarity.REFUTES,
                strength=EvidenceStrength.MODERATE, confidence=0.9,
                detail="The embedded Content Credentials declare this "
                       "asset AI-generated; it cannot be an issuer "
                       "original scan.", payload=payload))

    def _check_integrity(self, result, file_path) -> None:
        """Cryptographic integrity via pyHanko (MIT) when available.

        Broken signed range = STRONG refute (modified after signing).
        Intact but untrusted chain stays MODERATE: integrity proven,
        signer identity not. Never crashes the stage.
        """
        try:
            from ..pdf_signature import validate_pdf_signatures
            outcome = validate_pdf_signatures(file_path)
        except Exception:
            return
        result.meta["signature_integrity"] = outcome.get("status")
        status = outcome.get("status")
        if status == "broken":
            result.flags.append(
                "Digital signature integrity broken -- signed content "
                "was modified after signing.")
            result.evidence.append(EvidenceItem(
                kind="pdf_signature_broken", stage=self.name,
                polarity=EvidencePolarity.REFUTES,
                strength=EvidenceStrength.STRONG, confidence=0.95,
                detail=outcome.get("detail", "")))
        elif status == "intact_trusted":
            result.evidence.append(EvidenceItem(
                kind="pdf_signature_trusted", stage=self.name,
                polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.STRONG, confidence=0.95,
                detail=outcome.get("detail", "")))
        elif status == "intact_untrusted":
            result.flags.append(
                "Signature intact but signer chain untrusted -- "
                "integrity proven, identity unproven.")

    def _emit(self, result, fields, sig_flags) -> None:
        if fields:
            completed = [
                str(name) for name, spec in fields if isinstance(spec.get("/V"), dict)
            ]
            if completed:
                result.evidence.append(
                    EvidenceItem(
                        kind="pdf_signature_present",
                        stage=self.name,
                        polarity=EvidencePolarity.SUPPORTS,
                        strength=EvidenceStrength.MODERATE,
                        confidence=0.85,
                        detail=(
                            "Document carries completed digital signature "
                            f"field(s): {', '.join(completed[:3])}."
                        ),
                    )
                )
            else:
                result.flags.append(
                    "Signature field(s) exist but none are completed -- the "
                    "document was prepared for signing but never signed."
                )
                result.evidence.append(
                    EvidenceItem(
                        kind="pdf_signature_dangling",
                        stage=self.name,
                        polarity=EvidencePolarity.NEUTRAL,
                        strength=EvidenceStrength.WEAK,
                        detail="Unsigned signature placeholders present.",
                    )
                )
        elif sig_flags & 1:
            # SigFlags says "signed" but no signature fields exist ->
            # structural contradiction, strong tamper indicator.
            result.flags.append(
                "PDF declares signed status (SigFlags) but contains no "
                "signature fields -- structure was altered."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="pdf_signature_contradiction",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.STRONG,
                    confidence=0.9,
                    detail=(
                        "The PDF's signature flags contradict its contents "
                        "(declared signed, no signatures present) -- the "
                        "document structure was modified after preparation."
                    ),
                )
            )
        else:
            result.flags.append(
                "No digital signature present (common for scanned PDFs)."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="no_digital_signature",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail="The PDF carries no digital signature fields.",
                )
            )


# ---------------------------------------------------------------------------
# Stage 13 -- synthetic-content risk (same module: shared text-scan purpose)
# ---------------------------------------------------------------------------

_LOREM_RE = re.compile(
    r"\b(lorem ipsum|dolor sit amet|placeholder text|sample document|"
    r"your name here|abc def ghi)\b",
    re.I,
)
_MILL_MARKERS = (
    "novelty degree", "replacement diploma", "buy degree",
    "diploma mill", "replica certificate",
)
_AI_WATERMARK_RE = re.compile(
    r"(as an ai language model|i cannot provide|openai|chatgpt|"
    r"large language model|generated by ai|ai-generated)",
    re.I,
)


class SyntheticContentStage(Stage):
    """Deterministic templated/lorem/AI-marker heuristics on OCR text."""

    name = "synthetic_content_risk"

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        text = ctx.extracted.get("raw_text") or ""
        if not text:
            result.flags.append("No OCR text; synthetic-content scan skipped.")
            result.skipped = True
            return result

        lowered = text.lower()

        lorem_hits = _LOREM_RE.findall(lowered)
        if lorem_hits:
            result.flags.append(
                "Placeholder/lorem text found: "
                + ", ".join(sorted(set(h.strip() for h in lorem_hits))[:3]) + "."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="placeholder_text_present",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.STRONG,
                    confidence=0.95,
                    detail=(
                        "The document contains placeholder text "
                        f"('{lorem_hits[0].strip()}') that no genuine issuer "
                        "would ship."
                    ),
                )
            )

        mill_hits = [m for m in _MILL_MARKERS if m in lowered]
        if mill_hits:
            result.flags.append(
                "Diploma-mill/novelty markers found: " + ", ".join(mill_hits) + "."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="diploma_mill_marker",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.STRONG,
                    confidence=0.95,
                    detail=(
                        "The document carries hallmark text of a "
                        f"novelty/replica certificate generator ('{mill_hits[0]}')."
                    ),
                )
            )

        ai_hits = _AI_WATERMARK_RE.findall(lowered)
        if ai_hits:
            result.flags.append(
                "AI/watermark markers found: "
                + ", ".join(sorted(set(h.strip() for h in ai_hits))[:3]) + "."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="ai_generated_marker",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.8,
                    detail=(
                        "The text contains LLM-style markers "
                        f"('{ai_hits[0].strip()}'), suggesting machine-"
                        "generated content rather than an issuer original."
                    ),
                )
            )

        if not (lorem_hits or mill_hits or ai_hits):
            result.evidence.append(
                EvidenceItem(
                    kind="no_synthetic_markers",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.7,
                    detail="No placeholder, diploma-mill or LLM markers found.",
                )
            )
        return result