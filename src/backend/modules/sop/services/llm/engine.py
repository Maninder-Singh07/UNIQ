"""
AI-backed SOP generation and revision.

Each function returns `(draft_fields, error)`:

  - `(dict, None)`  -> AI succeeded, use it.
  - `(None, None)`  -> AI is not configured; caller should use template mode.
                        This is normal operation, not a failure.
  - `(None, str)`   -> AI was attempted and failed; caller should use template
                        mode *and surface the reason to the student.*

That tri-state is intentional: silently degrading from AI to template output
without telling anyone was a defect worth designing against, because the two
produce noticeably different quality.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from ...domain.models import StudentAnswers, UniversityInsights, UniversityTarget
from ...prompts import (
    REVISION_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    build_generation_user_prompt,
    build_revision_user_prompt,
)
from ...utils.logging import get_logger
from ..rules import effective_word_target
from .client import LLMClient, LLMError, LLMNotConfigured, normalize_key_points

logger = get_logger(__name__)

_REQUIRED_KEYS = ["sop_text", "key_points"]


def draft_floor_words(word_target: int) -> int:
    """Hard minimum for a draft to count as a complete SOP.

    A 700-1000 word target must never ship a stub: under 600 words is a
    provider failure, not a draft. Smaller targets scale down.
    """
    if word_target >= 700:
        return 600
    return max(120, int(word_target * 0.8))


def _validate_draft(data: Dict[str, Any], min_words: int) -> Optional[str]:
    """Reject stub/fragment output so failover tries the next provider."""
    raw = data.get("sop_text")
    text = raw.strip() if isinstance(raw, str) else ""
    words = len(text.split())
    if words < min_words:
        return (f"AI returned a stub draft ({words} words, "
                f"minimum {min_words}).")
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    if min_words >= 400:
        if len(paras) < 4:
            return (f"AI returned {len(paras)} paragraph(s); a complete "
                    "SOP needs connected paragraphs.")
        fragment = [p for p in paras if len(p.split()) < 20]
        if len(fragment) > 1:
            return "AI returned fragment paragraphs instead of full prose."
    return None


def generate_sop_with_llm(
    client: LLMClient,
    target: UniversityTarget,
    answers: StudentAnswers,
    insights: UniversityInsights,
    temperature: float = 0.7,
    default_word_target: int = 1000,
    blueprint_dict: Optional[Dict[str, Any]] = None,
    evidence_dict: Optional[Dict[str, Any]] = None,
    guidance_text: Optional[str] = None,
    extra_context_blocks: Optional[List[str]] = None,
    tone: Optional[str] = None,
    outline_sections: Optional[List[str]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Generates a fresh SOP with the LLM."""
    if not client.is_configured:
        return None, None

    word_target = effective_word_target(target, insights, default=default_word_target)
    user_prompt = build_generation_user_prompt(
        target=target.to_dict(),
        answers=answers.to_dict(),
        insights=insights.to_dict(),
        word_target=word_target,
        specific_prompt=target.specific_prompt,
        blueprint_dict=blueprint_dict,
        evidence_dict=evidence_dict,
        guidance_text=guidance_text,
        extra_context_blocks=extra_context_blocks,
        tone=tone,
        outline_sections=outline_sections,
    )

    floor = draft_floor_words(word_target)
    try:
        data = client.complete_json(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=temperature,
            required_keys=_REQUIRED_KEYS,
            validate=lambda d: _validate_draft(d, floor),
        )
    except LLMNotConfigured:
        return None, None
    except Exception as exc:  # noqa: BLE001 - never error-page the student
        logger.warning("llm_generation_failed", extra={"error": str(exc)})
        return None, str(exc)

    raw_text = data.get("sop_text")
    sop_text = raw_text.strip() if isinstance(raw_text, str) else ""
    if not sop_text:
        message = "The AI returned an empty SOP."
        logger.warning("llm_generation_empty")
        return None, message

    return {
        "sop_text": sop_text,
        "key_points": normalize_key_points(data.get("key_points")),
    }, None


def fix_unsupported_claims_with_llm(
    client: LLMClient,
    sop_text: str,
    issue_claims: List[str],
    temperature: float = 0.4,
    min_words: int = 0,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    D3 fact pass: rewrites the SOP removing or safely generalizing the listed
    unsupported claims. Never adds new facts -- removal/softening only.
    Returns the same tri-state contract as generate/revise.
    """
    if not client.is_configured or not issue_claims:
        return None, None

    system_prompt = (
        "You are a careful editor fixing factual integrity in a Statement of Purpose.\n"
        "Rules you must follow:\n"
        "1. Remove or rewrite each listed unsupported claim so the essay makes no "
        "factual assertion that cannot be verified from the rest of the text.\n"
        "2. NEVER replace a removed claim with a new specific fact, name, number, "
        "or organization -- generalize honestly instead (e.g. 'a research lab' -> "
        "'research experience') or drop the sentence.\n"
        "3. Change nothing else: keep the structure, tone, voice, and all other "
        "content intact.\n\n"
        "Return ONLY valid JSON with this exact shape, no markdown fences:\n"
        "{\"sop_text\": \"...\", \"key_points\": []}"
    )
    payload = {
        "sop_text": sop_text,
        "unsupported_claims_to_remove_or_generalize": issue_claims,
    }
    try:
        data = client.complete_json(
            system_prompt=system_prompt,
            user_prompt=(
                "Remove or safely generalize the listed unsupported claims. "
                "Respond with the JSON object described in the system prompt, "
                "nothing else.\n\n" + json.dumps(payload, indent=2)
            ),
            temperature=temperature,
            required_keys=["sop_text"],
            validate=(lambda d: _validate_draft(d, min_words))
            if min_words else None,
        )
    except LLMNotConfigured:
        return None, None
    except Exception as exc:  # noqa: BLE001 - never error-page the student
        logger.warning("llm_fact_fix_failed", extra={"error": str(exc)})
        return None, str(exc)

    _raw = data.get("sop_text")
    fixed_text = _raw.strip() if isinstance(_raw, str) else ""
    if not fixed_text:
        logger.warning("llm_fact_fix_empty")
        return None, "empty result"
    return {"sop_text": fixed_text}, None


def revise_sop_with_llm(
    client: LLMClient,
    current_sop_text: str,
    current_key_points: list,
    feedback: str,
    temperature: float = 0.6,
    min_words: int = 0,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Applies student feedback to an existing draft with the LLM."""
    if not client.is_configured:
        return None, None

    user_prompt = build_revision_user_prompt(
        current_sop_text=current_sop_text,
        current_key_points=list(current_key_points),
        feedback=feedback,
    )

    try:
        data = client.complete_json(
            system_prompt=REVISION_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=temperature,
            required_keys=_REQUIRED_KEYS,
            validate=(lambda d: _validate_draft(d, min_words))
            if min_words else None,
        )
    except LLMNotConfigured:
        return None, None
    except Exception as exc:  # noqa: BLE001 - never error-page the student
        logger.warning("llm_revision_failed", extra={"error": str(exc)})
        return None, str(exc)

    _raw = data.get("sop_text")
    sop_text = _raw.strip() if isinstance(_raw, str) else ""
    if not sop_text:
        logger.warning("llm_revision_empty")
        return None, "The AI returned an empty SOP."

    return {
        "sop_text": sop_text,
        "key_points": normalize_key_points(data.get("key_points")),
    }, None
