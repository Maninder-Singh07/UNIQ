"""
Step 3: OCR / text extraction + structured field extraction.

Pipeline (best practice: preprocess -> recognize with confidence -> parse):
  * Digital PDF  -> native text layer (exact, fast).
  * Scanned PDF  -> rasterize capped at 1600px long side with PyMuPDF
                    (no Poppler needed), OCR pages within a time budget.
  * Image        -> preprocess (grayscale, cap 1600px long side,
                    autocontrast) then ONE Tesseract LSTM pass
                    (--oem 1 --psm 6, OMP_THREAD_LIMIT=1) with confidence.
  * Always       -> regex field extraction (name, roll number, percentage,
                    DOB, board, exam year) so the verdict carries evidence,
                    not just a score.

Every failure degrades to flags + empty text; this step never raises.
"""
from __future__ import annotations

import os
import re
import time

# Render free tier = 0.1 CPU but Tesseract's OpenMP LSTM spawns a thread
# per visible core; spin-waiting threads burn the tiny CPU quota and a
# 2200px page blew the 30s timeout live (23 Dec 2026). Single-threaded
# OCR measured 3.6x faster on one core locally. Must be set before the
# tesseract subprocess spawns (pytesseract inherits this env).
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

# OCR long-side cap. Field extraction on a synthetic 1654x2339 marksheet
# (clean + blurred/noisy/rotated) was identical at 1200-2200px; 1600
# keeps margin for small print while roughly halving pixels vs 2200.
OCR_MAX_PX = 1600
OCR_TIMEOUT_S = 30
from typing import Any, Dict, List, Optional, Tuple


def _preprocess(img):
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(img).convert("L")
    w, h = img.size
    if max(w, h) > OCR_MAX_PX:
        scale = OCR_MAX_PX / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    elif max(w, h) < 1000:
        # Only genuinely small images benefit from upscale; enlarging a
        # 1200px page to 1600 just adds OCR time on weak CPUs.
        scale = min(1.6, 1400 / max(w, h))
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    # Autocontrast helps faded scans; sharpening showed no accuracy gain
    # in local tests, so it is dropped to save CPU.
    return ImageOps.autocontrast(img)


def _ocr_pil(img) -> Tuple[str, Optional[float]]:
    import pytesseract

    img = _preprocess(img)
    started = time.monotonic()
    data = pytesseract.image_to_data(
        img, config="--oem 1 --psm 6", output_type=pytesseract.Output.DICT,
        timeout=OCR_TIMEOUT_S,
    )
    words, confs, lines = [], [], {}
    for i, word in enumerate(data.get("text", [])):
        word = (word or "").strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except Exception:
            conf = -1
        if conf >= 0:
            confs.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
    text = "\n".join(" ".join(v) for v in lines.values())
    # Sparse-layout fallback is a second full OCR pass: only spend it when
    # the first pass was fast, so weak CPUs never pay double.
    if len(text.strip()) < 15 and time.monotonic() - started < 8:
        alt = pytesseract.image_to_string(img, config="--oem 1 --psm 11", timeout=15)
        if len(alt.strip()) > len(text.strip()):
            text = alt
    mean_conf = round(sum(confs) / len(confs), 1) if confs else None
    return text, mean_conf


def _ocr_image(path: str) -> Tuple[str, Optional[float]]:
    from PIL import Image

    with Image.open(path) as img:
        return _ocr_pil(img)


def _extract_pdf_text(path: str) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(path)
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return ""


