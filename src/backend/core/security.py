"""Shared security helpers: ID validation, safe paths, SSRF guard,
upload caps + magic-byte checks, optional API-key auth.

Auth model (documented, demo-compatible):
- If env ``UNIQ_API_KEY`` (or legacy ``SOP_API_KEY``) is set, every
  protected endpoint requires header ``X-API-Key`` matching it
  (constant-time compare); missing/wrong -> 401 (default-deny).
- If no key is configured, auth is a no-op so the local demo flow
  keeps working. NEVER expose the backend publicly without setting
  ``UNIQ_API_KEY`` -- there is no per-user account system yet, so the
  key is a shared service credential, and student_id ownership is
  enforced only as: when a caller sends ``X-Student-Id`` it must match
  the student_id being accessed (mismatch -> 403).
"""
from __future__ import annotations

import hmac
import ipaddress
import os
import re
import socket
from pathlib import Path
from typing import BinaryIO, Optional
from urllib.parse import urlparse

from fastapi import Header, HTTPException

# fullmatch anchor: "$" also matches before a trailing newline, so
# valid_id("abc\n") used to pass (lane A fuzz) and mint files/ids with
# embedded newlines.
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def _env_positive_int(name: str, default: int) -> int:
    # A malformed env value must not crash import (boot DoS).
    try:
        value = int(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


MAX_UPLOAD_BYTES = _env_positive_int("MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
MAX_UPLOAD_FILES = _env_positive_int("MAX_UPLOAD_FILES", 10)
MAX_TOTAL_UPLOAD_BYTES = _env_positive_int(
    "MAX_TOTAL_UPLOAD_BYTES", 50 * 1024 * 1024
)

# Magic-byte signatures per allowed extension.
_MAGIC = {
    ".pdf": [b"%PDF-"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],  # + WEBP at offset 8, checked below
    ".bmp": [b"BM"],
    ".tiff": [b"II*\x00", b"MM\x00*"],
    ".tif": [b"II*\x00", b"MM\x00*"],
}


class UploadTooLarge(Exception):
    pass


class UploadTypeMismatch(Exception):
    pass


def valid_id(value: str) -> bool:
    return (isinstance(value, str) and bool(value)
            and _ID_RE.fullmatch(value) is not None)


def require_valid_id(value: str, field: str = "student_id") -> str:
    if not valid_id(value or ""):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {field}: must match [A-Za-z0-9_-] (max 128 chars).",
        )
    return value


def safe_join(base: str | Path, *parts: str) -> Path:
    """Join parts under base; raise ValueError if result escapes base."""
    base_path = Path(base).resolve()
    candidate = (base_path / Path(*parts)).resolve()
    if candidate != base_path and base_path not in candidate.parents:
        raise ValueError("path escapes base directory")
    return candidate


def id_file_path(base: str | Path, ident: str, suffix: str = ".json") -> Optional[Path]:
    """Path for an id-named file, or None if the id is unsafe."""
    if not valid_id(ident or ""):
        return None
    try:
        return safe_join(base, f"{ident}{suffix}")
    except ValueError:
        return None


def _ip_is_public(ip) -> bool:
    """True only for globally routable unicast IPs.

    ``is_private`` alone is not enough (lane A fuzz): CGNAT
    100.64.0.0/10 reports is_private=False, and IPv4-mapped / 6to4 /
    Teredo IPv6 forms can embed a private IPv4. ``is_global`` follows
    the IANA special-purpose registries; embedded IPv4s are unwrapped
    and checked too.
    """
    embedded = [getattr(ip, "ipv4_mapped", None),
                getattr(ip, "sixtofour", None)]
    teredo = getattr(ip, "teredo", None)
    if teredo:
        embedded.extend(teredo)  # (server, client) tuple
    # NAT64 well-known / local-use prefixes embed the IPv4 in the low
    # 32 bits (64:ff9b::a9fe:a9fe == 169.254.169.254) yet report
    # is_global=True.
    if isinstance(ip, ipaddress.IPv6Address) and (
            ip in ipaddress.ip_network("64:ff9b::/96")
            or ip in ipaddress.ip_network("64:ff9b:1::/48")):
        embedded.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    for inner in embedded:
        if inner is not None and not _ip_is_public(inner):
            return False
    return bool(ip.is_global) and not ip.is_multicast


def is_public_http_url(url: str) -> bool:
    """True only for http(s) URLs whose host resolves exclusively to
    public IPs (blocks loopback/private/link-local/reserved/metadata).

    Caveat for callers: this resolves DNS at check time; a fetcher
    that re-resolves later is still exposed to DNS rebinding. Pin the
    validated IP (and TLS SNI/hostname) when fetching, and re-validate
    every redirect target.
    """
    if not isinstance(url, str):
        return False
    url = url.strip()
    if len(url) > 2048 or not re.fullmatch(r"https?://[^\s]+", url, re.IGNORECASE):
        return False
    host = urlparse(url).hostname
    if not host:
        return False
    host = host.rstrip(".").lower()
    if (host == "localhost" or host.endswith(".localhost")
            or host.endswith(".local") or host.endswith(".internal")):
        return False
    # Literal IP hosts: check directly without DNS.
    try:
        return _ip_is_public(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if ip in ipaddress.ip_network("198.18.0.0/15"):
            continue  # sandbox DNS benchmarking range, not internal
        if not _ip_is_public(ip):
            return False
    return True


def check_magic(ext: str, head: bytes) -> bool:
    sigs = _MAGIC.get(ext.lower())
    if sigs is None:
        return False
    if ext.lower() == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return any(head.startswith(sig) for sig in sigs)


def save_upload_capped(src: BinaryIO, dst_path: str, ext: str,
                       max_bytes: Optional[int] = None) -> int:
    """Stream src to dst_path with hard cap + magic-byte check.

    Raises UploadTooLarge (>max_bytes, partial file removed by caller)
    or UploadTypeMismatch (content does not match extension).
    Returns bytes written."""
    if max_bytes is None:
        max_bytes = _env_positive_int("MAX_UPLOAD_BYTES", MAX_UPLOAD_BYTES)
    if max_bytes <= 0:
        raise UploadTooLarge("Uploads are disabled (size limit is zero).")
    total = 0
    head = b""
    try:
        with open(dst_path, "wb") as out:
            while True:
                chunk = src.read(65536)
                if not chunk:
                    break
                if len(head) < 16:
                    # Streams may return short reads; accumulate the
                    # magic prefix instead of judging chunk #1 alone.
                    head += chunk[:16 - len(head)]
                    if len(head) >= 16 and not check_magic(ext, head):
                        raise UploadTypeMismatch(
                            f"File content does not match extension '{ext}'."
                        )
                total += len(chunk)
                if total > max_bytes:
                    raise UploadTooLarge(
                        f"File exceeds {max_bytes // (1024 * 1024)} MB limit."
                    )
                out.write(chunk)
        if total == 0:
            raise UploadTypeMismatch("Empty file.")
        if len(head) < 16 and not check_magic(ext, head):
            raise UploadTypeMismatch(
                f"File content does not match extension '{ext}'."
            )
    except Exception:
        # Never leave a partial/rejected file behind for a later stage
        # to pick up (callers also clean up; this makes it unconditional).
        try:
            os.unlink(dst_path)
        except OSError:
            pass
        raise
    return total


def _configured_api_key() -> Optional[str]:
    return os.getenv("UNIQ_API_KEY") or os.getenv("SOP_API_KEY") or None


def api_key_matches(supplied: Optional[str]) -> bool:
    """Constant-time check of a supplied key against the configured one.

    Compares bytes: hmac.compare_digest on str raises TypeError for
    non-ASCII input, so a raw ``X-API-Key: caf\\xe9`` header used to
    crash the rate-limit middleware with a 500 on every route
    (lane A fuzz). Shared by require_api_key and core/ratelimit so
    both layers judge the same header value the same way.
    """
    expected = _configured_api_key()
    if not expected or not supplied:
        return False
    return hmac.compare_digest(
        supplied.encode("utf-8", "surrogatepass"),
        expected.encode("utf-8", "surrogatepass"),
    )


def require_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    """Default-deny when a key is configured; no-op in local demo mode."""
    if not _configured_api_key():
        return
    if not api_key_matches(x_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header.")


def check_ownership(
    student_id: str,
    x_student_id: Optional[str] = Header(default=None, alias="X-Student-Id"),
) -> None:
    """Ownership check, fail closed (batch 3).

    The old version passed when X-Student-Id was absent and trusted a
    self-asserted header. It has no route callers today; when wired,
    identity must come from require_user_id (verified JWT sub), and
    this helper only compares that verified id with the owner.
    """
    if not x_student_id or x_student_id != student_id:
        raise HTTPException(status_code=403, detail="Student identity does not match resource owner.")


_jwks_clients: dict = {}


def current_user_id(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """Per-user auth via any OIDC provider (Supabase/Clerk/Auth.js).

    Set UNIQ_JWKS_URL (e.g. https://<project>.supabase.co/auth/v1/.well-known/jwks.json
    or https://<instance>.clerk.accounts.dev/.well-known/jwks.json) and optionally
    UNIQ_JWT_AUDIENCE. Returns the verified `sub` claim, or None in demo mode
    (no JWKS configured). Raises 401 on a present-but-invalid token.
    """
    jwks_url = os.getenv("UNIQ_JWKS_URL")
    if not jwks_url:
        return None
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token.")
    token = authorization.split(" ", 1)[1].strip()
    if not token or len(token) > 8192 or any(c.isspace() for c in token):
        raise HTTPException(status_code=401, detail="Invalid token.")
    try:
        import jwt
        from jwt import PyJWKClient
        # Keyed by URL: a single cached client would keep trusting the
        # old provider's keys after UNIQ_JWKS_URL changes.
        client = _jwks_clients.get(jwks_url)
        if client is None:
            client = _jwks_clients[jwks_url] = PyJWKClient(jwks_url)
        signing_key = client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, signing_key.key, algorithms=["RS256", "ES256"],
            audience=os.getenv("UNIQ_JWT_AUDIENCE") or None,
            issuer=os.getenv("UNIQ_JWT_ISSUER") or None,
            options={"verify_aud": bool(os.getenv("UNIQ_JWT_AUDIENCE")),
                     "verify_iss": bool(os.getenv("UNIQ_JWT_ISSUER"))},
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid token: {type(exc).__name__}")
    sub = claims.get("sub")
    # sub must be a bounded string; str(dict/list) would mint a
    # nonsense identity that ownership checks could collide with.
    if not isinstance(sub, str) or not sub.strip() or len(sub) > 200:
        raise HTTPException(status_code=401, detail="Token has no subject.")
    return sub


def require_user_id(
    authorization: Optional[str] = Header(default=None),
) -> str:
    """Strict per-user auth for personal routes (batch 3).

    Unlike current_user_id (optional-auth public routes), this fails
    closed: no JWKS configured means 401, never a demo identity.
    """
    if not os.getenv("UNIQ_JWKS_URL"):
        raise HTTPException(
            status_code=401,
            detail="Per-user sign-in is not configured; personal "
                   "routes stay closed.")
    user_id = current_user_id(authorization)
    if not user_id:
        raise HTTPException(status_code=401, detail="Sign-in required.")
    return user_id
