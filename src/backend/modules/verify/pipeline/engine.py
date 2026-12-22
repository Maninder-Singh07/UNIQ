"""The v2 verification engine.

Runs the implemented stages of the canonical 19-stage order for each document
with crash containment, fuses evidence, scores risk, decides the five-state
outcome per document, merges to an application decision (weakest link), and
detects duplicate uploads across documents (deterministic, hash based).

This is NEW pipeline code. The legacy v1 pipeline (``pipeline/orchestrator.py``
et al.) stays untouched and mounted until the router is migrated in a later
loop, so the host app stays green at every step of the rebuild.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from ..core.decision import (
    DocumentDecision,
    decide_application,
    decide_document,
)
from ..core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from ..core.risk import assess_risk
from ..core.states import VerificationState
from ..core.trace import get_logger, new_trace_id
from .package_writer import write_apply_documents
from .stages.base import CANONICAL_STAGE_ORDER, Stage, safe_run
from .stages.consistency import AcademicLogicStage, InternalConsistencyStage
from .stages.crossdoc import CrossDocumentIdentityStage
from .stages.fields import FieldExtractionStage
from .stages.forensics import MetadataAnalysisStage, VisualForensicsStage
from .stages.identify import IdentificationStage
from .stages.inspect_file import FileInspectionStage
from .stages.issuer import IssuerVerificationStage
from .stages.ocr import OcrStage
from .stages.packaging import (
    FusionStage,
    build_verification_package,
    fuse_evidence,
)
from .stages.qr import QrBarcodeStage
from .stages.semantic import SemanticAssistStage
from .stages.signatures import DigitalSignatureStage, SyntheticContentStage

logger = get_logger("engine")

PIPELINE_VERSION = "2.4.0-issuers-llm"

# Stages owned by the engine/API layers themselves rather than by Stage
# classes: intake policy (router), risk + decision (engine), packaging +
# apply handoff (builder + writer functions).
_STRUCTURAL_STAGES = (
    "upload",
    "risk_scoring",
    "decision",
    "packaging",
    "apply_handoff",
)

# Extra evidence stages that are NOT part of the canonical 19 but run at a
# defined position (after the last canonical stage, before risk/decision).
# semantic_assist is the GLM semantic second-opinion; deterministic evidence
# always decides first (see stages/semantic.py).
_AUXILIARY_STAGES = ("semantic_assist",)


class VerificationEngine:
    """Executes the evidence pipeline for one application's documents."""

    def __init__(self, stages: Optional[Dict[str, Stage]] = None, write_apply: bool = False) -> None:
        # write_apply defaults OFF for the engine's direct callers (tests);
        # the v2 router turns it ON so the Applying Agent gate is driven by
        # real verification results.
        self._write_apply = write_apply
        self._stages: Dict[str, Stage] = (
            stages
            if stages is not None
            else {
                FileInspectionStage.name: FileInspectionStage(),
                IdentificationStage.name: IdentificationStage(),
                OcrStage.name: OcrStage(),
                FieldExtractionStage.name: FieldExtractionStage(),
                InternalConsistencyStage.name: InternalConsistencyStage(),
                CrossDocumentIdentityStage.name: CrossDocumentIdentityStage(),
                AcademicLogicStage.name: AcademicLogicStage(),
                VisualForensicsStage.name: VisualForensicsStage(),
                MetadataAnalysisStage.name: MetadataAnalysisStage(),
                QrBarcodeStage.name: QrBarcodeStage(),
                DigitalSignatureStage.name: DigitalSignatureStage(),
                SyntheticContentStage.name: SyntheticContentStage(),
                IssuerVerificationStage.name: IssuerVerificationStage(),
                SemanticAssistStage.name: SemanticAssistStage(),
                FusionStage.name: FusionStage(),
            }
        )
        unknown = set(self._stages) - set(CANONICAL_STAGE_ORDER) - set(_AUXILIARY_STAGES)
        if unknown:
            raise ValueError(f"Unknown stage name(s): {sorted(unknown)}")
        # Cross-document identity registry: appended by the engine after each
        # document's chain completes; read by the crossdoc stage of the NEXT
        # documents. Reset per application run.
        self._identity_registry: List[Dict[str, Any]] = []

    def _stages_for_document(self) -> Dict[str, Stage]:
        """Per-document stage map: the crossdoc stage is bound to the
        current identity registry (earlier documents' identities)."""
        out = dict(self._stages)
        if CrossDocumentIdentityStage.name in out:
            out[CrossDocumentIdentityStage.name] = CrossDocumentIdentityStage(
                registry=self._identity_registry
            )
        return out

    @staticmethod
    def _evidence_items(entries: List[Dict[str, Any]]) -> List[EvidenceItem]:
        """Rehydrate report evidence dicts back into EvidenceItem objects."""
        items: List[EvidenceItem] = []
        for entry in entries:
            if not isinstance(entry, dict) or "kind" not in entry:
                continue
            items.append(
                EvidenceItem(
                    kind=entry["kind"],
                    stage=entry.get("stage", ""),
                    polarity=EvidencePolarity(entry.get("polarity", "neutral")),
                    strength=EvidenceStrength(entry.get("strength", "weak")),
                    detail=entry.get("detail", ""),
                    confidence=float(entry.get("confidence", 1.0)),
                    id=entry.get("id", ""),
                    payload={},
                )
            )
        return items

    @property
    def implemented_stages(self) -> List[str]:
        return [s for s in CANONICAL_STAGE_ORDER if s in self._stages] + [
            s for s in _AUXILIARY_STAGES if s in self._stages
        ]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def run_application(
        self,
        documents: List[DocumentContext],
        required_types: List[str],
        trace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Verify every document, then decide the application-level outcome."""
        started = time.perf_counter()
        trace = trace_id or new_trace_id()
        for ctx in documents:
            ctx.trace_id = trace
        logger.debug(
            "verification start trace=%s documents=%d", trace, len(documents)
        )

        reports: List[Dict[str, Any]] = []
        decisions: Dict[str, DocumentDecision] = {}
        seen_hashes: Dict[str, str] = {}  # sha256 -> doc_type first seen with it
        self._identity_registry = []  # reset per application run

        for ctx in documents:
            report, decision = self._run_document(ctx)

            # Cross-document duplicate detection (deterministic, hash based).
            if ctx.file_hash:
                first = seen_hashes.get(ctx.file_hash)
                if first is not None and first != ctx.declared_type:
                    duplicate = EvidenceItem(
                        kind="duplicate_upload",
                        stage="cross_document_identity",
                        polarity=EvidencePolarity.REFUTES,
                        strength=EvidenceStrength.MODERATE,
                        detail=f"Identical file already uploaded as '{first}'.",
                        payload={"sha256": ctx.file_hash[:12] + "..."},
                    )
                    report["evidence"].append(duplicate.to_dict())
                    decision = self._redecide(report, duplicate)
                elif first is None:
                    seen_hashes[ctx.file_hash] = ctx.declared_type

            reports.append(report)
            # Register this document's identity for the NEXT documents'
            # cross-document matching (only when an identity was extracted).
            identity = ctx.extracted.get("identity")
            if isinstance(identity, dict) and identity.get("name"):
                self._identity_registry.append(identity)
            # Duplicate doc_type: keep the WORST decision so a second
            # clean upload cannot erase an earlier bad verdict.
            existing = decisions.get(ctx.declared_type)
            if existing is None:
                decisions[ctx.declared_type] = decision
            else:
                worst = worst_state([existing.state, decision.state])
                decisions[ctx.declared_type] = (
                    existing if worst == existing.state else decision
                )
                report.setdefault("flags", []).append(
                    "Duplicate doc_type submitted; worst verdict retained."
                )

        application = decide_application(decisions, required_types)

        # Stage 15 -- evidence fusion per document (dedupe + tier summary).
        for report in reports:
            fused = fuse_evidence(self._evidence_items(report["evidence"]))
            report["evidence_fused"] = [e.to_dict() for e in fused["items"]]
            report["tier_summary"] = fused["tier_summary"]

        duration_ms = int((time.perf_counter() - started) * 1000)
        stage_manifest = {
            "implemented": self.implemented_stages,
            "structural": list(_STRUCTURAL_STAGES),
            "not_implemented": [
                s
                for s in CANONICAL_STAGE_ORDER
                if s not in self._stages and s not in _STRUCTURAL_STAGES
            ]
            + [
                s
                for s in _AUXILIARY_STAGES
                if s not in self._stages
            ],
        }

        # Stage 18 -- the verification package (five states + v1 fields).
        university_meta = {}
        for ctx in documents:
            record = ctx.applicant_record or {}
            if isinstance(record.get("university"), dict):
                university_meta = record["university"]
            break
        package = build_verification_package(
            trace_id=trace,
            student_id=documents[0].student_id if documents else "",
            university_id=documents[0].university_id if documents else "",
            university_meta=university_meta,
            required_types=required_types,
            document_reports=reports,
            decisions=decisions,
            application=application,
            pipeline_version=PIPELINE_VERSION,
            stage_manifest=stage_manifest,
            total_duration_ms=duration_ms,
        )

        # Stage 19 -- the Applying Agent handoff (write to apply's store).
        # Disabled in tests via write_apply=False; enabled by default.
        handoff = None
        if documents and self._write_apply:
            handoff = write_apply_documents(
                student_id=documents[0].student_id,
                university_id=documents[0].university_id,
                documents=reports,
                decisions=decisions,
                trace_id=trace,
            )
        package["apply_handoff"] = handoff

        # Keep the raw engine report for tests/debug; the package is the API
        # surface.
        package["_engine_debug"] = {
            "documents": reports,
            "duration_ms": duration_ms,
        }
        return package

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _run_document(
        self, ctx: DocumentContext
    ) -> Tuple[Dict[str, Any], DocumentDecision]:
        stage_results: List[StageResult] = []
        stages = self._stages_for_document()
        execution_order = [s for s in CANONICAL_STAGE_ORDER if s in stages] + [
            s for s in _AUXILIARY_STAGES if s in stages
        ]
        for name in execution_order:
            stage_results.append(safe_run(stages[name], ctx))

        evidence: List[EvidenceItem] = [
            e for result in stage_results for e in result.evidence
        ]
        assessment = assess_risk(evidence)
        hints = [r.state_hint for r in stage_results if r.state_hint is not None]
        failed = [r.stage for r in stage_results if not r.ok and not r.skipped]
        decision = decide_document(evidence, assessment, hints, failed)

        report = {
            "doc_id": ctx.doc_id,
            "doc_type": ctx.declared_type,
            "filename": ctx.filename,
            "trace_id": ctx.trace_id,
            "file_hash": ctx.file_hash,
            "stages": [r.to_dict() for r in stage_results],
            "evidence": [e.to_dict() for e in evidence],
            "risk": assessment.to_dict(),
            "decision": decision.to_dict(),
        }
        return report, decision

    def _redecide(
        self, report: Dict[str, Any], extra: EvidenceItem
    ) -> DocumentDecision:
        """Re-run risk+decision after cross-document evidence is appended."""
        items: List[EvidenceItem] = []
        for entry in report["evidence"]:
            if not isinstance(entry, dict) or "kind" not in entry:
                continue
            if entry.get("id") == extra.id:
                items.append(extra)
                continue
            items.append(
                EvidenceItem(
                    kind=entry["kind"],
                    stage=entry.get("stage", ""),
                    polarity=EvidencePolarity(
                        entry.get("polarity", "neutral")
                    ),
                    strength=EvidenceStrength(entry.get("strength", "weak")),
                    detail=entry.get("detail", ""),
                    confidence=float(entry.get("confidence", 1.0)),
                    id=entry.get("id", ""),
                    payload={},
                )
            )

        assessment = assess_risk(items)
        hints = [
            VerificationState(s["state_hint"])
            for s in report["stages"]
            if s.get("state_hint")
        ]
        decision = decide_document(items, assessment, hints)
        report["risk"] = assessment.to_dict()
        report["decision"] = decision.to_dict()
        return decision
