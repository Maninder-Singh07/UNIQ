"""Smart document-forensics core: fake-vs-real signals with honest evidence.

Layered classical forensics (no single signal proves fraud):
  * metadata      -- EXIF/PDF producer design-tool signatures, date gaps,
                     PDF incremental-update (multiple %%EOF) traces
  * flat patch    -- locally noise-free rectangles inside an otherwise
                     noisy scan (white-out + retype edits)
  * ELA blocks    -- gradient-normalised block error-level outliers with
                     spatial clustering (global max ELA is meaningless:
                     genuine sharp text/PNGs score higher than forgeries)
  * noise map     -- high-pass residual inconsistency between regions
  * copy-move     -- SIFT self-matching displacement clusters (cloned
                     stamps/signatures), glyph-repetition aware threshold
  * PDF structure -- font/size outlier spans, white overlay rectangles
                     masking original text, embedded-image count
  * too-clean     -- zero sensor/scan noise everywhere (AI-rendered or
                     born-digital; WEAK only, genuine digital exports
                     look the same -- never suspicious alone)

Scoring: each signal carries strength + confidence. ``suspicious`` needs
either one strong signal or corroboration from >=2 independent signal
families. Weak signals alone only flag for human review downstream;
nothing here auto-rejects a document.
"""
from __future__ import annotations

import io
import os
import re
from collections import Counter
from typing import Any, Dict, List

DESIGN_TOOLS = (
    "photoshop", "canva", "gimp", "illustrator", "lightroom",
    "pixelmator", "affinity", "snapseed", "picsart", "figma",
    "adobe indesign", "adobe photoshop",
)
TRUSTED_PRODUCERS = (
    "scanner", "camscanner", "canon", "epson", "hp scan", "xerox",
    "digilocker", "paperless",
)


def _signal(kind, family, strength, confidence, detail, **payload):
    return {"kind": kind, "family": family, "strength": strength,
            "confidence": round(float(confidence), 2), "detail": detail,
            "payload": payload}


def _blocks(a, bs=32):
    h, w = a.shape[:2]
    return [[a[y:y + bs, x:x + bs] for x in range(0, w - bs + 1, bs)]
            for y in range(0, h - bs + 1, bs)]


def _largest_cluster(mask) -> int:
    """Largest 4-connected cluster of True cells (block grid)."""
    import numpy as np
    seen = np.zeros_like(mask, dtype=bool)
    best = 0
    rows, cols = mask.shape
    for i in range(rows):
        for j in range(cols):
            if mask[i, j] and not seen[i, j]:
                stack, size = [(i, j)], 0
                seen[i, j] = True
                while stack:
                    y, x = stack.pop(); size += 1
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < rows and 0 <= nx < cols and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True; stack.append((ny, nx))
                best = max(best, size)
    return best


