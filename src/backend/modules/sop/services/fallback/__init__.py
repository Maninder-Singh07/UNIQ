"""
Offline (no-API-key) SOP engine.

Guarantees the service is never dead weight without an OpenAI key: it can
always produce a complete, honest draft and apply common revisions using
deterministic text rules.
"""

from .generator import generate_sop_fallback
from .reviser import revise_sop_fallback

__all__ = ["generate_sop_fallback", "revise_sop_fallback"]
