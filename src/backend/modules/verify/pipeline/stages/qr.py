"""Stage 11 -- QR / barcode decode + SSRF-safe link policy.

Deterministic-first: decoding is code (OpenCV when installed). The v1 stage
made a LIVE HTTP request to whatever URL the QR contained -- an SSRF vector
(QR pointing at internal endpoints) and an unreliable signal. v2 NEVER
fetches QR URLs. Instead the payload's DOMAIN is checked against a static
trusted-domain registry (mock for demo, swap-in real registry later), and
network fetches are opt-in behind an injected callable with a hard allowlist.

Evidence policy: a QR whose domain is in the trusted registry is MODERATE
support; an untrusted/unknown domain is only WEAK refute (QR absence itself
stays neutral -- most genuine documents don't carry one).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from ...core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
    StageResult,
)
from ...core.trace import get_logger
from .base import Stage

logger = get_logger("qr")

# modules/verify/pipeline/stages/qr.py -> modules/verify/
_MODULE_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
_REGISTRY_PATH = os.path.join(_MODULE_DIR, "mock_data", "university_registry.json")

_URL_RE = re.compile(r"^https?://|^[\w.-]+\.[a-z]{2,}(/|$)", re.I)
# Internal-network targets a QR link must NEVER point at (SSRF guard).
_FORBIDDEN_HOST_PATTERNS = (
    "localhost", "127.0.0.1", "0.0.0.0", "169.254", "10.", "192.168.",
    "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.",
    "172.31.", ".internal", ".local", "metadata.google",
)


def _load_registry() -> Dict[str, Any]:
    try:
        with open(_REGISTRY_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def is_forbidden_host(host: str) -> bool:
    """SSRF guard: internal/loopback/metadata targets are always refused."""
    lowered = (host or "").lower()
    return any(pattern in lowered for pattern in _FORBIDDEN_HOST_PATTERNS)


def classify_payload(payload: str, registry: Dict[str, Any]) -> Dict[str, Any]:
    """Classify one decoded QR payload against the trusted-domain registry.

    Also parses DigiLocker document URIs (CBSE-MSTN-...) and flags
    lookalike hosts (digilocker-verify.example.com) -- a brand token on
    a non-official domain is the classic forged-marksheet phishing QR.
    Official hosts (gov.in/nic.in/ac.in/... with a dot boundary) are
    trusted even when absent from the mock university registry.
    """
    from ..qr_payloads import parse_qr_payload

    parsed_payload = parse_qr_payload(payload or "")
    if parsed_payload["kind"] == "digilocker_uri":
        return {"kind": "digilocker_uri", "domain": None, "trusted": False,
                "forbidden": False, "lookalike": False,
                "digilocker": parsed_payload}
    if not _URL_RE.match(payload or ""):
        return {"kind": "other", "domain": None, "trusted": False}
    parsed = urlparse(payload if "://" in payload else f"https://{payload}")
    domain = (parsed.netloc or parsed.path or "").split("/")[0].lower()
    domain = domain.split("@")[-1].split(":")[0]
    entry = registry.get(domain)
    forbidden = is_forbidden_host(domain)
    return {
        "kind": "url",
        "domain": domain,
        "trusted": bool(
            (entry and entry.get("domain_status") == "ACTIVE")
            or parsed_payload.get("trusted")),
        "registry_name": (entry or {}).get("university_name"),
        "forbidden": forbidden,
        "lookalike": bool(parsed_payload.get("lookalike")),
        "embedded_uri": parsed_payload.get("embedded_uri"),
    }


class QrBarcodeStage(Stage):
    """Decode QR/barcodes; classify domains; never fetch arbitrary URLs."""

    name = "qr_barcode"

    def __init__(
        self,
        registry: Optional[Dict[str, Any]] = None,
        decode: Optional[Callable[[str], List[str]]] = None,
        fetch: Optional[Callable[[str], Dict[str, Any]]] = None,
    ):
        # Injectable for tests: registry, decoder and (optional) fetcher.
        self._registry = registry if registry is not None else _load_registry()
        self._decode = decode or self._opencv_decode
        self._fetch = fetch  # None -> network fetching disabled (default)

    @staticmethod
    def _opencv_decode(path: str) -> List[str]:
        """Best-effort OpenCV QR decode; [] when unavailable/unreadable."""
        try:
            import cv2  # lazy, optional dependency
        except ImportError:
            return []
        try:
            detector = cv2.QRCodeDetector()
            payloads: List[str] = []
            if path.lower().endswith(".pdf"):
                # Rasterizing PDFs for QR needs Poppler; skipped (v1 parity).
                return []
            img = cv2.imread(path)
            if img is None:
                return []
            # QR detection does not need phone-photo resolution (512 MB guard).
            if max(img.shape[:2]) > 1600:
                scale = 1600 / max(img.shape[:2])
                img = cv2.resize(img, (int(img.shape[1] * scale),
                                       int(img.shape[0] * scale)))
            ok, decoded, _, _ = detector.detectAndDecodeMulti(img)
            if ok:
                payloads.extend(t for t in decoded if t)
            if not payloads:
                text, _, _ = detector.detectAndDecode(img)
                if text:
                    payloads.append(text)
            return payloads
        except Exception:
            return []

    def run(self, ctx: DocumentContext) -> StageResult:
        result = StageResult(stage=self.name)
        payloads = self._decode(ctx.file_path)
        result.meta["payload_count"] = len(payloads)

        if not payloads:
            result.flags.append(
                "No QR/barcode detected. Not automatically disqualifying; "
                "most genuine documents do not carry one."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="no_qr_present",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail="No QR code or barcode found on the document.",
                )
            )
            return result

        url_payloads = [p for p in payloads if _URL_RE.match(p)]
        non_url = [p for p in payloads if not _URL_RE.match(p)]
        uri_payloads = []
        other_payloads = []
        for payload in non_url:
            info = classify_payload(payload, self._registry)
            if info["kind"] == "digilocker_uri":
                uri_payloads.append(info["digilocker"])
            else:
                other_payloads.append(payload)
        for uri in uri_payloads:
            # Structured issuer URI: moderate support. It proves the
            # QR encodes a well-formed DigiLocker pointer, NOT that
            # the record exists -- that needs the DigiLocker API/app.
            result.evidence.append(
                EvidenceItem(
                    kind="qr_digilocker_uri",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.75,
                    detail=(
                        "QR encodes a DigiLocker document URI "
                        f"({uri.get('issuer_name') or uri['issuer_code']} / "
                        f"{uri.get('doctype_name') or uri['doctype_code']}); "
                        "verify the live record in the DigiLocker app or "
                        "via the Requester API before treating it as "
                        "source-verified."
                    ),
                    payload={"issuer_code": uri["issuer_code"],
                             "doctype_code": uri["doctype_code"]},
                )
            )
        non_url = other_payloads
        if non_url:
            result.flags.append(
                f"{len(non_url)} non-URL payload(s) decoded (content marker)."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="qr_content_payload",
                    stage=self.name,
                    polarity=EvidencePolarity.NEUTRAL,
                    strength=EvidenceStrength.WEAK,
                    detail="A QR code carries a non-URL payload (e.g. an ID token).",
                )
            )

        for payload in url_payloads:
            self._classify_url(result, payload)

        # Optional live fetch ONLY through an injected, allowlisted fetcher.
        if self._fetch is not None and url_payloads:
            payload = url_payloads[0]
            info = classify_payload(payload, self._registry)
            if not info.get("forbidden"):
                try:
                    result.meta["fetch"] = self._fetch(payload)
                except Exception as exc:
                    result.flags.append(f"Optional QR fetch failed ({exc}).")
        return result

    def _classify_url(self, result: StageResult, payload: str) -> None:
        info = classify_payload(payload, self._registry)
        domain = info.get("domain")
        if info.get("forbidden"):
            # A QR pointing at internal infrastructure is a strong
            # manipulation signal -- forged docs do this to defeat naive
            # "did it load" checks.
            result.flags.append(
                f"QR link points at an internal/forbidden host '{domain}'."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="qr_forbidden_host",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.STRONG,
                    confidence=0.95,
                    detail=(
                        f"QR link '{domain}' targets internal or reserved "
                        "infrastructure -- never a legitimate issuer "
                        "verification endpoint."
                    ),
                    payload={"domain": domain},
                )
            )
        elif info.get("lookalike"):
            result.flags.append(
                f"QR link host '{domain}' imitates an official "
                "verification brand but is not an official domain."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="qr_lookalike_domain",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.STRONG,
                    confidence=0.9,
                    detail=(
                        f"QR link '{domain}' trades on a trusted brand "
                        "(DigiLocker/CBSE/API Setu) from a non-official "
                        "domain -- the standard phishing-QR pattern on "
                        "forged documents. Never enter credentials there."
                    ),
                    payload={"domain": domain},
                )
            )
        elif info.get("trusted"):
            result.evidence.append(
                EvidenceItem(
                    kind="qr_trusted_domain",
                    stage=self.name,
                    polarity=EvidencePolarity.SUPPORTS,
                    strength=EvidenceStrength.MODERATE,
                    confidence=0.8,
                    detail=(
                        "QR verification link resolves to the registered, "
                        f"active domain of {info.get('registry_name') or domain}."
                    ),
                    payload={"domain": domain},
                )
            )
        else:
            result.flags.append(
                f"QR link domain '{domain}' is not in the trusted registry."
            )
            result.evidence.append(
                EvidenceItem(
                    kind="qr_untrusted_domain",
                    stage=self.name,
                    polarity=EvidencePolarity.REFUTES,
                    strength=EvidenceStrength.WEAK,
                    confidence=0.6,
                    detail=(
                        f"QR link domain '{domain}' is not a registered "
                        "issuer verification domain."
                    ),
                    payload={"domain": domain},
                )
            )