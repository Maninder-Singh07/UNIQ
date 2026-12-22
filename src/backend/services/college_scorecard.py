"""College Scorecard (US Dept. of Education) discovery client - free tier.

Reality (researched 2026-12-22, see docs/research/apply-discovery-2026-12-22.md):
  * Endpoint: https://api.data.gov/ed/collegescorecard/v1/schools
  * A free api.data.gov key is required; without one the API returns
    403 API_KEY_MISSING. ``DEMO_KEY`` works for a handful of evaluation
    calls but is shared globally and throttled hard (~30 req/hr/IP,
    429s observed). A registered free key gets ~1,000 req/hr.
  * Always pass ``fields=`` - full records are enormous. ``per_page`` caps
    at 100. Filters are field=value, comma-OR, ``__range=min..max``.

Design: stdlib only (urllib), key from env (never logged, never in error
text), no-key => DEMO_KEY with an explicit ``demo: True`` warning in every
result so the UI can say "demo limits - register a free key", 403/429 =>
structured ScorecardError with signup guidance instead of a stack trace.
In-memory TTL cache so repeated discovery searches don't burn the quota.
The opener is injectable so tests never touch the network.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

BASE_URL = "https://api.data.gov/ed/collegescorecard/v1/schools"
SIGNUP_URL = "https://api.data.gov/signup"
ENV_KEYS = ("COLLEGE_SCORECARD_API_KEY", "SCORECARD_API_KEY")
DEMO_KEY = "DEMO_KEY"

# Whitelisted field bundle: identity + the numbers discovery actually ranks
# on. Anything outside this set is dropped from caller requests so a stray
# fields=latest can never pull megabyte records.
CORE_FIELDS = (
    "id",
    "school.name",
    "school.city",
    "school.state",
    "school.school_url",
    "latest.student.size",
    "latest.admissions.admission_rate.overall",
    "latest.admissions.sat_scores.average.overall",
    "latest.cost.tuition.in_state",
    "latest.cost.tuition.out_of_state",
    "latest.cost.avg_net_price.overall",
    "latest.completion.rate_suppressed.overall",
    "latest.earnings.10_yrs_after_entry.median",
    "latest.aid.median_debt.completers.overall",
)
_ALLOWED_FIELDS = frozenset(CORE_FIELDS)

# Flat API key -> UniQ discovery key.
_FIELD_MAP = {
    "id": "scorecard_id",
    "school.name": "name",
    "school.city": "city",
    "school.state": "state",
    "school.school_url": "url",
    "latest.student.size": "student_size",
    "latest.admissions.admission_rate.overall": "admission_rate",
    "latest.admissions.sat_scores.average.overall": "sat_average",
    "latest.cost.tuition.in_state": "tuition_in_state_usd",
    "latest.cost.tuition.out_of_state": "tuition_out_of_state_usd",
    "latest.cost.avg_net_price.overall": "avg_net_price_usd",
    "latest.completion.rate_suppressed.overall": "completion_rate",
    "latest.earnings.10_yrs_after_entry.median": "median_earnings_10yr_usd",
    "latest.aid.median_debt.completers.overall": "median_debt_usd",
}

_CACHE: dict[str, tuple[float, dict]] = {}
CACHE_TTL_SECONDS = 3600


class ScorecardError(Exception):
    """Structured, user-safe error (never contains the API key)."""

    def __init__(self, code: str, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status

    def as_dict(self) -> dict:
        return {"error": self.code, "message": self.message,
                "status": self.status, "signup_url": SIGNUP_URL}


def resolve_api_key(explicit: Optional[str] = None) -> tuple[str, bool]:
    """(key, is_demo). Explicit > env > DEMO_KEY. Never raises, never logs."""
    if explicit:
        return explicit, explicit == DEMO_KEY
    for name in ENV_KEYS:
        value = os.environ.get(name)
        if value:
            return value, value == DEMO_KEY
    return DEMO_KEY, True


def build_params(name: Optional[str] = None, state: Optional[str] = None,
                 per_page: int = 20, page: int = 0,
                 fields: Optional[list[str]] = None) -> dict[str, str]:
    chosen = [f for f in (fields or CORE_FIELDS) if f in _ALLOWED_FIELDS]
    if not chosen:
        chosen = list(CORE_FIELDS)
    params = {
        "fields": ",".join(chosen),
        "per_page": str(max(1, min(int(per_page), 100))),
        "page": str(max(0, int(page))),
    }
    if name:
        params["school.name"] = str(name).strip()
    if state:
        params["school.state"] = str(state).strip().upper()[:2]
    return params


def normalize_school(row: dict) -> dict:
    """Flatten one Scorecard row (dotted keys) into UniQ discovery shape.
    Missing/suppressed values stay None - never invented."""
    out: dict[str, Any] = {v: row.get(k) for k, v in _FIELD_MAP.items()}
    url = out.get("url")
    if url and not str(url).startswith(("http://", "https://")):
        out["url"] = "https://" + str(url)
    out["country"] = "USA"
    out["source"] = "college_scorecard"
    return out


def parse_response(payload: Any) -> dict:
    if not isinstance(payload, dict) or "results" not in payload:
        raise ScorecardError("bad_response",
                             "College Scorecard returned an unexpected shape.")
    meta = payload.get("metadata") or {}
    return {
        "total": meta.get("total"),
        "page": meta.get("page"),
        "per_page": meta.get("per_page"),
        "results": [normalize_school(r) for r in payload.get("results") or []],
    }


def _default_opener(url: str, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "User-Agent": "UniQ/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() if hasattr(e, "read") else b""


def search_schools(name: Optional[str] = None, state: Optional[str] = None,
                   per_page: int = 20, page: int = 0,
                   api_key: Optional[str] = None, timeout: float = 15.0,
                   opener: Optional[Callable[[str, float], tuple[int, bytes]]] = None,
                   use_cache: bool = True) -> dict:
    """Search US colleges. Returns {total,page,per_page,results,demo,...}.

    Raises ScorecardError (structured) on 403/429/network failure - callers
    render ``.as_dict()``; the key never appears in messages or cache keys.
    """
    key, is_demo = resolve_api_key(api_key)
    params = build_params(name, state, per_page, page)
    cache_key = urllib.parse.urlencode(params)  # deliberately key-free
    if use_cache and cache_key in _CACHE:
        cached_at, cached = _CACHE[cache_key]
        if time.time() - cached_at < CACHE_TTL_SECONDS:
            return {**cached, "cached": True}

    url = BASE_URL + "?" + urllib.parse.urlencode({**params, "api_key": key})
    try:
        status, body = (opener or _default_opener)(url, timeout)
    except Exception as exc:  # network down, DNS, timeout
        raise ScorecardError(
            "network", f"Could not reach College Scorecard ({type(exc).__name__}). "
                       "Discovery falls back to the local catalogue.") from None
    if status == 429:
        raise ScorecardError(
            "rate_limited",
            "College Scorecard rate limit hit"
            + (" on the shared DEMO_KEY - register a free key at "
               f"{SIGNUP_URL} and set COLLEGE_SCORECARD_API_KEY."
               if is_demo else " - retry after the hourly window."),
            status=429)
    if status in (401, 403):
        raise ScorecardError(
            "api_key_rejected",
            "College Scorecard rejected the API key. Register a free key at "
            f"{SIGNUP_URL} and set COLLEGE_SCORECARD_API_KEY.",
            status=status)
    if status != 200:
        raise ScorecardError("http_error",
                             f"College Scorecard returned HTTP {status}.",
                             status=status)
    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, AttributeError):
        raise ScorecardError("bad_response",
                             "College Scorecard returned non-JSON.") from None

    result = parse_response(payload)
    result.update({
        "demo": is_demo,
        "cached": False,
        "source": "college_scorecard",
        "attribution": "Data: U.S. Department of Education College Scorecard.",
    })
    if is_demo:
        result["warning"] = ("Using shared DEMO_KEY (very low limits). "
                             f"Register a free key: {SIGNUP_URL}")
    if use_cache:
        _CACHE[cache_key] = (time.time(), result)
    return result