def _image_signals(path: str) -> List[Dict[str, Any]]:
    signals: List[Dict[str, Any]] = []
    try:
        import cv2
        import numpy as np
        from PIL import Image
    except ImportError:
        return signals
    img = cv2.imread(path)
    if img is None:
        return signals
    try:
        raw = open(path, "rb").read(2_000_000).lower()
        if b"c2pa" in raw or b"jumbf" in raw or b"contentcredentials" in raw:
            signals.append(_signal(
                "c2pa_provenance_present", "signature", "weak", 0.6,
                "C2PA Content Credentials markers present; cryptographic "
                "validation runs in the digital_signature stage "
                "(c2pa_check) -- markers alone prove nothing."))
    except Exception:
        pass
    if min(img.shape[:2]) < 500:
        signals.append(_signal(
            "low_resolution_reupload", "quality", "weak", 0.6,
            "Image is low resolution; ask for a clearer re-upload before "
            "judging authenticity.",
            width=int(img.shape[1]), height=int(img.shape[0])))
    # Cap work: forensics statistics survive downscale; keep 8x8-ish grid sane.
    h, w = img.shape[:2]
    if max(h, w) > 1600:
        scale = 1600 / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    resid = gray - cv2.GaussianBlur(gray, (0, 0), 1.2)
    grad = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3),
                         cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    nb, gb = _blocks(resid), _blocks(grad)
    noise = np.array([[b.std() for b in r] for r in nb])
    gmean = np.array([[b.mean() for b in r] for r in gb])
    noise_med = float(np.median(noise))

    # -- too-clean / AI-rendered look (weak only) -------------------------
    flat_frac = float(((noise < 0.9) & (gmean < 4)).mean())
    if noise_med < 0.35 and flat_frac > 0.4:
        signals.append(_signal(
            "too_clean_no_noise", "noise", "weak", 0.45,
            "Image has essentially no scan/camera noise anywhere; "
            "consistent with a born-digital or AI-rendered document. "
            "Genuine digital exports look the same, so this alone "
            "proves nothing.",
            noise_median=round(noise_med, 3), flat_fraction=round(flat_frac, 3)))

    # -- flat patch inside a noisy scan (white-out + retype) --------------
    if noise_med > 0.9:
        flat = (noise < 0.9) & (gmean < 4)
        # ignore outer frame blocks (page margins are legitimately blank)
        interior = flat.copy()
        if interior.shape[0] > 2 and interior.shape[1] > 2:
            interior[[0, -1], :] = False; interior[:, [0, -1]] = False
        cluster = _largest_cluster(interior)
        if cluster >= 2:
            signals.append(_signal(
                "flat_patch_in_scan", "noise", "moderate", 0.72,
                f"A {cluster}-block region is completely noise-free while "
                "the rest of the scan has normal grain -- typical of a "
                "whited-out area retyped/pasted over.",
                flat_cluster_blocks=cluster, noise_median=round(noise_med, 2)))

    # -- block ELA outliers (gradient-normalised, clustered) --------------
    try:
        pil = Image.open(path).convert("RGB")
        if max(pil.size) > 1600:
            pil.thumbnail((1600, 1600))
        buf = io.BytesIO(); pil.save(buf, "JPEG", quality=90); buf.seek(0)
        ela = np.abs(np.asarray(pil).astype(np.float32)
                     - np.asarray(Image.open(buf)).astype(np.float32)).mean(axis=2)
        if ela.shape != gray.shape:
            ela = cv2.resize(ela, (gray.shape[1], gray.shape[0]))
        eb = _blocks(ela)
        ela_n = np.array([[eb[i][j].mean() / (1 + gb[i][j].mean() / 8)
                           for j in range(len(eb[0]))] for i in range(len(eb))])
        med = np.median(ela_n)
        mad = max(np.median(np.abs(ela_n - med)) * 1.4826, 0.08)
        z = (ela_n - med) / mad
        hot = z > 7
        cluster = _largest_cluster(hot)
        if cluster >= 6:
            signals.append(_signal(
                "ela_block_cluster", "ela", "moderate", 0.68,
                f"Error-level analysis shows a contiguous {cluster}-block "
                "region whose compression history differs from the rest "
                "of the document (possible spliced/pasted content).",
                hot_cluster_blocks=cluster, max_z=round(float(z.max()), 1)))
    except Exception:
        pass

    # -- copy-move via SIFT self-matching ---------------------------------
    # Free the float32 maps SIFT does not need (grad is reused below).
    del resid, nb, gb
    # Memory guard (512 MB hosts): SIFT's scale-space pyramid at the 1600px
    # forensics cap peaks ~+280 MB RSS (measured 23 Dec 2026: full pipeline
    # 607 MB -> Render free-tier OOM kill mid-verify). Run SIFT on a
    # <=800px copy instead (peak ~+100 MB) and scale the displacement
    # threshold by the same factor so the geometry test is unchanged.
    # Copy-move separation re-measured at 800px on the synthetic suite:
    # cloned-stamp cluster 42 vs <=6 for genuine/clean documents, so the
    # >=34 cluster threshold below is unchanged.
    try:
        sift_gray = gray.astype(np.uint8)
        sift_scale = 1.0
        if max(sift_gray.shape) > 800:
            sift_scale = 800 / max(sift_gray.shape)
            sift_gray = cv2.resize(
                sift_gray,
                (int(sift_gray.shape[1] * sift_scale),
                 int(sift_gray.shape[0] * sift_scale)))
        sift = cv2.SIFT_create(nfeatures=2500)
        kp, des = sift.detectAndCompute(sift_gray, None)
        if des is not None and len(kp) > 40:
            bf = cv2.BFMatcher()
            disp = Counter()
            for mlist in bf.knnMatch(des, des, k=3):
                for m in mlist:
                    if m.queryIdx == m.trainIdx or m.distance >= 45:
                        continue
                    p1 = np.array(kp[m.queryIdx].pt); p2 = np.array(kp[m.trainIdx].pt)
                    if np.linalg.norm(p1 - p2) > 80 * sift_scale:
                        disp[tuple(np.round(p2 - p1).astype(int))] += 1
                        break
            top = disp.most_common(1)[0][1] if disp else 0
            # Repeated glyphs/borders create baseline clusters (~<=27 in
            # eval); a cloned stamp/signature stands well above it.
            if top >= 34:
                signals.append(_signal(
                    "copy_move_clone", "copy_move", "strong", 0.8,
                    f"{top} keypoints match an identical region elsewhere "
                    "in the document at a constant offset -- a cloned "
                    "stamp, signature or block.",
                    displacement_cluster=top))
    except Exception:
        pass
    # -- baseline drift + stroke sharpness (retyped text sits/sharpens
    #    differently from printed text on the same page) ------------------
    try:
        _, bw = cv2.threshold(gray.astype(np.uint8), 0, 255,
                              cv2.THRESH_OTSU + cv2.THRESH_BINARY_INV)
        n, lab, stats, cent = cv2.connectedComponentsWithStats(bw, 8)
        comps = []
        for i in range(1, n):
            x, y, cw, ch, area = stats[i]
            if 4 <= cw <= 60 and 8 <= ch <= 60 and area >= 25:
                roi = grad[y:y + ch, x:x + cw][lab[y:y + ch, x:x + cw] == i]
                comps.append((y + ch, float(roi.mean()) if roi.size else 0.0))
        if len(comps) >= 40:
            bottoms = np.array([c[0] for c in comps], dtype=np.float32)
            # group into text rows by bottom clustering (tolerance 6px)
            rows: List[List[int]] = []
            for idx in np.argsort(bottoms):
                if rows and abs(bottoms[idx] - np.median(bottoms[rows[-1]])) <= 6:
                    rows[-1].append(idx)
                else:
                    rows.append([idx])
            drifted = 0
            for row in rows:
                if len(row) >= 8:
                    med = np.median(bottoms[row])
                    drifted += int((np.abs(bottoms[row] - med) > 4).sum())
            if drifted >= 6:
                signals.append(_signal(
                    "baseline_drift", "layout", "weak", 0.55,
                    f"{drifted} characters sit >4px off their text-row "
                    "baseline, suggesting pasted/retyped text.",
                    drifted_chars=drifted))
            sharp = np.array([c[1] for c in comps])
            med_s = np.median(sharp)
            if med_s > 0:
                outlier = int((sharp > med_s * 1.9).sum())
                if outlier >= 6:
                    signals.append(_signal(
                        "stroke_sharpness_outlier", "layout", "weak", 0.55,
                        f"{outlier} characters are far sharper than the "
                        "document's printed text (digitally inserted text "
                        "on a scanned page).",
                        sharp_outliers=outlier))
    except Exception:
        pass

    # -- FFT periodic grid (AI-upscale/render artifacts; weak) ------------
    try:
        f = np.fft.fftshift(np.fft.fft2(gray - gray.mean()))
        mag = np.log1p(np.abs(f))
        cy, cx = np.array(mag.shape) // 2
        mag[cy - 3:cy + 4, :] = 0; mag[:, cx - 3:cx + 4] = 0
        peak = mag.max(); base = np.median(mag) + 3 * np.std(mag)
        if peak > base * 2.2:
            signals.append(_signal(
                "fft_periodic_grid", "ai", "weak", 0.4,
                "Periodic FFT peaks suggest AI upscaling/rendering grid "
                "artifacts. Weak signal only.",
                fft_peak_ratio=round(float(peak / max(base, 1e-6)), 2)))
    except Exception:
        pass
    return signals


