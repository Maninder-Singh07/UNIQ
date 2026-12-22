"""Unofficial credential-equivalency preview data (WES-style, free).

WES offers a free Degree Equivalency Tool preview and a paid official
evaluation; there is no public WES API. The preview is explicitly
non-official ("not based on verified information or official
documents"). This module encodes the same *publicly documented*
equivalency patterns for UniQ's main corridor (India -> US/Canada,
plus UK/Australia/Germany notes) so the verify flow can warn early --
e.g. a 3-year Indian bachelor's is generally evaluated by WES as
equivalent to a US bachelor's when from an accredited (NAAC-graded)
institution (WES policy since 2023), while some graduate programmes
still prefer 4 years. Every result carries the disclaimer; nothing
here is, or claims to be, a WES/ECA/ENIC decision.

Grade conversion uses the widely published India bands WES-style
evaluators apply (course-by-course in reality): 70%+ ~ A/4.0,
60-69% ~ B/3.0 (First Division), 50-59% ~ C/2.0, 40-49% ~ D/1.0.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

DISCLAIMER = (
    "Unofficial preview based on publicly documented equivalency "
    "patterns. Not a WES/ECA/UK ENIC evaluation and not proof of "
    "attendance or award; the destination institution decides what "
    "official evaluation it requires."
)

# (source_country, qualification_key) -> destination equivalencies.
_EQUIVALENCIES: Dict[tuple, Dict[str, Any]] = {
    ("india", "class_12"): {
        "label": "Indian Class 12 (CBSE/ISC/state board)",
        "us": "U.S. high school diploma equivalent",
        "canada": "Canadian secondary school diploma equivalent",
        "uk": "Below A-level; foundation year usually required",
        "australia": "Australian Year 12 equivalent (board-dependent)",
        "germany": "Not direct HZB; Studienkolleg/foundation usually required",
    },
    ("india", "bachelor_3yr"): {
        "label": "Indian 3-year bachelor's (BA/BSc/BCom/BCA, accredited)",
        "us": "Bachelor's degree equivalent (WES, accredited institution, "
              "since 2023); some graduate programmes still prefer 4 years",
        "canada": "Bachelor's degree (three years) equivalent (WES ECA)",
        "uk": "Bachelor's degree equivalent (UK ENIC, institution-dependent)",
        "australia": "Bachelor degree equivalent (AQF, institution-dependent)",
        "germany": "Bachelor equivalent if institution is H+ in Anabin",
    },
    ("india", "bachelor_4yr"): {
        "label": "Indian 4-year bachelor's (BTech/BE/BPharm)",
        "us": "Bachelor's degree equivalent",
        "canada": "Bachelor's degree (four years) equivalent",
        "uk": "Bachelor's degree equivalent",
        "australia": "Bachelor degree equivalent",
        "germany": "Bachelor equivalent if institution is H+ in Anabin",
    },
    ("india", "master_2yr"): {
        "label": "Indian 2-year master's after bachelor's (MA/MSc/MTech/MBA)",
        "us": "Master's degree equivalent",
        "canada": "Master's degree equivalent",
        "uk": "Master's degree equivalent",
        "australia": "Master degree equivalent",
        "germany": "Master equivalent if institution is H+ in Anabin",
    },
    ("india", "pg_diploma_1yr"): {
        "label": "Indian 1-year PG diploma after bachelor's",
        "us": "Graduate certificate/diploma; may combine with bachelor's "
              "as 'bachelor's + PG diploma' in some evaluations",
        "canada": "Postgraduate diploma (one year); ECA may award "
                  "'two or more credentials' points with a bachelor's",
        "uk": "Postgraduate diploma equivalent (institution-dependent)",
        "australia": "Graduate diploma equivalent (AQF)",
        "germany": "Case-by-case (Anabin/uni-assist)",
    },
    ("india", "phd"): {
        "label": "Indian PhD (UGC-recognised university)",
        "us": "Earned doctorate equivalent",
        "canada": "Doctoral degree equivalent",
        "uk": "Doctoral degree equivalent",
        "australia": "Doctoral degree equivalent",
        "germany": "Doctorate equivalent (Anabin institution check)",
    },
}

# India percentage -> indicative US grade/GPA band.
_INDIA_GRADE_BANDS = (
    (70.0, "A", 4.0), (60.0, "B", 3.0), (50.0, "C", 2.0),
    (40.0, "D", 1.0), (0.0, "F", 0.0),
)


def equivalency_preview(source_country: str, qualification: str,
                        destination: Optional[str] = None) -> Dict[str, Any]:
    """Preview equivalency; unknown combos say so instead of guessing."""
    key = (source_country.strip().lower(), qualification.strip().lower())
    entry = _EQUIVALENCIES.get(key)
    if entry is None:
        return {"status": "unknown", "disclaimer": DISCLAIMER,
                "detail": f"No public equivalency pattern encoded for "
                          f"{source_country}/{qualification}; use the "
                          "free WES Degree Equivalency Tool or an "
                          "official evaluation.",
                "known_qualifications": sorted(
                    q for (c, q) in _EQUIVALENCIES if c == key[0])}
    out: Dict[str, Any] = {"status": "preview", "label": entry["label"],
                           "disclaimer": DISCLAIMER}
    if destination:
        dest = destination.strip().lower()
        out["destination"] = dest
        out["equivalency"] = entry.get(dest, "No pattern encoded for "
                                            "this destination.")
    else:
        out["equivalencies"] = {k: v for k, v in entry.items()
                                if k != "label"}
    return out


def india_percentage_to_gpa(percentage: float) -> Dict[str, Any]:
    """Indicative India % -> US letter/GPA band (not course-by-course)."""
    if not 0.0 <= percentage <= 100.0:
        return {"status": "invalid", "detail": "Percentage must be 0-100."}
    for floor, letter, gpa in _INDIA_GRADE_BANDS:
        if percentage >= floor:
            return {"status": "preview", "percentage": percentage,
                    "letter": letter, "gpa_4_0": gpa,
                    "disclaimer": DISCLAIMER,
                    "detail": "Band estimate only; official WES "
                              "conversion is course-by-course with "
                              "institution grading context."}
    raise AssertionError("unreachable")


def known_qualifications() -> List[Dict[str, str]]:
    return [{"source_country": c, "qualification": q,
             "label": _EQUIVALENCIES[(c, q)]["label"]}
            for (c, q) in sorted(_EQUIVALENCIES)]
