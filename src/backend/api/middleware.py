"""
Middleware configuration for FastAPI application.

Handles CORS, error handling, request-body size cap, and 422
responses that never echo the submitted input back (audit leg 2 #20:
a 100 KB priorityNote produced a 98 KB 422 echo; unknown-country
notes reflected 500 KB strings).

Security skills (server_side_logic_security + security_guard_scan):
server validates everything itself, upload/body size caps on every
route, no reflected input in error bodies.
"""

import os
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# ~256 KB. Legitimate JSON payloads here are a few KB; document/SOP
# routes are beta-gated and their text payloads fit comfortably.
MAX_BODY_BYTES = 256 * 1024


class BodySizeLimitMiddleware:
    """Pure-ASGI body cap: 413 past MAX_BODY_BYTES, chunked included.

    Buffers at most the cap, then replays the body downstream, so a
    huge or endless body can never be read fully into memory.
    """

    def __init__(self, app: Any, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") not in (
                "POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}
        declared = headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > self.max_bytes:
                    await self._reject(send)
                    return
            except ValueError:
                pass  # malformed length: fall through to streaming cap
        chunks = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body = message.get("body", b"")
            total += len(body)
            if total > self.max_bytes:
                await self._reject(send)
                return
            chunks.append(body)
            if not message.get("more_body"):
                break
        replayed = False

        async def replay() -> dict:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request",
                        "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    async def _reject(self, send: Any) -> None:
        body = (b'{"error":"Request body too large","detail":"Request body '
                b'exceeds the 256 KB limit."}')
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length",
                                 str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def setup_middleware(app: FastAPI) -> None:
    """Configure all middleware for the application."""

    # Rate limiting (tiered, on by default; see core/ratelimit.py).
    # Added before CORS so CORS stays outermost and 429/413 responses
    # still carry CORS headers the browser can read.
    from ..core.ratelimit import RateLimitMiddleware

    # LIFO: last added is outermost. Body added first so RateLimit
    # wraps it and throttles before 256KB is buffered (loophole P1-4).
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RateLimitMiddleware)

    # CORS configuration
    cors_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    origins_list = [o.strip() for o in cors_origins.split(",")
                    if o.strip() and o.strip() != "*"] or ["http://localhost:3000"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Student-Id", "Authorization"],
    )

    # 422 without input echo: keep type/loc/msg only, drop `input`,
    # `ctx` and `url` so submitted values are never reflected and
    # error bodies stay small whatever was sent.
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
            request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = [{"type": e.get("type"),
                   "loc": [str(part)[:80] for part in e.get("loc", ())],
                   "msg": str(e.get("msg", "Invalid value"))[:300]}
                  for e in exc.errors()[:20]]
        return JSONResponse(status_code=422, content={"detail": detail})

    # Global exception handler
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Catch-all exception handler for unhandled errors."""
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "Internal server error",
                "detail": str(exc) if os.getenv("DEBUG", "false").lower() == "true" else "An unexpected error occurred"
            }
        )
