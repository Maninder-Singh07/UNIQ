"""The evidence model: every pipeline stage emits structured evidence.

An :class:`EvidenceItem` is a single verifiable observation. Items carry a
strength (strong evidence overrides weak), a polarity (supports authenticity /
refutes it / neutral), and are the ONLY inputs to risk scoring and the final
decision -- no stage may set a verdict directly.

Deterministic-first rule: evidence produced by code (OCR arithmetic, QR
decoding, PDF parsing, issuer adapters) is authoritative; LLM-derived evidence
is always WEAK unless corroborated, and is labelled ``source="llm"``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from .states import VerificationState
from .trace import redact_payload


class EvidenceStrength(str, Enum):
    STRONG = "strong"      # valid crypto signature, authoritative issuer response
    MODERATE = "moderate"  # deterministic inconsistency, registry mismatch
    WEAK = "weak"          # visual/metadata heuristics, LLM reasoning


class EvidencePolarity(str, Enum):
    SUPPORTS = "supports"  # the document is consistent / authentic
    REFUTES = "refutes"    # the document looks forged / inconsistent
    NEUTRAL = "neutral"    # observed, but neither direction (incl. gaps)


class EvidenceSource(str, Enum):
    DETERMINISTIC = "deterministic"
    FORENSIC = "forensic"
    ISSUER_ADAPTER = "issuer_adapter"
    LLM = "llm"


@dataclass
class EvidenceItem:
    """One verifiable observation emitted by a pipeline stage."""

    kind: str                        # machine code, e.g. "hash_duplicate"
    stage: str                       # emitting pipeline stage
    polarity: EvidencePolarity
    strength: EvidenceStrength
    detail: str = ""                 # human-readable explanation
    confidence: float = 1.0          # 0..1 -- how sure the stage is
    source: EvidenceSource = EvidenceSource.DETERMINISTIC
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """JSON-safe form; payloads are redacted here, never at the mercy of
        the stage author."""
        return {
            "id": self.id,
            "kind": self.kind,
            "stage": self.stage,
            "polarity": self.polarity.value,
            "strength": self.strength.value,
            "detail": self.detail,
            "confidence": round(min(max(float(self.confidence), 0.0), 1.0), 3),
            "source": self.source.value,
            "payload": redact_payload(self.payload),
        }


@dataclass
class StageResult:
    """Structured output of one pipeline stage. Stages never raise."""

    stage: str
    ok: bool = True
    skipped: bool = False
    error: Optional[str] = None
    # Optional capability hint, e.g. UNSUPPORTED for format/tooling gaps.
    # Hints influence the decision but never bypass the evidence hierarchy.
    state_hint: Optional[VerificationState] = None
    evidence: List[EvidenceItem] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)   # advisory notes
    duration_ms: int = 0
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "ok": self.ok,
            "skipped": self.skipped,
            "error": self.error,
            "state_hint": self.state_hint.value if self.state_hint else None,
            "evidence": [e.to_dict() for e in self.evidence],
            "flags": list(self.flags),
            "duration_ms": self.duration_ms,
            "meta": redact_payload(self.meta),
        }


@dataclass
class DocumentContext:
    """Everything one document's stages share (the deterministic data bus).

    Stages read what earlier stages wrote into ``extracted``/inspection
    fields; nothing crosses the document boundary except via the engine
    (e.g. cross-document duplicate detection).
    """

    doc_id: str
    student_id: str
    university_id: str
    declared_type: str
    file_path: str
    filename: str
    trace_id: str
    applicant_record: Dict[str, Any] = field(default_factory=dict)
    doc_meta: Dict[str, Any] = field(default_factory=dict)
    # filled by the inspection stage
    file_hash: Optional[str] = None
    file_size: int = 0
    mime: Optional[str] = None
    sniffed_format: Optional[str] = None
    # cross-stage extraction results (text, fields, dates, ...)
    extracted: Dict[str, Any] = field(default_factory=dict)
