"""Rate limiting middleware (stdlib only, in-process sliding window).

Why this exists: ``ENABLE_RATE_LIMITING`` used to be a dead flag wired to
nothing, so expensive endpoints (SOP/AI generation, document verify/upload,
apply) had no abuse ceiling at all. This middleware wires it for real.

Design / honest caveats:
- ON by default everywhere (``ENABLE_RATE_LIMITING`` unset => on). Set it to
  ``false`` only for local debugging / load tests. A flag that defaults off
  in production is the bug this fixes.
- Limits are per identity per tier over a sliding window (default 60s),
  env-configurable per tier (see ``TIER_ENV`` / .env.example).
- Identity: a *verified* per-user id from ``request.state.user_id`` when an
  auth layer has put one there, otherwise the client IP. It deliberately
  never keys on the shared ``UNIQ_API_KEY`` (every user shares it via the
  Next.js middleware, so that would be one bucket for everyone), nor on
  unverified headers like ``X-Student-Id`` / bearer tokens (rotating fake
  values would bypass the limit).
- Proxy IPs: browsers reach this backend through the Next.js server-side
  rewrite, so without proxy headers the backend sees the *frontend
  server's* IP for every user (one shared bucket). The Render URL is
  also directly reachable, so blindly trusting ``X-Forwarded-For``
  (``RATE_LIMIT_TRUST_PROXY=true``) would let direct attackers spoof a
  fresh IP per request. Instead (23 Dec 2026) the Next.js middleware
  strips any client-supplied ``X-Uniq-Client-Ip``, sets it from the
  platform-observed client IP, and injects the shared ``X-API-Key``;
  this middleware trusts ``X-Uniq-Client-Ip`` ONLY when that key matches
  the configured ``UNIQ_API_KEY`` (constant-time). Direct callers
  without the key are bucketed by socket IP and cannot spoof.
  ``RATE_LIMIT_TRUST_PROXY=true`` remains as an explicit opt-in for
  deployments where the backend is reachable *only* through a trusted
  proxy; keep it OFF on Render.
- In-memory = per-process. With multiple workers/instances each process
  enforces its own copy of the limit (effective limit multiplies by worker
  count). A shared store (e.g. Redis) is the future fix for multi-instance
  deploys; until then run one worker or accept the multiplication.
- Memory-bounded: at most ``RATE_LIMIT_MAX_KEYS`` buckets are kept; expired
  buckets are swept and, under IP-spraying, the oldest buckets are evicted.
"""
from __future__ import annotations

import ipaddress
import json
import math
import os
import threading
import time
from collections import OrderedDict, deque
from typing import Deque, Dict, Optional, Tuple

# Tier -> (env var, default requests per window)
TIER_ENV: Dict[str, Tuple[str, int]] = {
    # AI/LLM generation: each hit can burn provider quota/money.
    "ai": ("RATE_LIMIT_AI_PER_MINUTE", 10),
    # Document verify/upload: OCR/CPU heavy, large bodies. 20/min still
    # caps OCR abuse hard (a real student uploads a document set once)
    # without breaking legitimate retries / the test suite.
    "upload": ("RATE_LIMIT_UPLOAD_PER_MINUTE", 20),
    # Apply pipeline + other state-changing writes.
    "write": ("RATE_LIMIT_WRITE_PER_MINUTE", 30),
    # Search/ranking/comparison compute (no external quota).
    "search": ("RATE_LIMIT_SEARCH_PER_MINUTE", 60),
    # Cheap reads.
    "read": ("RATE_LIMIT_READ_PER_MINUTE", 300),
    # First-party aggregate analytics beacons (cheap, but a beacon
    # endpoint must not become an unbounded counter-inflation hose).
    "analytics": ("RATE_LIMIT_ANALYTICS_PER_MINUTE", 60),
}

# Exact health paths only: a "/health" suffix exemption let any
# POST .../health skip limiting entirely (lane A fuzz).
_EXEMPT_PATHS = {
    "/docs", "/redoc", "/openapi.json", "/favicon.ico",
    "/api/health", "/api/v1/sop/health", "/api/v1/verify/health",
    "/api/v1/verify/v2/health", "/api/v1/apply/health",
    "/api/v1/free-wins/health",
}

