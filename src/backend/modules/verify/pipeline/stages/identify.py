"""Stage 3 -- document-type identification.

Confirms the DECLARED type is one the pipeline knows how to verify and looks
for cheap consistency signals (filename hints). Deep content identification
happens later, on extracted text (OCR / field-extraction stages).

Core rule: an unknown declared type makes the document UNSUPPORTED -- a
capability gap, explicitly NOT a fraud signal (UNSUPPORTED != fake).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from ...core.states import VerificationState
from .base import Stage

# modules/verify/pipeline/stages/identify.py -> modules/verify/
_MODULE_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
_DOC_TYPES_PATH = os.path.join(_MODULE_DIR, "mock_data", "document_types.json")

_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


def _load_document_types() -> Dict[str, Any]:
    """Load the document-type catalogue (verify-owned mock data)."""
    try:
        with open(_DOC_TYPES_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _tokens(text: str) -> set:
    return {t for t in _TOKEN_SPLIT.split(text.lower()) if len(t) >= 3}


class IdentificationStage(Stage):
    """Declared-type validation + cheap identity hints."""

    name = "identification"

    def __init__(
        self, document_types: Optional[Dict[str, Any]] = None
    ) -> None:
        self._document_types = (
            document_types
            if document_types is not None
            else _load_document_types()
        )

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        declared = ctx.declared_type
        meta = self._document_types.get(declared)

        if meta is None:
            # Unknown doc type: capability gap -> UNSUPPORTED, never fraud.
            result.state_hint = VerificationState.UNSUPPORTED
            result.flags.append(
                f"Document type '{declared}' is not in the supported catalogue."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="unsupported_doc_type",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.MODERATE,
                    detail=(
                        f"No verification profile exists for doc_type '{declared}'."
                    ),
                    payload={"declared_type": declared},
                )
            )
            return result

        label = str(meta.get("label", declared))
        ctx.doc_meta = dict(meta)
        ctx.extracted["declared_label"] = label
        result.meta["label"] = label

        # Cheap consistency signal: filename vs document label tokens.
        name_tokens = _tokens(ctx.filename or "")
        label_tokens = _tokens(label) | _tokens(declared)
        if name_tokens and (name_tokens & label_tokens):
            result.evidence.append(
                EvidenceItem(
                    kind="filename_type_hint",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail="Filename is consistent with the declared document type.",
                )
            )
        result.evidence.append(
            EvidenceItem(
                kind="declared_type_supported",
                stage=self.name,
                polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.WEAK,
                detail=(
                    f"'{label}' is a supported document type with a defined "
                    "verification profile."
                ),
                payload={"declared_type": declared},
            )
        )
        return result
