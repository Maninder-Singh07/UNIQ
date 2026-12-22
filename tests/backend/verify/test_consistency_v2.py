"""LOOP 5 tests: consistency, academic logic, forensics, cross-doc identity."""

import os
import tempfile

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
)
from src.backend.modules.verify.pipeline.engine import VerificationEngine
from src.backend.modules.verify.pipeline.stages.consistency import (
    AcademicLogicStage,
    InternalConsistencyStage,
)
from src.backend.modules.verify.pipeline.stages.crossdoc import (
    CrossDocumentIdentityStage,
    dates_match,
    names_match,
)
from src.backend.modules.verify.pipeline.stages.fields import FieldExtractionStage
from src.backend.modules.verify.pipeline.stages.forensics import (
    MetadataAnalysisStage,
    VisualForensicsStage,
)
from src.backend.modules.verify.pipeline.stages.identify import IdentificationStage
from src.backend.modules.verify.pipeline.stages.inspect_file import (
    FileInspectionStage,
)
from src.backend.modules.verify.pipeline.stages.ocr import OcrStage

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24

MARKSHEET_OK = """
CBSE Class X Examination
Name : Ananya Sharma
Roll No : 22CS10045
Board : CBSE
Percentage : 94.2
Year : 2026
"""

MARKSHEET_TABLE = """
CBSE Class X Examination
Name : Ananya Sharma
Percentage : 89.5
Year : 2026
Subject Marks Obtained Maximum
English 85 100
Hindi 92 100
Mathematics 95 100
Science 88 100
Social Studies 88 100
"""

MARKSHEET_TABLE_LIE = MARKSHEET_TABLE.replace("Percentage : 89.5", "Percentage : 99.9")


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


def _fill(ctx, text):
    """Populate extracted fields as if OCR + field extraction had run."""
    FileInspectionStage().run(ctx)
    IdentificationStage().run(ctx)
    OcrStage(ocr_image=lambda p: text).run(ctx)
    FieldExtractionStage().run(ctx)


