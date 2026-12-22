"""Stage 14 -- issuer verification via authority adapters.

Translates :class:`IssuerResult` statuses onto evidence with explicit
strengths (the evidence hierarchy's strong tier):
* confirmed            -> STRONG support (authoritative record exists)
* no_record            -> MODERATE refute (registries lag; not proof of
                          forgery on its own)
* unreachable/unsupported/student_action -> NEUTRAL (adapter gaps and human
                          gates are never fraud signals)

The hash comparison from the registry record is included in the payload but
deliberately NOT treated as refuting when it differs -- re-photographed or
re-scanned genuine documents never byte-match the pristine registry copy.
"""

from __future__ import annotations

from typing import Optional

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceSource,
    EvidenceStrength,
    StageResult,
)
from ...issuers import BaseIssuerAdapter, IssuerRequest, get_adapter
from .base import Stage


class IssuerVerificationStage(Stage):
    """Ask the registered authority adapter about this document."""

    name = "issuer_verification"

    def __init__(self, adapter: Optional[BaseIssuerAdapter] = None):
        # Adapter injectable for tests; default resolves by registry key.
        self._adapter = adapter

    def _adapter_for(self, ctx: DocumentContext) -> BaseIssuerAdapter:
        if self._adapter is not None:
            return self._adapter
        # The university's registry key travels on the applicant record
        # (injected by the v2 router); unknown -> generic fallback adapter.
        registry_key = (
            ctx.applicant_record.get("registry")
            if isinstance(ctx.applicant_record, dict)
            else None
        ) or "generic"
        return get_adapter(str(registry_key))

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        adapter = self._adapter_for(ctx)

        request = IssuerRequest(
            registry_key=adapter.registry_key,
            student_id=ctx.student_id,
            doc_type=ctx.declared_type,
            file_path=ctx.file_path,
            file_hash=ctx.file_hash,
            extracted_fields=ctx.extracted.get("fields") or {},
        )

        try:
            issuer_result = adapter.verify(request)
        except Exception as exc:  # adapter bugs are contained, never fatal
            result.flags.append(
                f"Issuer adapter raised ({exc}); treated as unreachable."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="issuer_adapter_error",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail=(
                        "The authority adapter failed; no external "
                        "verification was performed."
                    ),
                )
            )
            return result

        result.meta["issuer"] = issuer_result.to_dict()
        result.meta["adapter_is_mock"] = issuer_result.is_mock
        if issuer_result.is_mock:
            result.flags.append(
                f"Answered by the MOCK {issuer_result.registry_name} adapter "
                "(demo data, not authoritative)."
            )

        if issuer_result.status == "confirmed":
            self._confirmed(result, issuer_result)
        elif issuer_result.status == "no_record":
            self._no_record(result, issuer_result)
        else:
            self._gap(result, issuer_result)
        return result

    def _gap(self, result, issuer_result) -> None:
        # unreachable / unsupported / student_action -> neutral gaps.
        result.flags.append(issuer_result.detail)
        if issuer_result.status == "student_action":
            result.meta["action_hint"] = issuer_result.action_hint
        result.evidence.append(
            EvidenceItem(
                kind=f"issuer_{issuer_result.status}",
                stage=self.name,
                polarity=EvidencePolarity.NEUTRAL,
                strength=EvidenceStrength.WEAK,
                detail=issuer_result.detail,
                source=EvidenceSource.ISSUER_ADAPTER,
            )
        )

    def _confirmed(self, result, issuer_result) -> None:
        detail = (
            f"{issuer_result.registry_name} holds a matching record for "
            "this applicant and document."
        )
        if issuer_result.issued_date:
            detail += f" Issued {issuer_result.issued_date}."
        if issuer_result.is_mock:
            detail += " (mock adapter -- demo data, not authoritative)"
        result.evidence.append(
            EvidenceItem(
                kind="issuer_record_confirmed",
                stage=self.name,
                polarity=EvidencePolarity.SUPPORTS,
                # Mock/demo adapters must never produce STRONG support:
                # a forged document matching demo data is not proof.
                strength=(EvidenceStrength.WEAK if issuer_result.is_mock
                          else EvidenceStrength.STRONG),
                confidence=0.95 if not issuer_result.is_mock else 0.5,
                detail=detail,
                source=EvidenceSource.ISSUER_ADAPTER,
                payload={
                    "registry": issuer_result.registry_name,
                    "is_mock": issuer_result.is_mock,
                    "hash_matches": issuer_result.hash_matches,
                },
            )
        )
        # A byte-hash mismatch is EXPECTED for re-photographed genuine
        # documents: advisory only, never refuting (v1 behaviour kept).
        if issuer_result.hash_matches is False:
            result.flags.append(
                "Uploaded file does not byte-match the registry's pristine "
                "copy (expected for photographs/re-scans; real deployments "
                "compare document tokens)."
            )

    def _no_record(self, result, issuer_result) -> None:
        result.flags.append(issuer_result.detail)
        result.evidence.append(
            EvidenceItem(
                kind="issuer_no_record",
                stage=self.name,
                # Mock registry absence is not evidence against a real
                # student (they are never in demo data) -> neutral.
                polarity=(EvidencePolarity.NEUTRAL if issuer_result.is_mock
                          else EvidencePolarity.REFUTES),
                strength=(EvidenceStrength.WEAK if issuer_result.is_mock
                          else EvidenceStrength.MODERATE),
                confidence=0.6,
                detail=(
                    f"{issuer_result.registry_name} holds no record for this "
                    "applicant/document. Registries can lag, so this alone "
                    "is not proof of forgery."
                )
                + (
                    " (mock adapter -- demo data)"
                    if issuer_result.is_mock
                    else ""
                ),
                source=EvidenceSource.ISSUER_ADAPTER,
                payload={"registry": issuer_result.registry_name},
            )
        )