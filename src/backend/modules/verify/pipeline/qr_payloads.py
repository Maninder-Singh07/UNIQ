"""Structured QR payload parsing: DigiLocker URIs + lookalike domains.

A QR code on an Indian government document is usually one of:

  * a DigiLocker document URI printed by the issuer, e.g.
    ``CBSE-MSTN-22636726`` (DLTS spec examples) or the dotted form
    ``in.gov.cbse-MSTN-...`` returned by the Requester API -- issuer
    code, document-type code, unique id. This is a pointer to the
    issuer's live record; parsing it proves structure, NOT that the
    record exists (that needs the DigiLocker API / app scan).
  * a URL to a verification page. Trusted only when the host is the
    official domain or a subdomain of it -- with a dot boundary.
    The old v1 check used bare ``endswith("gov.in")``/``endswith("edu")``
    which also matches ``evilgov.in`` and ``fakeedu`` hosts; that is
    fixed here and in qr_check.py via :func:`is_trusted_host`.
  * a lookalike: a host that *contains* a trusted brand token
    (digilocker, cbse, nad, apisetu, meripehchaan) but is not on the
    official domain -- the classic phishing-QR pattern on forged
    marksheets. That is a strong manipulation signal.

Nothing here fetches a URL (SSRF policy, see stages/qr.py).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional
from urllib.parse import urlparse

# Official verification hosts (exact host or any subdomain of these).
TRUSTED_HOST_SUFFIXES = (
    "digilocker.gov.in",
    "digitallocker.gov.in",
    "meripehchaan.gov.in",
    "apisetu.gov.in",
    "cbse.gov.in",
    "cbse.nic.in",
    "certchain.nic.in",
    "nad.gov.in",
    "gov.in",
    "nic.in",
    "ac.in",
    "edu.in",
    "res.in",
)

# Brand tokens that must only ever appear on an official host above.
_LOOKALIKE_TOKENS = (
    "digilocker", "digitallocker", "meripehchaan", "apisetu",
    "cbse", "certchain",
)

# Known DigiLocker issuer / document-type codes (subset, for labelling;
# unknown codes still parse as a URI, just unlabelled).
ISSUER_CODES = {
    "CBSE": "Central Board of Secondary Education",
    "CISCE": "Council for the Indian School Certificate Examinations",
    "NIOS": "National Institute of Open Schooling",
    "IN.GOV.CBSE": "Central Board of Secondary Education",
    "IN.GOV.PAN": "Income Tax Department (PAN)",
    "IN.GOV.TRANSPORT": "Ministry of Road Transport & Highways",
    "IN.GOV.UIDAI": "UIDAI (Aadhaar)",
    "IN.GOV.EPIC": "Election Commission of India",
}
DOCTYPE_CODES = {
    "MSTN": "Marksheet",
    "CER10": "Class 10 Certificate",
    "CER12": "Class 12 Certificate",
    "PANCR": "PAN Card",
    "DRVLC": "Driving Licence",
    "RVCER": "Vehicle Registration Certificate",
    "ADHAR": "Aadhaar",
    "VOTER": "Voter ID (EPIC)",
    "PASPT": "Passport",
    "HSMS": "Higher Secondary Marksheet",
}

# ISSUER-DOCTYPE-UNIQUEID, issuer optionally dotted (in.gov.cbse).
_DIGILOCKER_URI_RE = re.compile(
    r"^(?P<issuer>[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*)"
    r"-(?P<doctype>[A-Za-z0-9]{3,8})"
    r"-(?P<unique>[A-Za-z0-9]{4,})$"
)
_URL_RE = re.compile(r"^https?://|^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/|$)", re.I)


def is_trusted_host(host: str) -> bool:
    """True iff host is an official suffix or a subdomain of one.

    Dot-boundary safe: ``evilgov.in`` and ``digilocker.gov.in.evil.com``
    are NOT trusted; ``nad.digilocker.gov.in`` is.
    """
    host = (host or "").strip().lower().rstrip(".")
    if not host or "@" in host:
        return False
    host = host.split(":")[0]
    return any(host == suffix or host.endswith("." + suffix)
               for suffix in TRUSTED_HOST_SUFFIXES)


def is_lookalike_host(host: str) -> bool:
    """Host trades on a trusted brand but is not an official domain."""
    host = (host or "").strip().lower()
    if not host or is_trusted_host(host):
        return False
    squashed = re.sub(r"[^a-z0-9]", "", host)
    return any(token in squashed for token in _LOOKALIKE_TOKENS)


def parse_digilocker_uri(payload: str) -> Optional[Dict[str, Any]]:
    """Parse an issuer document URI; None when the shape doesn't match."""
    match = _DIGILOCKER_URI_RE.match((payload or "").strip())
    if not match:
        return None
    issuer = match.group("issuer").upper()
    doctype = match.group("doctype").upper()
    # Require at least one recognised side, otherwise any hyphenated
    # token (e.g. a courier id) would masquerade as a DigiLocker URI.
    if issuer not in ISSUER_CODES and doctype not in DOCTYPE_CODES:
        return None
    return {
        "kind": "digilocker_uri",
        "uri": (payload or "").strip(),
        "issuer_code": issuer,
        "issuer_name": ISSUER_CODES.get(issuer),
        "doctype_code": doctype,
        "doctype_name": DOCTYPE_CODES.get(doctype),
        "unique_id": match.group("unique"),
    }


def parse_qr_payload(payload: str) -> Dict[str, Any]:
    """Classify one decoded QR payload. Never fetches anything.

    Returns dict with kind in {digilocker_uri, url, text} plus, for
    URLs, host/trusted/lookalike; for DigiLocker URIs, issuer/doctype.
    A URL on a DigiLocker host that embeds a document URI in its path
    or query also returns ``embedded_uri``.
    """
    text = (payload or "").strip()
    if not text:
        return {"kind": "text", "raw": text}

    uri = parse_digilocker_uri(text)
    if uri:
        uri["raw"] = text
        return uri

    if _URL_RE.match(text):
        parsed = urlparse(text if "://" in text else f"https://{text}")
        host = (parsed.hostname or "").lower()
        out: Dict[str, Any] = {
            "kind": "url",
            "raw": text,
            "host": host,
            "trusted": is_trusted_host(host),
            "lookalike": is_lookalike_host(host),
            "scheme": parsed.scheme or "https",
        }
        # e.g. https://digilocker.gov.in/.../CBSE-MSTN-12345678
        for token in re.split(r"[/=?&]", parsed.path + "?" + parsed.query):
            embedded = parse_digilocker_uri(token)
            if embedded:
                out["embedded_uri"] = embedded
                break
        return out

    return {"kind": "text", "raw": text}
