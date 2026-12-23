"""
Middleware configuration for FastAPI application.

Handles CORS, error handling, and other cross-cutting concerns.
"""

import os
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse


def setup_middleware(app: FastAPI) -> None:
    """Configure all middleware for the application."""

    # Rate limiting (tiered, on by default; see core/ratelimit.py).
    # Added before CORS so CORS stays outermost and 429 responses still
    # carry CORS headers the browser can read.
    from ..core.ratelimit import RateLimitMiddleware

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
