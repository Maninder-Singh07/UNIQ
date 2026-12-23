"""
Step 2: QR code scan + university domain "ping".

- Uses OpenCV's built-in QRCodeDetector (no external zbar system dependency).
- For PDFs, each page is rasterized first.
- If a QR payload contains a URL, we try a best-effort real HTTP HEAD/GET
  request. Since most real university verification domains will not be
  reachable/registered in this environment, we fall back to a local mock
  "university registry" that simulates what the real ping would have told
  us (mirrors how a hackathon/demo would stub a government/university API).

Embedded-module note: ``cv2`` and ``numpy`` are imported lazily inside the
functions that need them (per src/backend/modules rules), so importing this
module never requires OpenCV. When OpenCV is unavailable the step reports
"no QR could be scanned" as a flag instead of raising, matching the original
"QR absent is not disqualifying" behaviour.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.dirname(__file__))
REGISTRY_PATH = os.path.join(BASE_DIR, "mock_data", "university_registry.json")

# SECURITY: never fetch a URL taken from an uploaded document's QR code
# (SSRF: internal metadata/localhost port scanning). Registry lookup only.


def _load_registry() -> Dict[str, Any]:
    with open(REGISTRY_PATH, "r") as f:
        return json.load(f)


def _images_from_path(file_path: str) -> List[Any]:
    import cv2
    import numpy as np

    ext = os.path.splitext(file_path)[1].lower()
    images: List[Any] = []

    if ext == ".pdf":
        try:
            from pdf2image import convert_from_path
            # First 3 pages at 150 DPI: source QRs (DigiLocker etc.) sit on
            # page 1; rasterizing every page at 200 DPI into a list is a
            # memory/CPU blow-up on 512 MB hosts for multi-page PDFs.
            pages = convert_from_path(file_path, dpi=150,
                                      first_page=1, last_page=3)
            for page in pages:
                arr = cv2.cvtColor(np.array(page.convert("RGB")), cv2.COLOR_RGB2BGR)
                images.append(arr)
        except Exception:
            pass
    else:
        img = cv2.imread(file_path)
        if img is not None:
            # QR detection does not need phone-photo resolution; cap the
            # long side so detectAndDecodeMulti stays cheap on 512 MB.
            if max(img.shape[:2]) > 1600:
                scale = 1600 / max(img.shape[:2])
                img = cv2.resize(img, (int(img.shape[1] * scale),
                                       int(img.shape[0] * scale)))
            images.append(img)

    return images


def _decode_qr_codes(images: List[Any]) -> List[str]:
    import cv2

    detector = cv2.QRCodeDetector()
    payloads = []
    for img in images:
        try:
            ok, decoded_info, points, _ = detector.detectAndDecodeMulti(img)
            if ok:
                for text in decoded_info:
                    if text:
                        payloads.append(text)
            else:
                text, _, _ = detector.detectAndDecode(img)
                if text:
                    payloads.append(text)
        except Exception:
            continue
    return payloads


def _ping_domain(url: str, registry: Dict[str, Any]) -> Dict[str, Any]:
    parsed = urlparse(url if "://" in url else f"https://{url}")
    domain = parsed.netloc or parsed.path

    ping_result: Dict[str, Any] = {"domain": domain, "url": url, "method": "mock_registry"}

    ping_result["real_http_status"] = None  # no live fetch, by design

    registry_entry = registry.get(domain)
    if registry_entry:
        ping_result.update(registry_entry)
        ping_result["found_in_registry"] = True
    else:
        ping_result["found_in_registry"] = False
        ping_result["domain_status"] = "NOT_FOUND"

    return ping_result


def check_qr(file_path: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "step": "qr_check",
        "qr_found": False,
        "payloads": [],
        "university_ping": None,
        "flags": [],
        "suspicious": False,
    }

    try:
        images = _images_from_path(file_path)
    except ImportError:
        # OpenCV (or numpy) not installed in this environment. QR scanning is a
        # best-effort, non-disqualifying signal, so degrade to "no QR found" with
        # an explanatory flag rather than failing the document.
        result["flags"].append(
            "QR scanning is unavailable in this environment (OpenCV not installed); "
            "treating the document as having no scannable QR code."
        )
        return result

    if not images:
        result["flags"].append("Could not rasterize document to scan for QR codes.")
        return result

    payloads = _decode_qr_codes(images)
    if not payloads:
        result["flags"].append("No QR code detected on the document. Not automatically disqualifying, but no independent QR-based verification is available.")
        return result

    result["qr_found"] = True
    result["payloads"] = payloads

    from .qr_payloads import parse_qr_payload

    parsed_payloads = [parse_qr_payload(p) for p in payloads]
    result["parsed_payloads"] = parsed_payloads
    for parsed in parsed_payloads:
        if parsed["kind"] == "digilocker_uri":
            result["flags"].append(
                "QR encodes a DigiLocker document URI "
                f"({parsed.get('issuer_name') or parsed['issuer_code']} / "
                f"{parsed.get('doctype_name') or parsed['doctype_code']}); "
                "verify the live record in the DigiLocker app/API.")
            result["digilocker_uri"] = parsed
        if parsed.get("lookalike"):
            result["flags"].append(
                f"QR link host '{parsed['host']}' imitates an official "
                "verification brand from a non-official domain "
                "(phishing-QR pattern).")
            result["suspicious"] = True
            result["qr_lookalike_domain"] = True
    if result.get("qr_lookalike_domain"):
        return result

    registry = _load_registry()
    url_payload = next((p for p in payloads if re.match(r"^https?://|^[\w.-]+\.[a-z]{2,}(/|$)", p, re.I)), payloads[0])

    ping = _ping_domain(url_payload, registry)
    result["university_ping"] = ping
    # Dot-boundary host check: bare endswith("gov.in") also matched
    # evilgov.in, and endswith("edu") matched fakeedu hosts.
    from .qr_payloads import is_trusted_host
    if is_trusted_host(ping["domain"]):
        result["flags"].append(f"QR points to an official domain ({ping['domain']}) - strong source evidence.")
        result["qr_trusted_domain"] = True
        return result

    if ping.get("found_in_registry") and ping.get("domain_status") == "ACTIVE":
        result["flags"].append(f"QR verification link resolves to a registered, active university domain: {ping.get('university_name')}.")
    else:
        result["flags"].append(f"QR link domain '{ping['domain']}' is NOT found in the trusted university registry (status: {ping.get('domain_status')}).")
        result["suspicious"] = True

    return result
