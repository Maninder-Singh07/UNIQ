"""512 MB host guards: verify pipeline must cap pixel counts before the
heavy stages (Tesseract / SIFT / QR). Regression for the 23 Dec 2026
Render free-tier OOM: a 1654x2339 JPG peaked at 607 MB RSS in-process
(SIFT scale-space at 1600px) and the instance was killed mid-verify."""
from PIL import Image

from src.backend.modules.verify.pipeline.ocr_extract import _preprocess
from src.backend.modules.verify.pipeline.qr_check import _images_from_path


def test_ocr_preprocess_downscales_phone_photo():
    img = Image.new("RGB", (3024, 4032), (250, 250, 250))
    out = _preprocess(img)
    assert max(out.size) == 1600  # OCR cap lowered 2200->1600 for 0.1-CPU timeout


def test_ocr_preprocess_upscales_small_image():
    img = Image.new("RGB", (800, 1000), (250, 250, 250))
    out = _preprocess(img)
    assert max(out.size) == 1000  # untouched: >=1000px needs no upscale
    small = _preprocess(Image.new("RGB", (500, 700), (250, 250, 250)))
    assert max(small.size) == 1120  # 1.6x cap for genuinely small images


def test_qr_images_capped(tmp_path):
    p = tmp_path / "big.jpg"
    Image.new("RGB", (3024, 4032), (250, 250, 250)).save(p, quality=80)
    images = _images_from_path(str(p))
    assert images and max(images[0].shape[:2]) <= 1600
