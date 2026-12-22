"""
Error type + handler for the Document Verification module.

Mirrors the SOP module's error pattern: a module-specific exception carries a
structured envelope, and a dedicated handler is registered on the host app so
verification failures return a clean 4xx/5xx JSON body instead of falling into
the host's generic 500 catch-all. Registered alongside (never replacing) the
host handler; Starlette resolves handlers by walking the exception MRO and
breaking on the first match, so ``VerifyError`` takes precedence only for
verification errors and everything else still falls through to the host.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import Request
from fastapi.responses import JSONResponse


class VerifyError(Exception):
    """Base error for the verification module."""

    status_code: int = 500
    code: str = "verify_error"

    def __init__(self, message: str, *, details: Optional[Any] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            }
        }


class NotFoundError(VerifyError):
    status_code = 404
    code = "not_found"


class BadRequestError(VerifyError):
    status_code = 400
    code = "bad_request"


def handle_verify_error(request: Request, exc: VerifyError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())
