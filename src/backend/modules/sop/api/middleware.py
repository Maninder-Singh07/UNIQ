"""
ASGI middleware for request-ID propagation and CORS.

The request ID is generated once per incoming request and stored in a
`contextvars.ContextVar` so every log line, every downstream call, and every
error response shares the same identifier. A caller can pass its own ID in
the `X-Request-ID` header; if absent, one is generated here.

Note: in embedded mode this middleware is NOT registered on the host app
(the host runs its own middleware in ``src/backend/api/middleware.py``); the
``set_request_id`` / ``get_request_id`` accessors below are still used by the
SOP error handlers, so this module is imported for those, not for the
middleware class itself.
"""

from __future__ import annotations

import uuid
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from ..utils.logging import set_request_id


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Extracts or generates a request ID and attaches it to the context."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = request.headers.get("X-Request-ID") or f"req-{uuid.uuid4().hex[:12]}"
        set_request_id(request_id)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
