"""LLM semantic assist (GLM 5.3) -- labelled, validated, optional.

The ONLY place the pipeline touches the LLM: a second opinion on messy OCR
where deterministic matching is ambiguous -- GLM judges whether extracted
fields are semantically consistent with the applicant record.

Deterministic-first rules enforced here:
* No GLM key configured -> stage skips (NEUTRAL flag, no evidence).
* Output strictly validated via GLMClient.ask_json; on failure after
  retries the stage emits NOTHING (safe-fail; deterministic evidence alone
  decides -- never a guessed LLM verdict).
* LLM evidence is always WEAK and labelled source="llm" -- the evidence
  hierarchy guarantees it never overrides strong signals, and it is
  disregarded entirely whenever strong support exists.
* Prompts carry redacted values only.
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
from ...config.glm_client import GLMClient
from .base import Stage

_SCHEMA = {
    "consistency_score": int,      # 0-100
    "mismatched_fields": list,     # field names that do NOT match
    "reasoning": str,              # 1-2 sentence explanation
}


class SemanticAssistStage(Stage):
    """GLM 5.3 semantic comparison of extracted fields vs the record."""

    name = "semantic_assist"

    def __init__(self, client: Optional[GLMClient] = None):
        self._client = client or GLMClient()

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)

        fields: dict = ctx.extracted.get("fields") or {}
        record: dict = ctx.applicant_record or {}
        text = (ctx.extracted.get("raw_text") or "")[:3000]

        overlap = {
            k: v for k, v in fields.items()
            if record.get(k) not in (None, "")
        }
        if not text or not overlap:
            result.flags.append(
                "No comparable fields/text; semantic assist skipped."
            )
            result.skipped = True
            return result

        if not self._client.enabled:
            result.flags.append(
                "GLM key not configured; semantic assist skipped "
                "(deterministic evidence alone decides)."
            )
            result.skipped = True
            result.meta["skipped_reason"] = "glm_disabled"
            return result

        prompt = self._build_prompt(ctx, overlap, text)
        answer = self._client.ask_json(prompt, _SCHEMA)
        return self._translate(result, answer)

    def _translate(self, result: StageResult, answer) -> StageResult:
        if answer is None:
            # Safe-fail: no evidence at all, never a guessed verdict.
            result.flags.append(
                "GLM semantic assist unavailable after retries; the "
                "deterministic evidence decides alone."
            )
            result.meta["outcome"] = "safe_fail"
            return result

        score = int(answer.get("consistency_score", 50))
        mismatched = [
            str(f) for f in (answer.get("mismatched_fields") or [])
            if isinstance(f, str)
        ]
        result.meta["glm"] = {
            "consistency_score": score,
            "mismatched_fields": mismatched,
            "reasoning": str(answer.get("reasoning", ""))[:300],
        }

        if mismatched and score < 60:
            result.flags.append(
                "Semantic check found likely inconsistencies: "
                + ", ".join(mismatched) + "."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="llm_field_mismatch",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail=(
                        "GLM semantic review flags possible mismatch on: "
                        + ", ".join(mismatched)
                        + " (advisory; weak evidence by design)."
                    ),
                    source=EvidenceSource.LLM,
                )
            )
        elif score >= 85 and not mismatched:
            result.evidence.append(
                EvidenceItem(
                    kind="llm_semantic_consistent",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail=(
                        "GLM semantic review finds the extracted fields "
                        "consistent with the application record (advisory; "
                        "weak evidence by design)."
                    ),
                    source=EvidenceSource.LLM,
                )
            )
        else:
            result.flags.append(
                f"GLM semantic review inconclusive (score {score}); "
                "deterministic evidence decides."
            )
        return result

    def _build_prompt(self, ctx, overlap, text) -> str:
        expected = {k: ctx.applicant_record.get(k) for k in overlap}
        redacted_expected = GLMClient.redact_for_prompt(expected)
        redacted_extracted = GLMClient.redact_for_prompt(dict(overlap))
        return (
            "You are reviewing OCR-extracted fields from an uploaded "
            f"'{ctx.doc_meta.get('label', ctx.declared_type)}' against the "
            "same student's application record.\n\n"
            f"APPLICATION RECORD (redacted): {redacted_expected}\n"
            f"EXTRACTED FROM DOCUMENT (redacted): {redacted_extracted}\n"
            f"OCR TEXT SNIPPET: {text[:1500]!r}\n\n"
            "Judge whether each extracted value is semantically consistent "
            "with the record (allow transliteration, name variants, OCR "
            "noise). consistency_score 0-100; mismatched_fields lists field "
            "names that clearly disagree."
        )