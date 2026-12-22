"""C2PA Content Credentials validation via contentauth/c2pa-python.

Upstream: https://github.com/contentauth/c2pa-python (Apache-2.0/MIT),
official bindings for the C2PA Rust SDK. Pinned in requirements.txt;
the API changed across 0.x releases, so this module is written and
tested against the pinned version only.

Why: forensics_core only byte-sniffs for "c2pa"/"jumbf" markers. That
proves nothing -- a forged file can carry those bytes. This module
cryptographically validates the manifest: claim signature, assertion
hashes and the hard-binding asset hash. A post-signing edit flips the
validation state to Invalid (assertion.dataHash.mismatch).

Honest tiers (never over-claim, mirroring pdf_signature.py):
  no_manifest       -- no C2PA data (normal for scans/photos; neutral)
  intact_untrusted  -- manifest + asset hash validate, but the signer
                       does not chain to a trust anchor we accept.
                       Integrity proven, signer identity NOT proven.
  intact_trusted    -- validates AND no signingCredential.untrusted
                       failure (signer chains to a configured anchor)
  invalid           -- manifest present but validation failed (asset
                       modified after signing / broken claim signature)
  unavailable       -- c2pa-python not installed
  error             -- unreadable file / unsupported format

Trust anchors: set VERIFY_C2PA_TRUST_ANCHORS_PATH to a PEM file of
extra root CAs (e.g. the official C2PA trust list). Without it the
SDK's built-in anchors apply. Anchors are operator configuration,
never taken from the uploaded document.

AI disclosure: the c2pa.actions assertion carries digitalSourceType.
trainedAlgorithmicMedia / compositeWithTrainedAlgorithmicMedia means
the signer itself declares AI-generated content -- surfaced as
``ai_generated_declared`` so the stage can weigh it. Absence of a
manifest proves nothing about AI generation.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

_AI_SOURCE_TYPES = (
    "trainedalgorithmicmedia",
    "compositewithtrainedalgorithmicmedia",
)

# Failure codes that mean "content changed after signing" rather than
# merely "signer not on our trust list".
_TAMPER_CODES = (
    "assertion.datahash.mismatch",
    "assertion.bmffhash.mismatch",
    "assertion.hasheduri.mismatch",
    "claimsignature.mismatch",
    "claimsignature.insidevalidity",  # only a failure when expired
    "signingcredential.expired",
    "signingcredential.revoked",
    "signingcredential.invalid",
    "manifest.inaccessible",
    "manifest.multiple",
    "assertion.missing",
    "assertion.undeclared",
    "general.error",
)


def _reader(path: str, trust_anchors_pem: Optional[str]):
    import c2pa

    if trust_anchors_pem:
        settings = c2pa.Settings.from_dict(
            {"trust.user_anchors": trust_anchors_pem,
             "verify.verify_trust": True}
        )
        ctx = c2pa.Context(settings)
        return c2pa.Reader(path, context=ctx)
    return c2pa.Reader(path)


def validate_c2pa(
    path: str,
    trust_anchors_pem: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate the C2PA manifest in *path* (image/PDF/office formats).

    trust_anchors_pem: PEM text of extra trust roots. When None, the
    VERIFY_C2PA_TRUST_ANCHORS_PATH env var (a PEM file path) is used
    if set; otherwise SDK built-in anchors only.
    """
    base: Dict[str, Any] = {
        "status": "error", "signer": None, "issuer": None,
        "claim_generator": None, "actions": [],
        "ai_generated_declared": False, "failure_codes": [],
        "detail": "",
    }
    if not path or not os.path.isfile(path):
        base["detail"] = "File not found."
        return base
    try:
        import c2pa  # noqa: F401
    except ImportError:
        base["status"] = "unavailable"
        base["detail"] = ("c2pa-python not installed; Content Credentials "
                          "not validated.")
        return base

    if trust_anchors_pem is None:
        anchors_path = os.environ.get("VERIFY_C2PA_TRUST_ANCHORS_PATH")
        if anchors_path and os.path.isfile(anchors_path):
            try:
                with open(anchors_path, "r", encoding="utf-8") as fh:
                    trust_anchors_pem = fh.read()
            except OSError:
                trust_anchors_pem = None  # bad config must not break verify

    try:
        reader = _reader(path, trust_anchors_pem)
    except Exception as exc:
        name = type(exc).__name__
        if "ManifestNotFound" in name or "ManifestNotFound" in str(exc):
            base["status"] = "no_manifest"
            base["detail"] = ("No C2PA Content Credentials manifest "
                              "(common for scans and plain photos).")
        elif "Unsupported" in name or "unsupported" in str(exc).lower():
            base["status"] = "no_manifest"
            base["detail"] = "Format carries no C2PA manifest support."
        else:
            base["detail"] = f"Could not read C2PA data: {name}"
        return base

    try:
        # NOTE: reader.is_valid is True even for a tampered asset in
        # c2pa-python 0.39.x (it means "manifest parsed"); the verdict
        # is get_validation_state() + the failure codes. Verified by
        # sign->tamper probe, 22 Dec 2026.
        state = str(reader.get_validation_state())
        results = reader.get_validation_results() or {}
        active = results.get("activeManifest") or {}
        failures: List[Dict[str, Any]] = active.get("failure") or []
        failure_codes = [str(f.get("code", "")) for f in failures]
        base["failure_codes"] = failure_codes
        base["validation_state"] = state

        try:
            manifest = reader.get_active_manifest() or {}
        except Exception:
            manifest = {}
        if not manifest:
            try:
                store = json.loads(reader.json())
                label = store.get("active_manifest")
                manifest = (store.get("manifests") or {}).get(label) or {}
            except Exception:
                manifest = {}
        sig = manifest.get("signature_info") or {}
        base["signer"] = sig.get("common_name")
        base["issuer"] = sig.get("issuer")
        generators = manifest.get("claim_generator_info") or []
        if generators:
            base["claim_generator"] = generators[0].get("name")
        for assertion in manifest.get("assertions") or []:
            if str(assertion.get("label", "")).startswith("c2pa.actions"):
                for action in (assertion.get("data") or {}).get("actions") or []:
                    entry = {"action": action.get("action"),
                             "digital_source_type":
                                 action.get("digitalSourceType")}
                    base["actions"].append(entry)
                    source = str(entry["digital_source_type"] or "").lower()
                    if any(t in source for t in _AI_SOURCE_TYPES):
                        base["ai_generated_declared"] = True
    except Exception as exc:
        base["detail"] = f"C2PA validation failed to run: {type(exc).__name__}"
        return base
    finally:
        try:
            reader.close()
        except Exception:
            pass

    lowered = [c.lower() for c in base["failure_codes"]]
    tamper = [c for c in lowered
              if any(c.startswith(t) for t in _TAMPER_CODES)]
    untrusted = any("untrusted" in c for c in lowered)

    if state.lower() == "invalid" or tamper:
        base["status"] = "invalid"
        base["detail"] = (
            "C2PA manifest present but validation failed "
            f"({', '.join(base['failure_codes']) or state}) -- the asset "
            "was modified after signing or the claim signature is broken."
        )
    elif untrusted:
        base["status"] = "intact_untrusted"
        base["detail"] = (
            "C2PA manifest validates and the asset hash matches, but the "
            "signer does not chain to a trusted anchor -- integrity "
            "proven, signer identity unproven."
        )
    else:
        base["status"] = "intact_trusted"
        base["detail"] = (
            "C2PA manifest validates, asset hash matches, and the signer "
            "chains to a trusted anchor."
        )
    if base["ai_generated_declared"]:
        base["detail"] += (" The signer declares AI-generated content "
                           "(digitalSourceType trainedAlgorithmicMedia).")
    return base