def _ocr_pdf(path: str) -> Tuple[str, Optional[float]]:
    """Rasterize scanned PDF pages capped at OCR_MAX_PX (PyMuPDF) + OCR."""
    import io

    import pymupdf
    from PIL import Image

    texts, confs = [], []
    with pymupdf.open(path) as doc:
        # Time-budget pages: each scanned page is a full Tesseract run and
        # a 0.1-CPU host needs ~10x local time; stop after ~18s of OCR
        # (keeping partial text) instead of timing out with nothing.
        # Marksheets/certificates carry their evidence on the first pages.
        started = time.monotonic()
        for page in list(doc)[:6]:
            if texts and time.monotonic() - started > 18:
                break
            zoom = OCR_MAX_PX / max(page.rect.width, page.rect.height, 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            text, conf = _ocr_pil(img)
            texts.append(text)
            if conf is not None:
                confs.append(conf)
    mean_conf = round(sum(confs) / len(confs), 1) if confs else None
    return "\n".join(texts), mean_conf


_FIELD_PATTERNS = {
    "roll_number": r"(?:roll\s*(?:no\.?|number)|registration\s*(?:no\.?|number))\s*[:\-]?\s*([A-Z0-9\-/]{4,20})",
    "percentage": r"(?:percentage|percent|aggregate)\s*[:\-]?\s*(\d{1,3}(?:\.\d{1,2})?)\s*%?",
    "dob": r"(?:date of birth|d\.?o\.?b\.?)\s*[:\-]?\s*(\d{1,2}[-/ ](?:\d{1,2}|[A-Za-z]{3,9})[-/ ]\d{2,4})",
    "exam_year": r"(?:examination|exam|year of passing|passing year)[^\n]{0,40}?\b(20\d{2})\b",
    "name": r"(?:candidate'?s?\s+name|student'?s?\s+name|name)\s*[:\-]\s*([A-Za-z][A-Za-z .']{2,60})",
}
_BOARDS = ["CBSE", "ICSE", "ISC", "NIOS", "Central Board of Secondary Education",
           "Council for the Indian School Certificate", "State Board"]


def extract_fields(text: str) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    for key, pattern in _FIELD_PATTERNS.items():
        m = re.search(pattern, text, re.I)
        if m:
            fields[key] = m.group(1).strip(" .")
    for board in _BOARDS:
        if board.lower() in text.lower():
            fields["board"] = board
            break
    if "percentage" not in fields:  # bare "86.4%" anywhere
        m = re.search(r"\b(\d{2,3}(?:\.\d{1,2})?)\s*%", text)
        if m and float(m.group(1)) <= 100:
            fields["percentage"] = m.group(1)
    return fields


def extract_text(file_path: str) -> Dict[str, Any]:
    ext = os.path.splitext(file_path)[1].lower()
    result: Dict[str, Any] = {
        "step": "ocr_extract", "raw_text": "", "method": None,
        "char_count": 0, "flags": [], "ocr_confidence": None,
        "extracted_fields": {},
    }
    try:
        if ext == ".pdf":
            native = _extract_pdf_text(file_path)
            if len(native.strip()) >= 30:
                result["raw_text"], result["method"] = native, "native_pdf_text"
                result["ocr_confidence"] = 100.0
            else:
                text, conf = _ocr_pdf(file_path)
                result["raw_text"], result["method"] = text, "ocr_rasterized_pdf_ocr"
                result["ocr_confidence"] = conf
        else:
            text, conf = _ocr_image(file_path)
            result["raw_text"], result["method"] = text, "tesseract_ocr_preprocessed"
            result["ocr_confidence"] = conf
    except Exception as e:  # never crash the pipeline
        result["method"] = "unavailable"
        result["flags"].append(f"Text extraction could not run on this file ({e}).")

    result["char_count"] = len(result["raw_text"].strip())
    result["extracted_fields"] = extract_fields(result["raw_text"])
    if result["char_count"] < 15:
        result["flags"].append(
            "Very little text was extracted - document may be blank, blurry, "
            "or too low-resolution. Re-upload a clear, straight, full-page scan/photo.")
    conf = result["ocr_confidence"]
    if conf is not None and conf < 60 and result["method"] != "native_pdf_text":
        result["flags"].append(
            f"OCR confidence is low ({conf}%) - a clearer scan will verify more reliably.")
    return result
