"""Issuer-adapter contract: request/result envelopes + shared helpers.

Safety rules baked into the contract's semantics (enforced by the stage and
any future live adapters):
* NO credential collection (no passwords/OTPs; live adapters use API keys
  held server-side in env vars only).
* NO CAPTCHA/OTP/MFA bypass -- flows needing them return status
  "student_action" and stop; the human is the gate, never the machine.
* Result statuses map onto evidence with explicit strength (translated in
  the issuer-verification stage): "confirmed" = STRONG support, "no_record"
  = MODERATE refute (registries lag -- not proof of forgery),
  "unreachable"/"unsupported" = NEUTRAL, "student_action" = NEUTRAL + hint.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

# modules/verify/issuers/base.py -> modules/verify/
_MODULE_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)
_REGISTRIES_PATH = os.path.join(_MODULE_DIR, "mock_data", "national_registries.json")


def sha256_file(path: str) -> str:
    """Content hash for byte-level registry comparison."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8192), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_registries() -> Dict[str, Any]:
    """Load the bundled registry data (mock backing for demo adapters)."""
    try:
        with open(_REGISTRIES_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


@dataclass
class IssuerRequest:
    """One document's verification request to an authority."""

    registry_key: str            # e.g. "digilocker"
    student_id: str
    doc_type: str
    file_path: str
    file_hash: Optional[str] = None
    extracted_fields: Dict[str, str] = field(default_factory=dict)


@dataclass
class IssuerResult:
    """Normalized authority response -> translated to evidence by the stage.

    status in:
        confirmed       record found (issuer/issued_date/hash filled)
        no_record       authority holds nothing for this applicant/doc
        unreachable     adapter could not contact the authority
        unsupported     adapter does not cover this registry/doc
        student_action  flow paused for a human step (OTP/portal login)
    """

    status: str
    is_mock: bool = True
    registry_name: str = ""
    detail: str = ""
    issuer: Optional[str] = None
    issued_date: Optional[str] = None
    on_file_hash: Optional[str] = None
    hash_matches: Optional[bool] = None
    action_hint: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "is_mock": self.is_mock,
            "registry_name": self.registry_name,
            "detail": self.detail,
            "issuer": self.issuer,
            "issued_date": self.issued_date,
            "hash_matches": self.hash_matches,
        }


class BaseIssuerAdapter:
    """Contract every authority adapter implements.

    ``is_mock`` MUST be True on demo implementations and False ONLY on
    adapters that talk to a real authority; the verification package
    surfaces it so a demo run can never masquerade as authoritative.
    """

    registry_key: str = "generic"
    display_name: str = "Generic Issuer Registry"
    is_mock: bool = True

    def verify(self, request: IssuerRequest) -> IssuerResult:
        raise NotImplementedError