def _pdf_signals(path: str) -> List[Dict[str, Any]]:
    signals: List[Dict[str, Any]] = []
    raw = b""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except Exception:
        pass
    if raw.count(b"%%EOF") > 1:
        signals.append(_signal(
            "pdf_incremental_updates", "metadata", "weak", 0.55,
            f"PDF has {raw.count(b'%%EOF')} end-of-file markers: it was "
            "edited and re-saved after creation (incremental update).",
            eof_markers=raw.count(b"%%EOF")))
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
    except Exception:
        return signals
    meta = doc.metadata or {}
    producer = f"{meta.get('producer','')} {meta.get('creator','')}".lower()
    for tool in DESIGN_TOOLS:
        if tool in producer:
            signals.append(_signal(
                "pdf_design_tool", "metadata", "moderate", 0.75,
                f"PDF Producer/Creator names the design tool '{tool}', "
                "not a scanner or official document generator.",
                producer=meta.get("producer", "")))
            break
    # creation vs modification gap
    def _date(s):
        m = re.search(r"D:(\d{4})(\d{2})(\d{2})", s or "")
        return tuple(map(int, m.groups())) if m else None
    created, modified = _date(meta.get("creationDate")), _date(meta.get("modDate"))
    if created and modified and modified > created:
        signals.append(_signal(
            "pdf_modified_after_creation", "metadata", "weak", 0.5,
            f"PDF was modified ({modified}) after creation ({created}).",
            created=str(created), modified=str(modified)))

    fonts: Counter = Counter()
    spans = []
    white_overlays = 0
    for page in doc:
        d = page.get_text("dict")
        for block in d.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if span.get("text", "").strip():
                        spans.append(span)
                        fonts[(span["font"], round(span["size"], 1))] += len(span["text"])
        for drawing in page.get_drawings():
            fill = drawing.get("fill")
            rect = drawing["rect"]
            if fill and all(c > 0.97 for c in fill) and 20 < rect.width < 400 and 5 < rect.height < 80:
                white_overlays += 1
    if spans and fonts:
        total_chars = sum(fonts.values())
        (main_font, _), main_chars = fonts.most_common(1)[0]
        for (font, size), chars in fonts.items():
            # A tiny amount of text in a different typeface = retyped value.
            if font != main_font and chars <= max(12, total_chars * 0.04):
                sample = next((s["text"] for s in spans if s["font"] == font), "")
                signals.append(_signal(
                    "pdf_font_outlier", "font", "moderate", 0.74,
                    f"Short text '{sample[:24]}' is set in {font} {size}pt "
                    f"while the document body uses {main_font} -- typical "
                    "of a value edited in afterwards.",
                    font=font, size=size, chars=chars, main_font=main_font))
                break
    if white_overlays:
        signals.append(_signal(
            "pdf_white_overlay", "layout", "moderate", 0.7,
            f"{white_overlays} white filled rectangle(s) sit over the page "
            "content layer, a common way to mask original values before "
            "typing replacements.",
            white_overlays=white_overlays))
    # Digital signature presence (pyHanko-grade validation needs cert
    # chain; presence alone is noted, only issuer/signature earns trust)
    try:
        sig_fields = [w for page in doc for w in page.widgets()
                      if w.field_type_string == "Signature"]
    except Exception:
        sig_fields = []
    if sig_fields or b"/ByteRange" in raw:
        signals.append(_signal(
            "pdf_digital_signature_present", "signature", "weak", 0.6,
            "PDF carries a digital-signature field/ByteRange; validate "
            "the certificate chain (e.g. pyHanko) before trusting it."))
    return signals


