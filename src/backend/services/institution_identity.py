"""Institution identity: ROR + OpenAlex (both free, no key for basic use).

Why: discovery rows from different sources (local catalogue, College
Scorecard, HESA, DAAD) need one stable join key. ROR ID is that key;
OpenAlex institutions carry ROR + research output (works/citations) for
"research strength" enrichment. Researched 2026-12-22:
  * ROR: https://api.ror.org/v2/organizations?query=... no auth,
    2,000 req / 5 min / IP. CC0 data.
  * OpenAlex: https://api.openalex.org/institutions?search=... no auth
    for basic use (shared keyless budget; a free key raises it - read
    OPENALEX_API_KEY from env if present, sent as Bearer, never logged).
Stdlib only, opener injectable for offline tests.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

ROR_BASE = "https://api.ror.org/v2/organizations"
OPENALEX_BASE = "https://api.openalex.org/institutions"


class IdentityError(Exception):
    def __init__(self, code: str, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _get_json(url: str, opener, headers: Optional[dict] = None) -> Any:
    if opener is not None:
        status, body = opener(url)
    else:
        req = urllib.request.Request(
            url, headers={"Accept": "application/json", "User-Agent": "UniQ/2.0",
                          **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 fixed https hosts
                status, body = resp.status, resp.read()
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code:
                raise IdentityError("http_error", f"HTTP {code}", code) from None
            raise IdentityError("network", f"Unreachable ({type(exc).__name__})") from None
    if status == 429:
        raise IdentityError("rate_limited", "Rate limited - retry later.", 429)
    if status != 200:
        raise IdentityError("http_error", f"HTTP {status}", status)
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except (ValueError, AttributeError):
        raise IdentityError("bad_response", "Non-JSON response.") from None


def _ror_name(item: dict) -> Optional[str]:
    for n in item.get("names") or []:
        if "ror_display" in (n.get("types") or []):
            return n.get("value")
    names = item.get("names") or []
    return names[0].get("value") if names else None


def normalize_ror(item: dict) -> dict:
    loc = (item.get("locations") or [{}])[0]
    geo = loc.get("geonames_details") or {}
    links = item.get("links") or []
    return {
        "ror_id": item.get("id"),
        "name": _ror_name(item),
        "types": item.get("types") or [],
        "country_code": geo.get("country_code"),
        "city": geo.get("name"),
        "website": next((l.get("value") for l in links
                         if l.get("type") == "website"), None),
        "source": "ror",
    }


def search_ror(query: str, opener: Optional[Callable] = None) -> list[dict]:
    url = ROR_BASE + "?" + urllib.parse.urlencode({"query": query})
    payload = _get_json(url, opener)
    return [normalize_ror(i) for i in (payload.get("items") or [])]


def normalize_openalex(item: dict) -> dict:
    return {
        "openalex_id": item.get("id"),
        "ror_id": item.get("ror"),
        "name": item.get("display_name"),
        "country_code": item.get("country_code"),
        "type": item.get("type"),
        "works_count": item.get("works_count"),
        "cited_by_count": item.get("cited_by_count"),
        "homepage": item.get("homepage_url"),
        "source": "openalex",
    }


def search_openalex(query: str, opener: Optional[Callable] = None,
                    per_page: int = 10) -> list[dict]:
    params = {"search": query,
              "per-page": str(max(1, min(int(per_page), 25))),
              "select": "id,ror,display_name,country_code,type,"
                        "works_count,cited_by_count,homepage_url"}
    url = OPENALEX_BASE + "?" + urllib.parse.urlencode(params)
    headers = {}
    key = os.environ.get("OPENALEX_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = _get_json(url, opener, headers)
    return [normalize_openalex(i) for i in (payload.get("results") or [])]