class TestInternalConsistency:
    def test_clean_fields_all_pass(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        _fill(ctx, MARKSHEET_OK)
        result = InternalConsistencyStage().run(ctx)
        refute_kinds = [
            e.kind for e in result.evidence if e.polarity is EvidencePolarity.REFUTES
        ]
        assert not refute_kinds
        # percentage + exam_year both ran (gpa absent on a CBSE marksheet).
        assert result.meta["checks_run"] >= 2

    def test_future_exam_year_refutes(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        _fill(ctx, MARKSHEET_OK.replace("Year : 2026", "Year : 2035"))
        result = InternalConsistencyStage().run(ctx)
        assert any(
            e.kind == "exam_year_plausible"
            and e.polarity is EvidencePolarity.REFUTES
            for e in result.evidence
        )

    def test_percentage_out_of_range(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        _fill(ctx, MARKSHEET_OK.replace("Percentage : 94.2", "Percentage : 142.5"))
        result = InternalConsistencyStage().run(ctx)
        assert any(
            e.kind == "percentage_range"
            and e.polarity is EvidencePolarity.REFUTES
            for e in result.evidence
        )

    def test_child_dob_before_exam_refutes(self):
        # DOB in the SAME year as the exam: dob_before_exam fails AND the
        # age-at-exam (0) is implausible.
        text = """
Name : Young Genius
Date of Birth : 12/05/2026
Year : 2026
Percentage : 90.0
"""
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        _fill(ctx, text)
        result = InternalConsistencyStage().run(ctx)
        refute_kinds = [
            e.kind
            for e in result.evidence
            if e.polarity is EvidencePolarity.REFUTES
        ]
        assert "dob_before_exam" in refute_kinds
        assert "exam_age_plausible" in refute_kinds


class TestAcademicLogic:
    def test_arithmetic_consistent(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        _fill(ctx, MARKSHEET_TABLE)  # 448/500 = 89.6% vs declared 89.5%
        result = AcademicLogicStage().run(ctx)
        assert any(
            e.kind == "percentage_arithmetic_consistent" for e in result.evidence
        )

    def test_arithmetic_mismatch_refutes(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path)
        _fill(ctx, MARKSHEET_TABLE_LIE)
        result = AcademicLogicStage().run(ctx)
        mismatches = [
            e for e in result.evidence if e.kind == "percentage_arithmetic_mismatch"
        ]
        assert mismatches
        assert mismatches[0].payload["computed"] == 89.6

    def test_gpa_vocabulary_on_marksheet(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path, doc_type="twelfth_marksheet")
        _fill(ctx, "Name : X\nCGPA : 9.2\nYear : 2026\n")
        result = AcademicLogicStage().run(ctx)
        assert any(
            e.kind == "grading_vocabulary_mismatch" for e in result.evidence
        )


class TestForensics:
    def _real_png(self, color=(240, 240, 240)):
        from PIL import Image

        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        Image.new("RGB", (200, 100), color).save(path, "PNG")
        return path

    def test_ela_clean_image_supports(self):
        path = self._real_png()
        ctx = _ctx(path)
        FileInspectionStage().run(ctx)
        result = VisualForensicsStage().run(ctx)
        assert result.meta.get("ela_risk") == "low"
        assert any(e.kind == "ela_clean" for e in result.evidence)
        os.remove(path)

    def test_no_exif_is_neutral(self):
        path = self._real_png()
        ctx = _ctx(path)
        FileInspectionStage().run(ctx)
        result = MetadataAnalysisStage().run(ctx)
        assert any(
            e.kind == "no_exif_software"
            and e.polarity is EvidencePolarity.NEUTRAL
            for e in result.evidence
        )
        os.remove(path)

    def test_pdf_trusted_producer_supports(self):
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.add_metadata({"/Producer": "Canon Scanner"})
        fd, path = tempfile.mkstemp(suffix=".pdf")
        with os.fdopen(fd, "wb") as fh:
            writer.write(fh)

        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)
        result = MetadataAnalysisStage().run(ctx)
        assert any(e.kind == "metadata_trusted_producer" for e in result.evidence)
        os.remove(path)


class TestCrossDocumentIdentity:
    def test_helpers(self):
        assert names_match("Ananya Sharma", "ANANYA SHARMA")
        assert names_match("Ananya Sharma", "Ananya S Sharma")
        assert not names_match("Ananya Sharma", "Rohan Verma")
        assert dates_match("12/05/2003", "2003-05-12")
        assert not dates_match("12/05/2003", "12/05/2004")

    def test_name_consistency_supports(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path, doc_id="d2")
        _fill(ctx, MARKSHEET_OK)
        registry = [
            {"doc_id": "d1", "doc_type": "id_proof", "name": "Ananya Sharma"}
        ]
        result = CrossDocumentIdentityStage(registry=registry).run(ctx)
        assert any(e.kind == "identity_name_consistent" for e in result.evidence)

    def test_name_mismatch_refutes(self):
        path = _tmp_png(PNG_HEAD)
        ctx = _ctx(path, doc_id="d2")
        _fill(ctx, MARKSHEET_OK)  # name: Ananya Sharma
        registry = [
            {"doc_id": "d1", "doc_type": "id_proof", "name": "Meera Nair"}
        ]
        result = CrossDocumentIdentityStage(registry=registry).run(ctx)
        assert any(
            e.kind == "identity_name_mismatch"
            and e.polarity is EvidencePolarity.REFUTES
            for e in result.evidence
        )

    def test_engine_registry_end_to_end(self):
        path1 = _tmp_png(PNG_HEAD + b"doc1")
        path2 = _tmp_png(PNG_HEAD + b"doc2")  # distinct bytes: not a duplicate
        engine = VerificationEngine(
            stages={
                "file_inspection": FileInspectionStage(),
                "identification": IdentificationStage(),
                "ocr": OcrStage(ocr_image=lambda p: MARKSHEET_OK),
                "field_extraction": FieldExtractionStage(),
                "internal_consistency": InternalConsistencyStage(),
                "cross_document_identity": CrossDocumentIdentityStage(),
                "academic_logic": AcademicLogicStage(),
            }
        )
        doc1 = _ctx(
            path1, doc_type="tenth_marksheet", doc_id="d1",
            record={"name": "Ananya Sharma"},
        )
        doc2 = _ctx(
            path2, doc_type="id_proof", doc_id="d2",
            record={"name": "Ananya Sharma"},
        )
        report = engine.run_application([doc1, doc2], ["tenth_marksheet", "id_proof"])
        second = report["documents"][1]
        # Second document's crossdoc stage saw the first document's identity.
        assert any(
            e["kind"] == "identity_name_consistent" for e in second["evidence"]
        )
        assert report["application"]["state"] == "VERIFIED"