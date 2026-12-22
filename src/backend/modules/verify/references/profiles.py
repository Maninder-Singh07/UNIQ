"""Data model for reference-document profiles (Phase 2).

A :class:`PageProfile` is the versioned, anonymized structural fingerprint of
one official document type issued by one institution: normalized layout
regions, typography ratios, expected fields, QR expectations, certificate
number patterns and metadata characteristics.

All geometric values are NORMALIZED (fractions of page width/height, in
[0, 1]) so profiles are resolution-independent: a 300 DPI scan and a 72 DPI
export of the same template produce the same descriptors. Every descriptor
carries an explicit tolerance so legitimate variation does not infer fraud.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class LayoutRegion:
    """One normalized rectangular region of an official document template.

    Coordinates are fractions of the page: ``x``/``y`` are the top-left
    corner, ``w``/``h`` the size; all in [0, 1]. ``tolerance`` is the
    normalized drift the observed region may show before the comparison
    reports a divergence (tolerances absorb scan skew, crops and redesigns
    -- the same region at a slightly different spot is a normal variation,
    not fraud).
    """

    name: str                       # machine name, e.g. "header_logo"
    purpose: str                    # logo | seal | signature | photo | table | text
    x: float
    y: float
    w: float
    h: float
    tolerance: float = 0.12

    def overlaps(self, other: "LayoutRegion") -> float:
        """Intersection-over-union with another region (normalized [0, 1])."""
        ix = max(0.0, min(self.x + self.w, other.x + other.w) - max(self.x, other.x))
        iy = max(0.0, min(self.y + self.h, other.y + other.h) - max(self.y, other.y))
        inter = ix * iy
        union = self.w * self.h + other.w * other.h - inter
        return inter / union if union > 0 else 0.0

    def distance(self, other: "LayoutRegion") -> float:
        """Normalized center-to-center Euclidean distance in [0, ~1.41]."""
        cx1, cy1 = self.x + self.w / 2.0, self.y + self.h / 2.0
        cx2, cy2 = other.x + other.w / 2.0, other.y + other.h / 2.0
        return ((cx1 - cx2) ** 2 + (cy1 - cy2) ** 2) ** 0.5

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "purpose": self.purpose,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
            "tolerance": round(self.tolerance, 4),
        }


@dataclass
class Typography:
    """Normalized typography descriptors of a template.

    Heights are fractions of page height. A redesign (font swap, size bump)
    shifts these modestly -- tolerances exist so such variation stays weak.
    """

    headline_height_ratio: float = 0.03      # title line height / page height
    body_height_ratio: float = 0.012        # body line height / page height
    headline_tolerance: float = 0.020
    body_tolerance: float = 0.010

    def to_dict(self) -> Dict[str, Any]:
        return {
            "headline_height_ratio": round(self.headline_height_ratio, 4),
            "body_height_ratio": round(self.body_height_ratio, 4),
            "headline_tolerance": round(self.headline_tolerance, 4),
            "body_tolerance": round(self.body_tolerance, 4),
        }


@dataclass
class QrPresence:
    """Expected QR presence + trusted destination domain (advisory link to
    the QR stage's own domain classification -- never a second opinion)."""

    expected: bool = False
    trusted_domain: Optional[str] = None
    # Normalized region name (see LayoutRegion.name) where the QR should sit.
    position_region: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "expected": self.expected,
            "trusted_domain": self.trusted_domain,
            "position_region": self.position_region,
        }

@dataclass
class CertPattern:
    """One deterministic certificate/registration-number format.

    ``pattern`` is a full-match regular expression (``re.fullmatch``). A
    number that fails every listed pattern is a deterministic format
    violation -- the only reference signal allowed to be MODERATE strength.
    """

    pattern: str
    format_label: str = ""

    def matches(self, value: str) -> bool:
        try:
            return re.fullmatch(self.pattern, value.strip()) is not None
        except re.error:
            return False

    def to_dict(self) -> Dict[str, Any]:
        return {"pattern": self.pattern, "format_label": self.format_label}


@dataclass
class MetadataCharacteristics:
    """Producer strings the template's files normally carry / must never
    carry. Cross-checked against the metadata stage's observed producer."""

    expected_producers: List[str] = field(default_factory=list)
    forbidden_producers: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "expected_producers": list(self.expected_producers),
            "forbidden_producers": list(self.forbidden_producers),
        }