_AI_PATHS = (
    "/api/v1/sop/generate",
    "/api/v1/sop/revise",
    "/api/v1/sop/interview/",
    "/api/v1/sop/evidence",
    "/api/v1/sop/critique",
    "/api/v1/sop/factcheck",
    "/api/v1/sop/evidence-check",
    "/api/v1/sop/transcribe",
)
_UPLOAD_PATHS = (
    "/api/v1/verify/verify",
    "/api/v1/verify/v2/verify",
    "/api/v1/verify/v2/application-package",
)
_SEARCH_PATHS = (
    "/api/search",
    "/api/rerank",
    "/api/compare",
    "/api/validate",
    "/api/university/",
    # Phase 3 match-score compute (POST /api/universities/{id}/match-score).
    "/api/universities/",
    "/api/v1/sop/requirements",
    "/api/v1/readiness",
    "/api/v1/scholarships/match",
    "/api/v1/applications/evaluate",
)


def classify(method: str, path: str) -> Optional[str]:
    """Return the rate-limit tier for a request, or None if exempt."""
    method = (method or "GET").upper()
    if method == "OPTIONS":
        return None
    if path in _EXEMPT_PATHS:
        return None
    # Phase 3 university search is a GET but does catalogue compute;
    # it belongs in the search tier, not the cheap-read tier.
    if path == "/api/universities/search":
        return "search"
    # Phase 3 chatbot: may call an AI provider, so it shares the
    # strict AI tier (default 10/min) even though the deterministic
    # path is cheap. Exact path only, no prefix siblings.
    if path == "/api/chat" and method == "POST":
        return "ai"
    if path == "/api/analytics/events" and method == "POST":
        return "analytics"
    if method in ("GET", "HEAD"):
        return "read"
    # State-changing / compute requests below.
    if any(path.startswith(p) for p in _AI_PATHS):
        return "ai"
    if any(path.startswith(p) for p in _UPLOAD_PATHS) or path.endswith("/document-check"):
        return "upload"
    if any(path.startswith(p) for p in _SEARCH_PATHS):
        return "search"
    return "write"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("true", "1", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


def rate_limiting_enabled() -> bool:
    return _env_bool("ENABLE_RATE_LIMITING", True)


def tier_limit(tier: str) -> int:
    env_name, default = TIER_ENV[tier]
    return _env_int(env_name, default)


def window_seconds() -> int:
    return _env_int("RATE_LIMIT_WINDOW_SECONDS", 60)


class SlidingWindowLimiter:
    """Thread-safe sliding-window counter with a bounded number of keys."""

    def __init__(self, max_keys: int = 10000) -> None:
        self._buckets: "OrderedDict[Tuple[str, str], Deque[float]]" = OrderedDict()
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._since_sweep = 0

    def check(self, tier: str, identity: str, limit: int, window: float,
              now: Optional[float] = None) -> Tuple[bool, int, float]:
        """Record a hit. Returns (allowed, remaining, retry_after_seconds)."""
        now = time.monotonic() if now is None else now
        key = (tier, identity)
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                max_keys = _env_int("RATE_LIMIT_MAX_KEYS", self._max_keys)
                # Reserve one slot for the overflow bucket so the
                # store never exceeds max_keys buckets in total.
                threshold = max_keys - 1 if max_keys > 1 else 0
                if len(self._buckets) >= threshold:
                    self._sweep_expired(now, window)
                if len(self._buckets) >= threshold:
                    # Full of still-active buckets. Evicting one would
                    # reset that identity's limit (IP-spray reset,
                    # lane A fuzz), so new identities share one
                    # overflow bucket per tier until space frees up.
                    key = (tier, "\x00overflow")
                    bucket = self._buckets.get(key)
                if bucket is None:
                    bucket = deque()
                    self._buckets[key] = bucket
            else:
                self._buckets.move_to_end(key)
            cutoff = now - window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1.0, bucket[0] + window - now)
                self._maybe_sweep(now, window)
                return False, 0, retry_after
            bucket.append(now)
            remaining = max(0, limit - len(bucket))
            self._maybe_sweep(now, window)
            return True, remaining, 0.0

    def _sweep_expired(self, now: float, window: float) -> None:
        """Drop expired buckets only (caller holds lock).

        Active buckets are never evicted: eviction under IP-spraying
        reset the evicted identity's limit (lane A fuzz). Overflow
        sharing in check() bounds memory instead.
        """
        cutoff = now - window
        expired = [k for k, b in self._buckets.items()
                   if not b or b[-1] <= cutoff]
        for k in expired:
            del self._buckets[k]

    def _maybe_sweep(self, now: float, window: float) -> None:
        self._since_sweep += 1
        max_keys = _env_int("RATE_LIMIT_MAX_KEYS", self._max_keys)
        if self._since_sweep < 256 and len(self._buckets) <= max_keys:
            return
        self._since_sweep = 0
        self._sweep_expired(now, window)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._since_sweep = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._buckets)


