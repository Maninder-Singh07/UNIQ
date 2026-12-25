"""
Middleware configuration for FastAPI application.

Handles CORS, error handling, request-body size cap, security
headers, and 422 responses that never echo the submitted input back
(audit leg 2 #20: a 100 KB priorityNote produced a 98 KB 422 echo;
unknown-country notes reflected 500 KB strings).

Security skills (server_side_logic_security + security_guard_scan):
server validates everything itself, upload/body size caps on every
route, no reflected input in error bodies.
"""

import os
import re
from typing import Any, Optional

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# ~256 KB. Legitimate JSON payloads here are a few KB.
MAX_BODY_BYTES = 256 * 1024

# File-upload routes legitimately exceed the JSON cap: document
# verify accepts up to MAX_TOTAL_UPLOAD_BYTES of files (core/security)
# and SOP voice transcription up to 8 MB of audio. A flat 256 KB cap
# 413'd every real transcript PDF / voice answer (lane A fuzz), so
# these exact paths get a higher, still-hard cap enforced by
# streaming count (never buffered whole in memory).
_UPLOAD_CAPS = {
    "/api/v1/verify/verify": None,       # MAX_TOTAL_UPLOAD_BYTES + slack
    "/api/v1/verify/v2/verify": None,    # MAX_TOTAL_UPLOAD_BYTES + slack
    "/api/v1/sop/transcribe": 8 * 1024 * 1024 + 1024 * 1024,
}
_MULTIPART_SLACK = 1024 * 1024


def _upload_cap(path: str) -> Optional[int]:
    key = path.rstrip("/") or "/"
    if key not in _UPLOAD_CAPS:
        return None
    fixed = _UPLOAD_CAPS[key]
    if fixed is not None:
        return fixed
    try:
        total = int(os.getenv("MAX_TOTAL_UPLOAD_BYTES", "") or 50 * 1024 * 1024)
    except ValueError:
        total = 50 * 1024 * 1024
    if total <= 0:
        total = 50 * 1024 * 1024
    return total + _MULTIPART_SLACK


def _first_headers(scope: dict) -> dict:
    """First duplicate header wins, matching Starlette Header reads."""
    headers: dict = {}
    for k, v in scope.get("headers", []):
        headers.setdefault(k.decode("latin-1").lower(),
                           v.decode("latin-1"))
    return headers


class BodySizeLimitMiddleware:
    """Pure-ASGI body cap: 413 past the route's cap, chunked included.

    JSON routes buffer at most 256 KB, then replay downstream.
    Upload routes stream through with a byte counter (no whole-body
    buffering); a declared Content-Length over the cap is rejected
    before downstream runs, and a chunked body that crosses the cap
    mid-stream is cut off and answered 413.
    """

    def __init__(self, app: Any, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET")
        cap = _upload_cap(scope.get("path", "")) or self.max_bytes
        headers = _first_headers(scope)
        declared = headers.get("content-length")
        if declared is not None:
            try:
                declared_len = int(declared)
            except ValueError:
                await self._reject(send, 400, "Bad Request",
                                   "Malformed Content-Length header.")
                return
            if declared_len < 0:
                await self._reject(send, 400, "Bad Request",
                                   "Malformed Content-Length header.")
                return
            if declared_len > cap:
                await self._reject(send, 413, "Request body too large",
                                   self._cap_detail(cap))
                return
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            # GET/HEAD/OPTIONS bodies are not consumed by handlers;
            # the declared-length check above is the cap for them.
            await self.app(scope, receive, send)
            return
        if cap > self.max_bytes:
            await self._stream_capped(scope, receive, send, cap)
            return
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
            if total > cap:
                await self._reject(send, 413, "Request body too large",
                                   self._cap_detail(cap))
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

    async def _stream_capped(self, scope, receive, send, cap: int) -> None:
        total = 0
        exceeded = False
        response_started = False

        async def counting_receive() -> dict:
            nonlocal total, exceeded
            if exceeded:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > cap:
                    exceeded = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: dict) -> None:
            nonlocal response_started
            if exceeded and not response_started:
                # Downstream is reacting to the cut-off stream; answer
                # a clean 413 instead of its parse error.
                if message["type"] == "http.response.start":
                    response_started = True
                    await self._reject(send, 413, "Request body too large",
                                       self._cap_detail(cap))
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        await self.app(scope, counting_receive, guarded_send)

    @staticmethod
    def _cap_detail(cap: int) -> str:
        if cap == MAX_BODY_BYTES:
            return "Request body exceeds the 256 KB limit."
        return f"Request body exceeds the {cap // (1024 * 1024)} MB limit."

    async def _reject(self, send: Any, code: int, error: str,
                      detail: str) -> None:
        import json

        body = json.dumps({"error": error, "detail": detail}).encode()
        await send({"type": "http.response.start", "status": code,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length",
                                 str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class SecurityHeadersMiddleware:
    """Baseline response hardening for a JSON API (lane A fuzz: none
    were set). Existing headers are never overwritten, so routes
    that set their own Cache-Control (SOP no-store) keep it."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                if path.startswith("/api/"):
                    extra.append(
                        (b"content-security-policy",
                         b"default-src 'none'; frame-ancestors 'none'"))
                    extra.append((b"cache-control", b"no-store"))
                if scope.get("scheme") == "https":
                    extra.append(
                        (b"strict-transport-security",
                         b"max-age=31536000; includeSubDomains"))
                headers.extend(h for h in extra if h[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


_ORIGIN_RE = re.compile(r"https?://[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?")


def _cors_origins() -> list:
    """Exact http(s) origins only.

    Drops "*", "null" (credentialed CORS + null origin is readable by
    any sandboxed iframe), wildcards and origins with paths, which
    can never match a real Origin header and only signal a typo.
    """
    raw = os.getenv("CORS_ORIGINS",
                    "http://localhost:3000,http://127.0.0.1:3000")
    origins = [o.strip() for o in raw.split(",")
               if _ORIGIN_RE.fullmatch(o.strip())]
    return origins or ["http://localhost:3000"]


def setup_middleware(app: FastAPI) -> None:
    """Configure all middleware for the application."""

    # Rate limiting (tiered, on by default; see core/ratelimit.py).
    # LIFO: last added is outermost. Body added first so RateLimit
    # wraps it and throttles before 256KB is buffered (loophole P1-4);
    # CORS wraps both so 429/413 responses carry CORS headers the
    # browser can read; security headers outermost so even CORS
    # preflight/429/413 responses are hardened.
    from ..core.ratelimit import RateLimitMiddleware

    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Student-Id", "Authorization"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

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