@dataclass
class PageProfile:
    """The versioned structural fingerprint of one document template."""

    institution: str                 # e.g. "CBSE"
    doc_type: str                    # e.g. "tenth_marksheet"
    version_id: str                  # e.g. "v1"
    years: Tuple[int, int]           # inclusive year range this version covers
    aspect: float                    # width / height of the page
    aspect_tolerance: float = 0.10
    regions: List[LayoutRegion] = field(default_factory=list)
    typography: Typography = field(default_factory=Typography)
    expected_fields: List[str] = field(default_factory=list)
    qr: QrPresence = field(default_factory=QrPresence)
    cert_patterns: List[CertPattern] = field(default_factory=list)
    metadata: MetadataCharacteristics = field(default_factory=MetadataCharacteristics)
    # Text keys an authentic document of this template always contains
    # (issuer name/colophon lines). Absence is weak evidence at most: OCR of
    # a poor scan can miss lines, so this never reaches MODERATE.
    colophon_keys: List[str] = field(default_factory=list)
    # Phase-2 transparency: every seeded profile is mock-labelled.
    is_mock: bool = True
    notes: str = ""

    # -- matching ----------------------------------------------------------
    def covers_year(self, year: Optional[int]) -> bool:
        """No year -> matches (let the comparator pick the best version)."""
        if year is None:
            return True
        return self.years[0] <= year <= self.years[1]

    def cert_matches(self, value: str) -> bool:
        """True when the value matches ANY registered pattern."""
        return any(p.matches(value) for p in self.cert_patterns)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "institution": self.institution,
            "doc_type": self.doc_type,
            "version_id": self.version_id,
            "years": list(self.years),
            "aspect": round(self.aspect, 4),
            "aspect_tolerance": round(self.aspect_tolerance, 4),
            "regions": [r.to_dict() for r in self.regions],
            "typography": self.typography.to_dict(),
            "expected_fields": list(self.expected_fields),
            "qr": self.qr.to_dict(),
            "cert_patterns": [p.to_dict() for p in self.cert_patterns],
            "metadata": self.metadata.to_dict(),
            "colophon_keys": list(self.colophon_keys),
            "is_mock": self.is_mock,
            "notes": self.notes,
        }

    # -- serialization -----------------------------------------------------
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PageProfile":
        """Rebuild from the JSON wire/registry form (tolerant of omissions)."""
        years = data.get("years") or [1900, 2999]
        return cls(
            institution=str(data.get("institution", "")),
            doc_type=str(data.get("doc_type", "")),
            version_id=str(data.get("version_id", "v1")),
            years=(int(years[0]), int(years[1])),
            aspect=float(data.get("aspect", 1.414)),
            aspect_tolerance=float(data.get("aspect_tolerance", 0.10)),
            regions=[
                LayoutRegion(
                    name=str(r["name"]),
                    purpose=str(r.get("purpose", "text")),
                    x=float(r["x"]), y=float(r["y"]),
                    w=float(r["w"]), h=float(r["h"]),
                    tolerance=float(r.get("tolerance", 0.12)),
                )
                for r in data.get("regions", [])
            ],
            typography=Typography(
                headline_height_ratio=float(
                    (data.get("typography") or {}).get(
                        "headline_height_ratio", 0.03
                    )
                ),
                body_height_ratio=float(
                    (data.get("typography") or {}).get("body_height_ratio", 0.012)
                ),
                headline_tolerance=float(
                    (data.get("typography") or {}).get(
                        "headline_tolerance", 0.020
                    )
                ),
                body_tolerance=float(
                    (data.get("typography") or {}).get("body_tolerance", 0.010)
                ),
            ),
            expected_fields=list(data.get("expected_fields", [])),
            qr=QrPresence(
                expected=bool((data.get("qr") or {}).get("expected", False)),
                trusted_domain=(data.get("qr") or {}).get("trusted_domain"),
                position_region=(data.get("qr") or {}).get("position_region"),
            ),
            cert_patterns=[
                CertPattern(
                    pattern=str(p["pattern"]),
                    format_label=str(p.get("format_label", "")),
                )
                for p in data.get("cert_patterns", [])
            ],
            metadata=MetadataCharacteristics(
                expected_producers=list(
                    (data.get("metadata") or {}).get("expected_producers", [])
                ),
                forbidden_producers=list(
                    (data.get("metadata") or {}).get("forbidden_producers", [])
                ),
            ),
            colophon_keys=list(data.get("colophon_keys", [])),
            is_mock=bool(data.get("is_mock", True)),
            notes=str(data.get("notes", "")),
        )