def _exif_signals(path: str) -> List[Dict[str, Any]]:
    signals: List[Dict[str, Any]] = []
    try:
        from PIL import Image
        from PIL.ExifTags import TAGS
        img = Image.open(path)
        exif = img.getexif() or {}
        tags = {TAGS.get(k, k): v for k, v in exif.items()}
    except Exception:
        return signals
    software = str(tags.get("Software") or tags.get("ProcessingSoftware") or "")
    for tool in DESIGN_TOOLS:
        if tool in software.lower():
            signals.append(_signal(
                "exif_design_tool", "metadata", "moderate", 0.75,
                f"EXIF Software tag reads '{software}' -- a design/editing "
                "tool, not a scanner or camera.",
                software=software))
            break
    return signals


_MRZ_DATE_CONFUSABLES = str.maketrans(
    {"O": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5",
     "G": "6", "B": "8"})


def _mrz_check(field: str, digit: str):
    """ICAO 9303 7-3-1 check digit; None when digit itself unreadable."""
    if not digit.isdigit():
        return None

    def val(c):
        return int(c) if c.isdigit() else (0 if c == "<" else ord(c) - 55)

    total = sum(val(c) * (7, 3, 1)[i % 3] for i, c in enumerate(field))
    return total % 10 == int(digit)


