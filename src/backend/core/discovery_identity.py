"""Identity-verified discovery tier (batch 001, 26 Dec 2026).

Name, country, city and official website only, cross-checked in two
CC0 registries (Wikidata + ROR). This tier carries NO programme, fee,
eligibility, deadline, ranking or admission data: those fields are
the string ``unknown`` in every record and must stay unknown until a
deep-verification batch fills them from an official programme page
in the verified-programme store. Records here must never pass
through the legacy modelled-fee synthesiser in ``models.py``.

Loading fails closed: any schema/count/duplicate/unknown-field drift
rejects the whole file (``DiscoveryIdentityError``), never a partial
ingest. ``prominence_signal_sitelinks`` is an internal selection
signal and is stripped before records leave this module.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / \
    "discovery-identity.json"
SCHEMA_VERSION = "discovery-identity-v1"
TIER = "identity-verified"
TIER_LABEL = "Identity verified, programmes not yet verified"

# Keys that must never appear in an identity record (mirrors the
# batch validator). ``fees_eligibility_deadlines`` is the one allowed
# key, and only with the exact value "unknown".
_BANNED_KEYS = {
    "tuition", "fee", "fees", "eligibility", "deadline", "deadlines",
    "ielts", "ranking", "rank", "chance", "acceptance_rate", "salary",
    "placement", "scholarship", "prominence_signal_sitelinks",
}
_ID_RE = re.compile(r"^disc-[0-9a-z]{6,}$")
_COUNTRY_CODE_RE = re.compile(r"^[A-Z]{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DiscoveryIdentityError(ValueError):
    """The identity batch file failed validation; ingest nothing."""


def _banned_hits(obj: Any, path: str = "") -> List[str]:
    hits: List[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if str(key).lower() in _BANNED_KEYS:
                hits.append(f"{path}.{key}")
            hits += _banned_hits(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            hits += _banned_hits(value, f"{path}[{i}]")
    return hits


def _valid_website(url: Any) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    return (parsed.scheme in ("http", "https")
            and bool(parsed.hostname) and "." in parsed.hostname
            and parsed.username is None and parsed.password is None)


def validate_batch(batch: Any) -> List[Dict[str, Any]]:
    """Validate a parsed batch; return sanitised records or raise."""
    if not isinstance(batch, dict):
        raise DiscoveryIdentityError("batch is not an object")
    if batch.get("schema_version") != SCHEMA_VERSION:
        raise DiscoveryIdentityError("unknown schema_version")
    if batch.get("tier") != TIER:
        raise DiscoveryIdentityError("batch tier is not identity-verified")
    records = batch.get("institutions")
    if not isinstance(records, list) or not records:
        raise DiscoveryIdentityError("institutions missing or empty")
    if batch.get("count") != len(records):
        raise DiscoveryIdentityError("header count does not match records")
    country_counts = dict(sorted(
        Counter(str(r.get("country")) for r in records
                if isinstance(r, dict)).items()))
    if batch.get("countries") != country_counts:
        raise DiscoveryIdentityError(
            "header country counts do not match records")

    seen_ids, seen_names = set(), set()
    clean: List[Dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            raise DiscoveryIdentityError("record is not an object")
        tag = str(rec.get("institution_id") or rec.get("name") or "?")
        for field in ("institution_id", "name", "country",
                      "country_code", "city", "official_website"):
            if not isinstance(rec.get(field), str) \
                    or not rec[field].strip():
                raise DiscoveryIdentityError(f"{tag}: missing {field}")
        if not _ID_RE.match(rec["institution_id"]):
            raise DiscoveryIdentityError(f"{tag}: bad institution_id")
        if rec["institution_id"] in seen_ids:
            raise DiscoveryIdentityError(f"{tag}: duplicate institution_id")
        seen_ids.add(rec["institution_id"])
        name_key = (rec["name"].strip().lower(),
                    rec["country"].strip().lower())
        if name_key in seen_names:
            raise DiscoveryIdentityError(f"{tag}: duplicate name+country")
        seen_names.add(name_key)
        if not _COUNTRY_CODE_RE.match(rec["country_code"]):
            raise DiscoveryIdentityError(f"{tag}: bad country_code")
        if not _valid_website(rec["official_website"]):
            raise DiscoveryIdentityError(f"{tag}: invalid official_website")
        if rec.get("tier") != TIER:
            raise DiscoveryIdentityError(f"{tag}: tier not identity-verified")
        if rec.get("programme_data") != "unknown" \
                or rec.get("fees_eligibility_deadlines") != "unknown":
            raise DiscoveryIdentityError(
                f"{tag}: programme/fees fields must stay unknown")
        # Prominence is allowed in the file but never leaves the server.
        hits = [h for h in _banned_hits(
            {k: v for k, v in rec.items()
             if k != "prominence_signal_sitelinks"})]
        if hits:
            raise DiscoveryIdentityError(f"{tag}: banned keys {hits}")
        ver = rec.get("verification")
        if not isinstance(ver, dict):
            raise DiscoveryIdentityError(f"{tag}: verification missing")
        sources = ver.get("sources")
        if not isinstance(sources, list) or len(sources) != 2 \
                or {s.get("source") for s in sources
                    if isinstance(s, dict)} != {"Wikidata", "ROR"}:
            raise DiscoveryIdentityError(
                f"{tag}: needs Wikidata + ROR sources")
        for source in sources:
            if not _valid_website(source.get("url")) \
                    or not _DATE_RE.match(str(source.get("checked_on") or "")) \
                    or "CC0" not in str(source.get("licence") or ""):
                raise DiscoveryIdentityError(
                    f"{tag}: source missing url/date/licence")
        if ver.get("ror_status") != "active" \
                or "education" not in (ver.get("ror_types") or []) \
                or ver.get("website_domain_match") is not True \
                or not _DATE_RE.match(str(ver.get("checked_on") or "")):
            raise DiscoveryIdentityError(
                f"{tag}: ROR active-education/domain-match not recorded")
        clean.append({
            "institution_id": rec["institution_id"],
            "name": rec["name"].strip(),
            "country": rec["country"].strip(),
            "country_code": rec["country_code"],
            "city": rec["city"].strip(),
            "official_website": rec["official_website"].strip(),
            "tier": TIER,
            "programme_data": "unknown",
            "fees_eligibility_deadlines": "unknown",
            "checked_on": ver["checked_on"],
            "sources": [{
                "source": s["source"], "url": s["url"],
                "checked_on": s["checked_on"],
            } for s in sources],
        })
    return clean


@lru_cache(maxsize=1)
def load_identity_institutions() -> List[Dict[str, Any]]:
    """Load + validate the batch once. Raises DiscoveryIdentityError
    on any drift; callers degrade this tier to absent, never partial."""
    try:
        batch = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DiscoveryIdentityError(f"cannot read batch: {exc}") from exc
    return validate_batch(batch)


def identity_catalogue() -> Dict[str, Any]:
    """Honest separate counts for this tier (never merged into the
    verified-programme count)."""
    try:
        records = load_identity_institutions()
    except DiscoveryIdentityError:
        return {"available": False, "institutions": 0, "countries": 0,
                "countryNames": [], "label": TIER_LABEL}
    countries = sorted({r["country"] for r in records})
    return {"available": True, "institutions": len(records),
            "countries": len(countries), "countryNames": countries,
            "label": TIER_LABEL}
