"""
Structured error handling.

Every error the API surface can produce flows through the handler registered
here. The JSON envelope is always:

    {
      "error": {
        "code": "validation_error",
        "message": "Human-readable summary",
        "details": [...]            // optional, structured context
      },
      "request_id": "req-abc-123"  // propagated from middleware
    }

Callers never see raw Python tracebacks, 500s without context, or
framework-level error pages.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError

from ..utils.logging import get_logger, get_request_id

logger = get_logger(__name__)


# ── Custom domain exceptions ─────────────────────────────────────────────


class SOPError(Exception):
    """Base class for SOP-specific errors."""

    status_code: int = 500
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: Optional[str] = None,
        details: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        self.message = message or self.__class__.message
        self.details = details
        super().__init__(self.message)


class NotFoundError(SOPError):
    status_code = 404
    code = "not_found"
    message = "The requested resource was not found."


class RateLimitError(SOPError):
    status_code = 429
    code = "rate_limited"
    message = "Too many requests. Please try again shortly."


# ── JSON response builder ────────────────────────────────────────────────


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Optional[List[Dict[str, Any]]] = None,
    request_id: Optional[str] = None,
) -> JSONResponse:
    """Builds the standard error envelope."""
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
            },
            "request_id": request_id,
        },
    )


# ── Exception handlers (registered in main.py) ──────────────────────────


async def handle_sop_error(request: Request, exc: SOPError) -> JSONResponse:
    request_id = get_request_id()
    # NB: "message" is a reserved LogRecord attribute -- passing it via `extra`
    # raises KeyError inside logging, so the key is named error_message.
    logger.warning(
        "sop_error",
        extra={"code": exc.code, "error_message": exc.message},
    )
    return error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        request_id=request_id,
    )


async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    request_id = get_request_id()
    details = []
    for error in exc.errors():
        loc = " -> ".join(str(x) for x in error.get("loc", []))
        details.append({"location": loc, "message": error.get("msg", "")})
    logger.info(
        "validation_error",
        extra={"details": details},
    )
    return error_response(
        status_code=422,
        code="validation_error",
        message="One or more fields in the request body are invalid.",
        details=details,
        request_id=request_id,
    )


async def handle_unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    request_id = get_request_id()
    logger.exception("unhandled_error")
    return error_response(
        status_code=500,
        code="internal_error",
        message="An unexpected error occurred. Please try again or contact support.",
        request_id=request_id,
    )