def _mrz_date_field(field: str) -> str:
    """Date fields are digits-only; repair classic OCR letter confusions
    (O->0, I->1, ...) before checksum so a misread glyph is not
    reported as a fabricated MRZ. Never applied to document numbers,
    where letters are legitimate."""
    return field.translate(_MRZ_DATE_CONFUSABLES) \
        if any(c.isalpha() for c in field) else field


def _mrz_signals(ocr_text: str) -> List[Dict[str, Any]]:
    """ICAO Doc 9303 MRZ check digits: TD3 (passport, 2x44) incl. the
    composite digit, and TD1 (ID card, 3x30). Exact line lengths only:
    a truncated/merged OCR line shifts every field, and checking it
    would manufacture false positives. NOTE: MRZ checksums prove only
    internal consistency -- anyone can compute them. Authenticity
    needs the NFC chip (BAC/PACE + passive authentication against the
    ICAO PKD), which a photo upload cannot provide."""
    signals: List[Dict[str, Any]] = []
    lines = [re.sub(r"[^A-Z0-9<]", "", ln.upper())
             for ln in (ocr_text or "").splitlines()]
    lines = [ln for ln in lines if ln.count("<") >= 2]

    def fail(which: str) -> None:
        signals.append(_signal(
            "mrz_checksum_fail", "mrz", "strong", 0.85,
            f"Machine-readable zone {which} check digit (7-3-1) does "
            "not match its field -- the MRZ was altered or fabricated.",
            failed_check=which))

    def expiry_signal(yymmdd: str) -> None:
        # Weak only: an expired passport is an eligibility problem,
        # not forgery evidence.
        if len(yymmdd) == 6 and yymmdd.isdigit():
            import datetime as _dt
            year = 2000 + int(yymmdd[:2])
            try:
                expiry = _dt.date(year, int(yymmdd[2:4]), int(yymmdd[4:6]))
            except ValueError:
                signals.append(_signal(
                    "mrz_expiry_invalid", "mrz", "moderate", 0.7,
                    "MRZ expiry date is not a real calendar date."))
                return
            if expiry < _dt.date.today():
                signals.append(_signal(
                    "mrz_document_expired", "mrz", "weak", 0.9,
                    f"MRZ expiry date {expiry.isoformat()} has passed; "
                    "a renewed travel document will be needed.",
                    expiry=expiry.isoformat()))

    for ln in lines:
        if len(ln) == 44:  # TD3 line 2
            dob, expiry = _mrz_date_field(ln[13:19]), _mrz_date_field(ln[21:27])
            checks = {
                "document number": _mrz_check(ln[0:9], ln[9]),
                "date of birth": _mrz_check(dob, ln[19]),
                "expiry date": _mrz_check(expiry, ln[27]),
            }
            if ln[42].isdigit():  # personal-number check (may be '<')
                checks["personal number"] = _mrz_check(ln[28:42], ln[42])
            composite_src = (ln[0:10] + dob + ln[19] + expiry + ln[27:43])
            checks["composite"] = _mrz_check(composite_src, ln[43])
            for which, ok in checks.items():
                if ok is False:
                    fail(which)
                    break  # one strong signal per MRZ is enough
            expiry_signal(expiry)
    for i in range(len(lines) - 2):  # TD1: three consecutive 30-char lines
        l1, l2, _l3 = lines[i:i + 3]
        if not (len(l1) == len(l2) == 30):
            continue
        dob, expiry = _mrz_date_field(l2[0:6]), _mrz_date_field(l2[8:14])
        checks = {
            "document number": _mrz_check(l1[5:14], l1[14]),
            "date of birth": _mrz_check(dob, l2[6]),
            "expiry date": _mrz_check(expiry, l2[14]),
            "composite": _mrz_check(
                l1[5:30] + dob + l2[6] + expiry + l2[14]
                + l2[18:29], l2[29]),
        }
        for which, ok in checks.items():
            if ok is False:
                fail(which)
                break
        expiry_signal(expiry)
    return signals


