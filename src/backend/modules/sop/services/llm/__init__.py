"""OpenAI-backed generation/revision, isolated behind a small client wrapper."""

from .client import (
    FailoverLLMClient,
    LLMClient,
    LLMError,
    LLMNotConfigured,
    llm_deadline,
)
from .engine import (
    draft_floor_words,
    fix_unsupported_claims_with_llm,
    generate_sop_with_llm,
    revise_sop_with_llm,
)

__all__ = [
    "FailoverLLMClient",
    "LLMClient",
    "LLMError",
    "LLMNotConfigured",
    "draft_floor_words",
    "fix_unsupported_claims_with_llm",
    "generate_sop_with_llm",
    "llm_deadline",
    "revise_sop_with_llm",
]
