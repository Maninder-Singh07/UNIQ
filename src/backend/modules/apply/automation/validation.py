"""Validation Engine.

Verifies that what was (or would be) entered into the portal is complete and
well-formed before submission. Validation failures that can be auto-corrected
are returned as recoverable; genuine gaps surface as validation errors and
pause the flow for the student.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ..core.schemas import FieldMapping

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^\+?[0-9()\-\s]{7,20}$")
_DOB_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y")


class ValidationEngine:
    def validate(
        self, mappings: list[FieldMapping], required_fields: list[str]
    ) -> list[str]:
        errors: list[str] = []
        by_field: dict[str, Any] = {m.canonical_field: m.value for m in mappings}

        for field in required_fields:
            if field not in by_field or by_field[field] in (None, ""):
                errors.append(f"required field empty: {field}")

        if "email" in by_field and not _EMAIL_RE.match(str(by_field["email"])):
            errors.append("email is malformed")

        if "gpa" in by_field:
            try:
                gpa = float(by_field["gpa"])
                if not (0.0 <= gpa <= 10.0):
                    errors.append("gpa out of expected range (0-10)")
            except (TypeError, ValueError):
                errors.append("gpa is not numeric")

        if "phone" in by_field and not _PHONE_RE.match(str(by_field["phone"])):
            errors.append("phone is malformed")

        if "date_of_birth" in by_field and not self._parse_date(by_field["date_of_birth"]):
            errors.append("date_of_birth is not a recognised date")

        return errors

    # ------------------------------------------------------------------
    def _parse_date(self, value: Any) -> bool:
        text = str(value).strip()
        for fmt in _DOB_FORMATS:
            try:
                datetime.strptime(text, fmt)
                return True
            except ValueError:
                continue
        return False