def _arithmetic_signals(ocr_text: str) -> List[Dict[str, Any]]:
    """Marks arithmetic: edited marks often break total/percentage maths."""
    signals: List[Dict[str, Any]] = []
    text = ocr_text or ""
    subjects = {}
    for subj in ("english", "mathematics", "maths", "physics", "chemistry",
                 "biology", "computer", "hindi", "social"):
        m = re.search(rf"{subj}\D{{0,12}}?(\d{{1,3}})(?:\.\d+)?\b", text, re.I)
        if m and int(m.group(1)) <= 100:
            subjects[subj] = int(m.group(1))
    pct_m = re.search(r"percentage\D{0,12}?(\d{1,3}(?:\.\d+)?)", text, re.I)
    total_m = re.search(r"(?:grand\s*)?total\D{0,12}?(\d{2,4})\b", text, re.I)
    if len(subjects) >= 3 and pct_m:
        avg = sum(subjects.values()) / len(subjects)
        pct = float(pct_m.group(1))
        # Percentage may include subjects not listed; only flag gross gaps.
        if abs(avg - pct) > 12:
            signals.append(_signal(
                "marks_arithmetic_mismatch", "arithmetic", "moderate", 0.7,
                f"Listed subject marks average {avg:.1f} but stated "
                f"percentage is {pct} -- arithmetic does not add up, "
                "a common trace of edited marks.",
                subject_average=round(avg, 1), stated_percentage=pct,
                subjects=subjects))
    if len(subjects) >= 3 and total_m:
        total = int(total_m.group(1))
        if abs(sum(subjects.values()) - total) > 2 and total <= 100 * len(subjects):
            signals.append(_signal(
                "marks_total_mismatch", "arithmetic", "moderate", 0.7,
                f"Listed subject marks sum to {sum(subjects.values())} "
                f"but stated total is {total}.",
                computed_total=sum(subjects.values()), stated_total=total))
    return signals


def analyse_document(path: str, ocr_text: str = "") -> Dict[str, Any]:
    """Return {signals, suspicious, review_recommended, score, flags, tier}.

    3-tier mapping: auto_approve (no signals) / human_review (any
    suspicious signal) / auto_reject is NEVER returned by forensics
    alone -- rejection needs corroborating cross-check/registry failure
    downstream.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        signals = _pdf_signals(path)
    else:
        signals = _exif_signals(path) + _image_signals(path)
    signals += _mrz_signals(ocr_text) + _arithmetic_signals(ocr_text)

    weights = {"weak": 1, "moderate": 2, "strong": 3}
    scored = [s for s in signals if s["family"] not in ("signature", "quality")]
    score = sum(weights[s["strength"]] for s in scored)
    families = {s["family"] for s in scored if s["strength"] != "weak"}
    strong = any(s["strength"] == "strong" for s in scored)
    # A moderate signal flags for human review (downstream penalty caps at
    # FLAGGED, never REJECTED on forensics alone); weak signals need
    # corroboration from another family.
    moderate = any(s["strength"] == "moderate" for s in scored)
    suspicious = strong or moderate or len(families) >= 2 or score >= 3
    # HIGH_RISK needs two independent signal families (or one strong
    # deterministic signal like MRZ checksum / copy-move clone).
    risk_level = ("high_risk" if strong or len(families) >= 2
                  else "review" if suspicious else "low")
    return {
        "signals": signals,
        "forensic_score": score,
        "suspicious": bool(suspicious),
        "review_recommended": bool(signals),
        "tier": "human_review" if suspicious else "auto_approve",
        "risk_level": risk_level,
        "flags": [s["detail"] for s in signals],
    }
