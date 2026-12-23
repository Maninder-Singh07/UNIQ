"""
FastAPI dependency injection.

Centralises access to the shared `Settings` singleton and the `SOPService`
instance. Auth is optional: when `settings.api_key` is None, the check is
skipped so local development stays frictionless. When set, every call must
include the `X-API-Key` header.
"""

from __future__ import annotations

import hmac
import os

from fastapi import Depends, Header, HTTPException

from ..config.settings import Settings, get_settings
from ..services.sop_service import SOPService


def get_app_settings() -> Settings:
    """Thin wrapper so FastAPI can resolve Settings as a dependency."""
    return get_settings()


def get_sop_service(
    settings: Settings = Depends(get_app_settings),
) -> SOPService:
    """Creates a fresh SOPService per request (stateless, so no cost)."""
    return SOPService(settings)


def verify_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """
    Validates the optional X-API-Key header.

    When `settings.api_key` is not set, this is a no-op (local dev mode).
    When it *is* set, a missing or wrong key yields a 401 with the standard
    error envelope.
    """
    # Embedded mode: the host app's UNIQ_API_KEY (injected server-side by
    # the Next.js middleware) protects SOP too. Before 23 Dec 2026 only
    # SOP_API_KEY was checked and it is documented to stay unset, which
    # left SOP generation unauthenticated in production.
    expected = [k for k in (settings.api_key, os.getenv("UNIQ_API_KEY")) if k]
    if not expected:
        return  # no auth configured (local demo)
    if not x_api_key or not any(
        hmac.compare_digest(x_api_key, k) for k in expected
    ):
        raise HTTPException(
            status_code=401,
            detail={
                "error": {
                    "code": "unauthorized",
                    "message": "Invalid or missing X-API-Key header.",
                },
                "request_id": None,
            },
        )
