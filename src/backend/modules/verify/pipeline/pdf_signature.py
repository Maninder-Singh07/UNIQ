"""PDF digital-signature integrity validation via pyHanko.

Upstream: MatthiasValvekens/pyHanko (MIT, actively maintained).
Presence detection already exists in stages/signatures.py (pypdf AcroForm);
this module answers the harder question -- is the signed byte range
still intact, and does the signer chain to a trusted root?

Honest tiers (never over-claim):
  unsigned         -- no embedded signature (normal for scans)
  intact_untrusted -- digest matches, signer not chained to a trust root
                      we were given (self-signed / unknown CA). Integrity
                      proven, identity NOT proven.
  intact_trusted   -- digest matches AND chain validates to a trust root
  broken           -- signed content was modified after signing (strong
                      tamper signal)
  error            -- unreadable / not a PDF

pyHanko is optional at runtime: if it is not installed the function
returns status "unavailable" instead of crashing the pipeline.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional


def validate_pdf_signatures(
    path: str,
    trust_root_pems: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Validate embedded PDF signatures in *path*.

    trust_root_pems: optional list of PEM file paths for CA roots the
    operator trusts (e.g. a board/university CA). Without them a
    signature can at best be ``intact_untrusted``.
    """
    if not path or not os.path.isfile(path):
        return {"status": "error", "signatures": [],
                "detail": "File not found."}
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext
    except ImportError:
        return {"status": "unavailable", "signatures": [],
                "detail": "pyHanko not installed; signature integrity "
                          "not checked."}

    trust_roots = []
    for pem in trust_root_pems or []:
        try:
            from asn1crypto import x509 as asn1_x509
            from asn1crypto import pem as asn1_pem
            with open(pem, "rb") as fh:
                _, _, der = asn1_pem.unarmor(fh.read())
            trust_roots.append(asn1_x509.Certificate.load(der))
        except Exception:
            continue  # a bad trust-root file must not break verification

    signatures: List[Dict[str, Any]] = []
    try:
        with open(path, "rb") as fh:
            reader = PdfFileReader(fh, strict=False)
            embedded = list(reader.embedded_signatures)
            for sig in embedded:
                entry: Dict[str, Any] = {
                    "field_name": getattr(sig, "field_name", None),
                    "intact": None, "valid": None, "trusted": False,
                    "signer": None,
                }
                try:
                    if sig.signer_cert is not None:
                        entry["signer"] = sig.signer_cert.subject.human_friendly
                except Exception:
                    pass
                try:
                    status = validate_pdf_signature(
                        sig, ValidationContext(trust_roots=trust_roots))
                    entry["intact"] = bool(status.intact)
                    entry["valid"] = bool(status.valid)
                    entry["trusted"] = bool(status.trusted)
                except Exception as exc:  # malformed signature object
                    entry["intact"] = False
                    entry["error"] = type(exc).__name__
                signatures.append(entry)
    except Exception as exc:
        return {"status": "error", "signatures": signatures,
                "detail": f"Could not parse PDF signatures: {type(exc).__name__}"}

    if not signatures:
        return {"status": "unsigned", "signatures": [],
                "detail": "No embedded digital signature (common for scans)."}
    if any(s["intact"] is False for s in signatures):
        return {"status": "broken", "signatures": signatures,
                "detail": "Signed content was modified after signing."}
    if all(s["trusted"] for s in signatures):
        return {"status": "intact_trusted", "signatures": signatures,
                "detail": "Signature intact and chained to a trusted root."}
    return {"status": "intact_untrusted", "signatures": signatures,
            "detail": "Signature intact; signer identity not chained to a "
                      "trusted root, so identity is unproven."}
