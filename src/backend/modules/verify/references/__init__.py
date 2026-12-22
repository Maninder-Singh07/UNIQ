"""Reference-document library (Phase 2 -- reference learning).

An authorized, anonymized library of issuer document profiles. Profiles
describe the LEGITIMATE layout of official documents (normalized regions,
typography, expected fields, seal/logo/signature positions, QR presence,
certificate-number patterns, metadata characteristics), keyed

    Institution -> Document Type -> Version -> Year Range -> Profiles

The library never stores personal data: profiles are structural descriptors
derived from authorized reference documents, not copies of applicant files.

Design rules (Phase 2 spec):
* Reference comparison produces GRADED EVIDENCE only -- "layout_similarity:
  HIGH" supports authenticity, it never proves it (only crypto/issuer
  verification can produce STRONG evidence).
* Unknown/unmatched reference is a capability gap (neutral), never fraud.
* Legitimate variations (scan skew, recompression, minor redesigns) must
  not infer fraud: every comparison uses tolerances, and mismatches are
  weak evidence at most unless a deterministic pattern is violated.
"""

from .profiles import (
    CertPattern,
    LayoutRegion,
    MetadataCharacteristics,
    PageProfile,
    QrPresence,
    Typography,
)
from .registry import (
    ReferenceLibrary,
    library_inventory,
    load_default_library,
)

__all__ = [
    "CertPattern",
    "LayoutRegion",
    "MetadataCharacteristics",
    "PageProfile",
    "QrPresence",
    "ReferenceLibrary",
    "Typography",
    "library_inventory",
    "load_default_library",
]
