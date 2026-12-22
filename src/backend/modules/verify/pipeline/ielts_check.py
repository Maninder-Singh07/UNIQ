"""IELTS Test Report Form (TRF) deterministic consistency checks.

Authoritative verification is the IELTS Results Service: a registered
organisation looks the result up by TRF number (free for organisations,
MFA login, optional API for e-delivered results -- see ELEVATION.md).
UniQ is not a registered organisation, so it cannot query that service;
what it CAN do for free, with no credentials, is catch edited TRFs:

  * overall band must equal the official rounding of the mean of the
    four skill bands (.25 rounds up to the half band, .75 up to the
    whole band) -- an edited overall or skill band breaks this;
  * every band must be 0-9 in 0.5 steps;
  * TRF number shape (alphanumeric, up to 20 chars, bottom-right of
    the form) -- a malformed number cannot be looked up at all;
  * test-date age: scores are generally accepted for 2 years
    (institution policy varies; flagged, never auto-rejected).

Extraction is label-driven from OCR text; a mismatch is only reported
when all four skills AND the overall were extracted, so partial OCR
never manufactures a fraud signal.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, Optional

_SKILLS = ("listening", "reading", "writing", "speaking")
_BAND_RE = r"([0-9](?:\.[05])?)\b"
_TRF_RE = re.compile(
    r"(?:test\s*report\s*form\s*(?:number|no\.?)?|trf\s*(?:number|no\.?)?)"
    r"\s*[:\-]?\s*([A-Za-z0-9]{10,20})\b", re.I)
_DATE_RE = re.compile(
    r"(?:test\s*date|date\s*of\s*test)\s*[:\-]?\s*"
    r"([0-9]{1,2}[/\-. ][A-Za-z]{3,9}[/\-. ][0-9]{4}"
    r"|[0-9]{1,2}[/\-.][0-9]{1,2}[/\-.][0-9]{4})", re.I)


def is_valid_band(value: float) -> bool:
    return 0.0 <= value <= 9.0 and (value * 2) == int(value * 2)


def overall_band(listening: float, reading: float, writing: float,
                 speaking: float) -> float:
    """Official IELTS overall: mean of four skills, .25/.75 round up."""
    mean = (listening + reading + writing + speaking) / 4.0
    # Work in eighths to avoid float edge cases: mean*8 is integral
    # when every skill is a half band.
    eighths = round(mean * 8)
    whole, rem = divmod(eighths, 8)
    # rem: 0->.0 1->.125 down 2->.25 up 3->.375 up 4->.5
    #      5->.625 down(to .5) 6->.75 up 7->.875 up
    frac = {0: 0.0, 1: 0.0, 2: 0.5, 3: 0.5, 4: 0.5,
            5: 0.5, 6: 1.0, 7: 1.0}[rem]
    return min(9.0, whole + frac)


def extract_ielts_fields(text: str) -> Dict[str, Any]:
    """Pull skill bands / overall / TRF number / test date from OCR text."""
    text = text or ""
    fields: Dict[str, Any] = {}
    for skill in _SKILLS:
        m = re.search(rf"\b{skill}\b[^0-9\n]{{0,20}}?{_BAND_RE}", text, re.I)
        if m:
            fields[skill] = float(m.group(1))
    m = re.search(rf"\boverall(?:\s*band(?:\s*score)?)?\b[^0-9\n]{{0,20}}?"
                  rf"{_BAND_RE}", text, re.I)
    if m:
        fields["overall"] = float(m.group(1))
    m = _TRF_RE.search(text)
    if m:
        fields["trf_number"] = m.group(1).upper()
    m = _DATE_RE.search(text)
    if m:
        fields["test_date_raw"] = m.group(1)
    return fields


def _parse_date(raw: str) -> Optional[date]:
    raw = raw.strip().replace("-", "/").replace(".", "/").replace(" ", "/")
    for fmt in ("%d/%b/%Y", "%d/%B/%Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def check_ielts_trf(text: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Consistency verdict for an IELTS TRF's OCR text.

    Returns {applicable, fields, issues:[{kind,severity,detail}],
    computed_overall}. severity: strong = arithmetic impossible on a
    genuine TRF; weak = policy/age or shape concern.
    """
    fields = extract_ielts_fields(text)
    applicable = bool(fields) and ("ielts" in (text or "").lower()
                                   or "trf_number" in fields)
    out: Dict[str, Any] = {"applicable": applicable, "fields": fields,
                           "issues": [], "computed_overall": None}
    if not applicable:
        return out

    for key in _SKILLS + ("overall",):
        if key in fields and not is_valid_band(fields[key]):
            out["issues"].append({
                "kind": "ielts_band_invalid", "severity": "strong",
                "detail": f"{key.title()} band {fields[key]} is not a "
                          "valid IELTS band (0-9 in 0.5 steps)."})

    if all(s in fields for s in _SKILLS) and "overall" in fields:
        computed = overall_band(*(fields[s] for s in _SKILLS))
        out["computed_overall"] = computed
        if abs(computed - fields["overall"]) > 0.01:
            out["issues"].append({
                "kind": "ielts_overall_mismatch", "severity": "strong",
                "detail": f"Skill bands average to an overall of "
                          f"{computed:.1f} under official IELTS rounding, "
                          f"but the form states {fields['overall']:.1f} -- "
                          "a band on this TRF was altered."})

    trf = fields.get("trf_number")
    if trf is not None and not (10 <= len(trf) <= 20 and trf.isalnum()):
        out["issues"].append({
            "kind": "ielts_trf_malformed", "severity": "weak",
            "detail": "TRF number shape is not lookup-able in the IELTS "
                      "Results Service (alphanumeric, up to 20 chars)."})

    raw_date = fields.get("test_date_raw")
    if raw_date:
        parsed = _parse_date(raw_date)
        if parsed:
            fields["test_date"] = parsed.isoformat()
            age_days = ((today or date.today()) - parsed).days
            if age_days < 0:
                out["issues"].append({
                    "kind": "ielts_test_date_future", "severity": "strong",
                    "detail": f"Test date {parsed} is in the future."})
            elif age_days > 2 * 365:
                out["issues"].append({
                    "kind": "ielts_score_stale", "severity": "weak",
                    "detail": f"Test date {parsed} is over 2 years old; "
                              "most institutions no longer accept it."})
    return out
