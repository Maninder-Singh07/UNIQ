"""Verify-module services shared by the v1 and v2 verification surfaces."""

from .university_catalogue import (
    GENERIC_ID_PREFIX,
    GENERIC_REGISTRY_KEY,
    GENERIC_REGISTRY_NAME,
    GENERIC_REQUIRED_DOCUMENTS,
    resolve_university,
)

__all__ = [
    "GENERIC_ID_PREFIX",
    "GENERIC_REGISTRY_KEY",
    "GENERIC_REGISTRY_NAME",
    "GENERIC_REQUIRED_DOCUMENTS",
    "resolve_university",
]
