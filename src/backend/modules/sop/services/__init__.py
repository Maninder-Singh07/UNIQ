"""
Business logic layer -- framework-agnostic, no FastAPI or Pydantic imports.

`SOPService` is the integration seam: transport layers call it, and nothing
outside this package should reach past it into the engines below.
"""

from .completeness import CompletenessReport, FieldSpec, Importance, list_fields
from .quality import QualityReport, detect_cliches
from .rules import DISCLAIMER, effective_word_target
from .sop_service import GenerationOptions, SOPOutcome, SOPService

__all__ = [
    "DISCLAIMER",
    "CompletenessReport",
    "FieldSpec",
    "GenerationOptions",
    "Importance",
    "QualityReport",
    "SOPOutcome",
    "SOPService",
    "detect_cliches",
    "effective_word_target",
    "list_fields",
]
