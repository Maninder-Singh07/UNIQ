"""Trace IDs, PII redaction and structured logging for the v2 pipeline.

Everything a stage logs or stores in a report passes through
:func:`redact_payload`, so names, e-mails, phone numbers and identity numbers
never appear in full anywhere outside the verification runtime itself.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Dict

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Keys whose values are treated as personal data wherever they appear.
_PII_KEYS = {
    "name", "full_name", "first_name", "last_name", "student_name",
    "email", "phone", "phone_number", "id_number", "passport_number",
    "date_of_birth", "dob", "address", "applicant_record",
}


def new_trace_id() -> str:
    """Short unique id stamped on every verification package."""
    return "V-" + uuid.uuid4().hex[:12]


def redact_text(value: str) -> str:
    """Mask a string, keeping at most the first character and last three."""
    if not value:
        return value
    if len(value) <= 4:
        return "***"
    if _EMAIL_RE.match(value):
        # Fully mask the address -- even a kept domain can identify the
        # person (school/work addresses), so nothing but a marker remains.
        return "***"
    return f"{value[0]}***{value[-3:]}"


def redact_payload(payload: Any, _depth: int = 0) -> Any:
    """Recursively redact known-PII keys before anything is stored or logged.

    Defense in depth: report serialization calls this even when a stage author
    forgot to redact a payload themselves. Never raises; deep/odd structures
    degrade to a ``...`` marker instead of leaking or crashing.
    """
    if _depth > 6:
        return "..."
    if isinstance(payload, dict):
        out: Dict[str, Any] = {}
        for key, value in payload.items():
            if isinstance(value, str) and str(key).lower() in _PII_KEYS:
                out[str(key)] = redact_text(value)
            else:
                out[str(key)] = redact_payload(value, _depth + 1)
        return out
    if isinstance(payload, (list, tuple)):
        return [redact_payload(v, _depth + 1) for v in payload]
    return payload


def get_logger(name: str) -> logging.Logger:
    """Namespaced logger -- every v2 log line starts with ``verify.v2.``."""
    return logging.getLogger(f"verify.v2.{name}")
