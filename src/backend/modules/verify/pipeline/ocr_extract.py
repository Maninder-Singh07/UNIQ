"""
Step 3: OCR / text extraction + structured field extraction.

Pipeline (best practice: preprocess -> recognize with confidence -> parse):
  * Digital PDF  -> native text layer (exact, fast).
  * Scanned PDF  -> rasterize at 300 DPI with PyMuPDF (no Poppler needed),
                    then OCR each page.
  * Image        -> preprocess (grayscale, upscale small images toward
                    ~300 DPI, autocontrast, sharpen) then Tesseract LSTM
                    (--oem 1 --psm 6) with per-word confidence.
  * Always       -> regex field extraction (name, roll number, percentage,
                    DOB, board, exam year) so the verdict carries evidence,
                    not just a score.

Every failure degrades to flags + empty text; this step never raises.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple


def _preprocess(img):
    from PIL import Image, ImageFilter, ImageOps

    img = ImageOps.exif_transpose(img).convert("L")
    w, h = img.size
    # Downscale huge phone photos first: Tesseract time/RAM grow with pixel
    # count and 2200px on the long side is already past its ~300 DPI sweet
    # spot for a document page (512 MB host guard, 23 Dec 2026).
    if max(w, h) > 2200:
        scale = 2200 / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
        w, h = img.size
    # Upscale small phone photos toward Tesseract's ~300 DPI sweet spot.
    if max(w, h) < 1600:
        scale = min(2.0, 1600 / max(w, h))
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    img = ImageOps.autocontrast(img)
    return img.filter(ImageFilter.SHARPEN)


def _ocr_pil(img) -> Tuple[str, Optional[float]]:
    import pytesseract

    img = _preprocess(img)
    data = pytesseract.image_to_data(
        img, config="--oem 1 --psm 6", output_type=pytesseract.Output.DICT,
        timeout=30,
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
    if len(text.strip()) < 15:  # sparse layout fallback
        alt = pytesseract.image_to_string(img, config="--oem 1 --psm 11", timeout=30)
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
    """Rasterize scanned PDF pages at 300 DPI (PyMuPDF, no Poppler) + OCR."""
    import io

    import pymupdf
    from PIL import Image

    texts, confs = [], []
    with pymupdf.open(path) as doc:
        # Cap rasterized pages: each scanned page is a full Tesseract run
        # (~35-40s on a 0.1-CPU free tier); documents verified here are
        # marksheets/certificates, whose evidence is on the first pages.
        for page in list(doc)[:6]:
            # Cap raster size: huge page boxes at 300 DPI explode OCR time.
            zoom = min(300 / 72, 2000 / max(page.rect.width, page.rect.height, 1))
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
                result["raw_text"], result["method"] = text, "ocr_rasterized_pdf_300dpi"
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
