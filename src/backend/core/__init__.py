# Core domain layer package
# Contains pure business logic, independent of any framework

from .models import (
    StudentProfile,
    UniversityProfile,
    ComparisonResult,
    profile_key,
    UNIVERSITY_DB,
)
from .database import (
    UNIVERSITY_SEED,
    COUNTRY_CITIES,
    TOP10_COUNTRIES,
    DATA_VERSION,
)

__all__ = [
    "StudentProfile",
    "UniversityProfile",
    "ComparisonResult",
    "profile_key",
    "UNIVERSITY_DB",
    "UNIVERSITY_SEED",
    "COUNTRY_CITIES",
    "TOP10_COUNTRIES",
    "DATA_VERSION",
]