# One limiter per process (see multi-worker caveat in module docstring).
limiter = SlidingWindowLimiter()


def reset_rate_limits() -> None:
    """Clear all buckets. For tests; not exposed over HTTP."""
    limiter.reset()


def _valid_ip(value: str) -> Optional[str]:
    value = (value or "").strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def _has_valid_api_key(headers: Dict[str, str]) -> bool:
    # Shared bytes-based compare: str compare_digest raises TypeError
    # on non-ASCII header bytes and crashed this middleware (500 on
    # every route) in lane A fuzz.
    from .security import api_key_matches

    return api_key_matches(headers.get("x-api-key", ""))


def _first_headers(scope) -> Dict[str, str]:
    """Header dict where the FIRST occurrence wins.

    FastAPI/Starlette Header params read the first duplicate, while a
    plain dict comprehension keeps the last; that mismatch let a
    request carry a wrong first X-API-Key (auth view) and a valid
    last one (rate-limit view) to spoof X-Uniq-Client-Ip identity.
    """
    headers: Dict[str, str] = {}
    for k, v in scope.get("headers", []):
        headers.setdefault(k.decode("latin-1").lower(),
                           v.decode("latin-1"))
    return headers


def _identity(scope) -> str:
    state = scope.get("state") or {}
    user_id = state.get("user_id")
    if user_id:
        return f"user:{user_id}"
    headers = _first_headers(scope)
    # Proxy-shared-secret path: only the Next.js server knows the key, and
    # it overwrites X-Uniq-Client-Ip from the platform-observed client IP
    # (frontend/src/middleware.ts), so this cannot be spoofed by browsers
    # or by direct callers to the backend URL.
    if _has_valid_api_key(headers):
        client_ip = _valid_ip(headers.get("x-uniq-client-ip", ""))
        if client_ip:
            return f"ip:{client_ip}"
    if _env_bool("RATE_LIMIT_TRUST_PROXY", False):
        forwarded = headers.get("x-forwarded-for", "")
        if forwarded.strip():
            # First entry is the original client as seen by the proxy.
            client_ip = _valid_ip(forwarded.split(",")[0])
            if client_ip:
                return f"ip:{client_ip}"
        real_ip = _valid_ip(headers.get("x-real-ip", ""))
        if real_ip:
            return f"ip:{real_ip}"
    client = scope.get("client")
    return f"ip:{client[0]}" if client else "ip:unknown"


class RateLimitMiddleware:
    """Pure ASGI middleware: no body buffering, safe for large uploads."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or not rate_limiting_enabled():
            await self.app(scope, receive, send)
            return
        tier = classify(scope.get("method", "GET"), scope.get("path", ""))
        if tier is None:
            await self.app(scope, receive, send)
            return
        limit = tier_limit(tier)
        window = float(window_seconds())
        allowed, remaining, retry_after = limiter.check(
            tier, _identity(scope), limit, window)
        reset_in = int(math.ceil(retry_after)) if not allowed else int(window)
        rate_headers = [
            (b"x-ratelimit-limit", str(limit).encode()),
            (b"x-ratelimit-remaining", str(remaining).encode()),
            (b"x-ratelimit-reset", str(reset_in).encode()),
        ]
        if not allowed:
            retry = int(math.ceil(retry_after))
            body = json.dumps({
                "error": "Too many requests",
                "detail": (
                    f"Rate limit exceeded for {tier} endpoints "
                    f"({limit} requests per {int(window)} seconds). "
                    f"Retry after {retry} seconds."
                ),
            }).encode()
            await send({
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(retry).encode()),
                ] + rate_headers,
            })
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                headers.extend(h for h in rate_headers if h[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
