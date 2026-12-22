"""OpenAI-backed generation/revision, isolated behind a small client wrapper."""

from .client import LLMClient, LLMError, LLMNotConfigured
from .engine import (
    fix_unsupported_claims_with_llm,
    generate_sop_with_llm,
    revise_sop_with_llm,
)

__all__ = [
    "LLMClient",
    "LLMError",
    "LLMNotConfigured",
    "fix_unsupported_claims_with_llm",
    "generate_sop_with_llm",
    "revise_sop_with_llm",
]
