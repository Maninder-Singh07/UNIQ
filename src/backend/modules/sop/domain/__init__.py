"""Framework-agnostic domain layer: plain dataclasses, no web/UI dependencies."""

from .models import (
    SOPDraft,
    StudentAnswers,
    UniversityInsights,
    UniversityTarget,
)

__all__ = [
    "SOPDraft",
    "StudentAnswers",
    "UniversityInsights",
    "UniversityTarget",
]
