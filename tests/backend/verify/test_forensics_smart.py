"""Smart forensics: synthetic genuine vs forged regression tests."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.backend.modules.verify.pipeline.forensics_core import (
    _arithmetic_signals, _mrz_signals, analyse_document)

SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
SANSB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _marksheet(seed=1, clean=False):
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", (1000, 1400), (252, 250, 244))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 960, 1360], outline=(30, 60, 120), width=4)
    d.ellipse([440, 70, 560, 190], outline=(160, 30, 30), width=5)
    d.text((500, 115), "CBSE", font=ImageFont.truetype(SANSB, 34),
           fill=(160, 30, 30), anchor="mm")
    d.text((500, 155), "DELHI", font=ImageFont.truetype(SANSB, 20),
           fill=(160, 30, 30), anchor="mm")
    rows = [("Name", "MANINDER SINGH"), ("Roll No", "12345678"),
            ("English", "92"), ("Mathematics", "88"), ("Percentage", "86.0")]
    y = 380
    for k, v in rows:
        d.text((120, y), k, font=ImageFont.truetype(SERIF, 28), fill=(0, 0, 0))
        d.text((560, y), v, font=ImageFont.truetype(SERIF, 28), fill=(0, 0, 0))
        y += 80
    if not clean:
        arr = np.asarray(img).astype(np.int16)
        img = Image.fromarray(np.clip(arr + rng.normal(0, 4, arr.shape), 0, 255).astype(np.uint8))
        img = img.filter(ImageFilter.GaussianBlur(0.4))
    return img


def test_genuine_scan_not_suspicious(tmp_path):
    p = tmp_path / "g.jpg"; _marksheet().save(p, quality=88)
    assert analyse_document(str(p))["suspicious"] is False


def test_edited_marks_flat_patch_flagged(tmp_path):
    img = _marksheet(); d = ImageDraw.Draw(img)
    d.rectangle([550, 690, 760, 745], fill=(255, 255, 255))
    d.text((560, 700), "98.6", font=ImageFont.truetype(SANSB, 32), fill=(0, 0, 0))
    p = tmp_path / "f.jpg"; img.save(p, quality=94)
    r = analyse_document(str(p))
    assert r["suspicious"] and any(s["kind"] == "flat_patch_in_scan" for s in r["signals"])


def test_copy_move_stamp_flagged(tmp_path):
    img = _marksheet(); img.paste(img.crop((430, 60, 570, 200)), (120, 1150))
    p = tmp_path / "c.jpg"; img.save(p, quality=90)
    r = analyse_document(str(p))
    assert any(s["kind"] == "copy_move_clone" for s in r["signals"])


def test_metadata_design_tool_flagged(tmp_path):
    img = _marksheet(); exif = Image.Exif(); exif[305] = "Adobe Photoshop 25.0"
    p = tmp_path / "m.jpg"; img.save(p, quality=90, exif=exif)
    assert analyse_document(str(p))["suspicious"]


def test_clean_digital_weak_only_never_suspicious(tmp_path):
    p = tmp_path / "clean.png"; _marksheet(clean=True).save(p)
    r = analyse_document(str(p))
    assert r["suspicious"] is False  # genuine digital exports look identical


def test_pdf_font_overlay_flagged(tmp_path):
    fitz = pytest.importorskip("fitz")
    doc = fitz.open(); page = doc.new_page(width=595, height=842)
    page.insert_text((80, 140), "Name: MANINDER SINGH", fontname="tiro", fontsize=13)
    page.insert_text((80, 220), "Percentage: 86.0", fontname="tiro", fontsize=13)
    page.draw_rect(fitz.Rect(170, 205, 260, 228), color=(1, 1, 1), fill=(1, 1, 1))
    page.insert_text((172, 220), "98.6", fontname="hebo", fontsize=15)
    doc.set_metadata({"producer": "Canon Scanner", "creator": "Canon Scanner"})
    p = tmp_path / "f.pdf"; doc.save(p)
    r = analyse_document(str(p))
    assert r["suspicious"] and r["risk_level"] == "high_risk"


def test_mrz_checksum():
    # TD3 line2 with deliberately wrong check digits
    bad = "12345678<0IND0506180M3001010<<<<<<<<<<<<<<00"
    assert _mrz_signals(bad)
    assert _mrz_signals("no mrz here") == []


def test_arithmetic_mismatch():
    text = "English 92 Mathematics 88 Physics 84 Chemistry 80 Percentage 98.6"
    assert _arithmetic_signals(text)
    ok = "English 92 Mathematics 88 Physics 84 Chemistry 80 Percentage 86.0"
    assert _arithmetic_signals(ok) == []
