"""LOOP 4 tests: OCR stage + deterministic field extraction & cross-check.

OCR backends are injected as fakes, so these tests are fully deterministic
and never depend on Tesseract/Poppler binaries.
"""

import os
import tempfile

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.core.states import VerificationState
from src.backend.modules.verify.pipeline.engine import VerificationEngine
from src.backend.modules.verify.pipeline.stages.fields import (
    FieldExtractionStage,
    compare_field,
    extract_fields,
)
from src.backend.modules.verify.pipeline.stages.ocr import OcrStage
from src.backend.modules.verify.pipeline.stages.identify import IdentificationStage
from src.backend.modules.verify.pipeline.stages.inspect_file import (
    FileInspectionStage,
)

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24

MARKSHEET_TEXT = """
CBSE — Senior School Certificate Examination
Candidate Name : Ananya Sharma
Roll No : 22CS10045
Board : CBSE
Percentage : 94.2
Year : 2026
"""

PASSPORT_TEXT = """
REPUBLIC OF INDIA
Name : Priya Kulkarni
Passport No : P4471029
Nationality : INDIAN
Date of Birth : 12/05/2003
"""


def _tmp_png(data: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=".png")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _ctx(path, doc_type="tenth_marksheet", record=None, doc_id="d1"):
    return DocumentContext(
        doc_id=doc_id,
        student_id="LIVE-test",
        university_id="UNIV_IN_IGIT",
        declared_type=doc_type,
        file_path=path,
        filename=os.path.basename(path),
        trace_id="V-test",
        applicant_record=record or {},
    )


def _run_stages(ctx, ocr_image=None):
    """Run the implemented stage chain in order on one context."""
    FileInspectionStage().run(ctx)
    IdentificationStage().run(ctx)
    OcrStage(ocr_image=ocr_image).run(ctx)
    return FieldExtractionStage().run(ctx)


class TestOcrStage:
    def test_image_ocr_via_injected_backend(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        result = OcrStage(ocr_image=lambda p: MARKSHEET_TEXT).run(ctx)
        assert ctx.extracted["raw_text"] == MARKSHEET_TEXT.strip()
        assert ctx.extracted["ocr_method"] == "tesseract_ocr"
        assert result.meta["usable"] is True
        assert any(e.kind == "text_extracted" for e in result.evidence)

    def test_missing_ocr_tooling_is_capability_gap(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)

        def raise_import(path):
            raise ImportError("no pytesseract")

        result = OcrStage(ocr_image=raise_import).run(ctx)
        # Capability gap -> UNSUPPORTED hint, NEUTRAL evidence (not fraud).
        assert result.state_hint is VerificationState.UNSUPPORTED
        assert any(e.kind == "ocr_unavailable" for e in result.evidence)
        assert all(e.polarity is EvidencePolarity.NEUTRAL for e in result.evidence)

    def test_blank_image_after_ocr_runs(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        result = OcrStage(ocr_image=lambda p: "   ").run(ctx)
        # OCR ran but found nothing readable: weak refute, not UNSUPPORTED.
        assert result.state_hint is None
        assert any(e.kind == "no_text_extracted" for e in result.evidence)
        assert result.meta["usable"] is False

    def test_textless_pdf_routes_to_ocr_fallback(self):
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        fd, path = tempfile.mkstemp(suffix=".pdf")
        with os.fdopen(fd, "wb") as fh:
            writer.write(fh)

        ctx = _ctx(path, doc_type="sop")
        result = OcrStage(ocr_pdf=lambda p: "").run(ctx)
        assert ctx.extracted["ocr_method"] == "ocr_rasterized_pdf"
        assert result.meta["usable"] is False


class TestFieldExtraction:
    def test_label_extraction(self):
        found = extract_fields(
            MARKSHEET_TEXT,
            ["name", "roll_number", "board", "percentage", "exam_year"],
        )
        assert found["name"] == ("Ananya Sharma", 1.0)
        assert found["roll_number"] == ("22CS10045", 1.0)
        assert found["board"] == ("CBSE", 1.0)
        assert found["percentage"] == ("94.2", 1.0)
        assert found["exam_year"] == ("2026", 1.0)

    def test_bare_percentage_fallback_half_confidence(self):
        found = extract_fields("Result: 88.5 % overall\n", ["percentage"])
        assert found["percentage"] == ("88.5", 0.5)

    def test_passport_fields(self):
        found = extract_fields(
            PASSPORT_TEXT, ["name", "passport_number", "nationality"]
        )
        assert found["name"] == ("Priya Kulkarni", 1.0)
        assert found["passport_number"] == ("P4471029", 1.0)
        assert found["nationality"] == ("INDIAN", 1.0)

    def test_compare_field_exact_and_fuzzy(self):
        from rapidfuzz import fuzz

        assert compare_field("Ananya Sharma", "Ananya Sharma", fuzz) == (
            "match",
            100.0,
        )
        verdict, score = compare_field("Ananya Sharma", "Ananya Sharrna", fuzz)
        assert verdict == "match"  # partial_ratio forgives OCR noise
        assert score < 100

    def test_compare_field_mismatch(self):
        from rapidfuzz import fuzz

        verdict, score = compare_field("Meera Nair", "Rohan Verma", fuzz)
        assert verdict == "mismatch"
        assert score < 60


class TestStageIntegration:
    def test_matching_document_is_verified(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(
            path,
            doc_type="tenth_marksheet",
            record={
                "name": "Ananya Sharma",
                "roll_number": "22CS10045",
                "board": "CBSE",
                "percentage": "94.2",
                "exam_year": "2026",
            },
        )
        result = _run_stages(ctx, ocr_image=lambda p: MARKSHEET_TEXT)
        kinds = [e.kind for e in result.evidence]
        assert "field_match" in kinds
        assert "field_mismatch" not in kinds

    def test_mismatching_field_refutes(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(
            path,
            doc_type="tenth_marksheet",
            record={"name": "Meera Nair", "percentage": "91.0"},
        )
        result = _run_stages(ctx, ocr_image=lambda p: MARKSHEET_TEXT)
        mismatches = [e for e in result.evidence if e.kind == "field_mismatch"]
        assert mismatches
        assert all(e.strength is EvidenceStrength.MODERATE for e in mismatches)

    def test_engine_end_to_end_with_fake_ocr(self):
        path = _tmp_png(PNG_HEAD)
        engine = VerificationEngine(
            stages={
                "file_inspection": FileInspectionStage(),
                "identification": IdentificationStage(),
                "ocr": OcrStage(ocr_image=lambda p: MARKSHEET_TEXT),
                "field_extraction": FieldExtractionStage(),
            }
        )
        ctx = _ctx(path, record={"name": "Ananya Sharma", "percentage": "94.2"})
        report = engine.run_application([ctx], ["tenth_marksheet"])
        doc = report["documents"][0]
        assert {s["stage"] for s in doc["stages"]} == {
            "file_inspection",
            "identification",
            "ocr",
            "field_extraction",
        }
        assert doc["decision"]["state"] == "VERIFIED"
        # All four implemented stages report ok.
        assert all(s["ok"] for s in doc["stages"])
        # Risk factors reference field evidence.
        factor_names = " ".join(f["name"] for f in doc["risk"]["factors"])
        assert "field_match" in factor_names