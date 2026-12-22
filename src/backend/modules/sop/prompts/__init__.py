"""
LLM prompt templates, isolated from the code that calls them.

Prompts are the highest-leverage, most quality-sensitive part of this service,
so they live in their own layer rather than being buried in service logic.
Both system prompts are byte-identical to the original implementation.
"""

from .generation import (
    GENERATION_PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_generation_user_prompt,
)
from .revision import (
    REVISION_PROMPT_VERSION,
    REVISION_SYSTEM_PROMPT,
    build_revision_user_prompt,
)

__all__ = [
    "GENERATION_PROMPT_VERSION",
    "REVISION_PROMPT_VERSION",
    "REVISION_SYSTEM_PROMPT",
    "SYSTEM_PROMPT",
    "build_generation_user_prompt",
    "build_revision_user_prompt",
]
