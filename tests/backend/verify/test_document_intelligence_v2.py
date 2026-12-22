"""Phase 2, slice 2 tests: document intelligence + forensics bus data.

Covers the content-classification stage (what the document IS, versus the
declared type), the layout-analysis stage (geometry + text-line metrics
published on the extraction bus) and the additive forensics bus
publications (ELA stats, metadata software). All inputs are deterministic:
injected OCR fakes, real images written via Pillow and real PDFs via
pypdf -- no network, no Tesseract, no LLM.
"""

import os
import tempfile

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.pipeline.stages.classification import (
    DocClassificationStage,
)
from src.backend.modules.verify.pipeline.stages.forensics import (
    MetadataAnalysisStage,
    VisualForensicsStage,
)
from src.backend.modules.verify.pipeline.stages.identify import IdentificationStage
from src.backend.modules.verify.pipeline.stages.inspect_file import (
    FileInspectionStage,
)
from src.backend.modules.verify.pipeline.stages.layout import (
    LayoutAnalysisStage,
    image_aspect,
    pdf_geometry,
    text_line_metrics,
)
from src.backend.modules.verify.pipeline.stages.ocr import OcrStage

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24

TENTH_TEXT = (
    "CENTRAL BOARD OF SECONDARY EDUCATION\n"
    "Class X Examination\n"
    "SSLC Result\n"
    "Percentage 92"
)
TWELFTH_STRONG_TEXT = (
    "Class XII Examination\n"
    "Higher Secondary Certificate\n"
    "Senior School Result\n"
    "HSC Board"
)


def _tmp_file(suffix, data):
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _ctx(path, doc_type="tenth_marksheet", doc_id="d1"):
    return DocumentContext(
        doc_id=doc_id,
        student_id="LIVE-test",
        university_id="UNIV_IN_IGIT",
        declared_type=doc_type,
        file_path=path,
        filename=os.path.basename(path),
        trace_id="V-test",
    )


def _ctx_with_text(path, text, doc_type="tenth_marksheet"):
    """Realistic pre-classification chain: inspection -> id -> OCR fake."""
    ctx = _ctx(path, doc_type=doc_type)
    FileInspectionStage().run(ctx)
    IdentificationStage().run(ctx)
    OcrStage(ocr_image=lambda p: text, ocr_pdf=lambda p: text).run(ctx)
    return ctx


def _make_pdf(pages=1, width=200, height=283, metadata=None):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=width, height=height)
    if metadata:
        writer.add_metadata(metadata)
    fd, path = tempfile.mkstemp(suffix=".pdf")
    with os.fdopen(fd, "wb") as fh:
        writer.write(fh)
    return path


def _make_png(size=(400, 200), color=(200, 30, 30)):
    from PIL import Image

    img = Image.new("RGB", size, color)
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    img.save(path)
    return path


class TestClassificationClassify:
    """Pure classifier behaviour (no document context)."""

    def test_tenth_text_wins(self):
        best, conf, scores = DocClassificationStage().classify(TENTH_TEXT)
        assert best == "tenth_marksheet"
        assert scores == {"tenth_marksheet": 2}
        assert conf == 1.0

    def test_tie_is_unresolved(self):
        text = "Class X Result and Class XII Certificate issued"
        best, conf, scores = DocClassificationStage().classify(text)
        assert best is None
        assert conf == 0.0
        assert scores == {"tenth_marksheet": 1, "twelfth_marksheet": 1}

    def test_plain_text_no_signals(self):
        best, conf, scores = DocClassificationStage().classify(
            "Name Roll Number Board Percentage Annual Exam"
        )
        assert best is None
        assert conf == 0.0
        assert scores == {}

    def test_confidence_is_hit_share(self):
        text = "Class X SSLC Matriculation compared with Class XII"
        best, conf, scores = DocClassificationStage().classify(text)
        assert best == "tenth_marksheet"
        assert scores == {"tenth_marksheet": 3, "twelfth_marksheet": 1}
        assert conf == 0.75

    def test_class_x_pattern_never_matches_class_xii(self):
        best, _, scores = DocClassificationStage().classify(
            "Class XII Senior School Certificate of Education"
        )
        assert best == "twelfth_marksheet"
        assert "tenth_marksheet" not in scores


class TestClassificationStage:
    def test_agreement_supports_weak(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        ctx = _ctx_with_text(path, TENTH_TEXT, "tenth_marksheet")
        result = DocClassificationStage().run(ctx)
        hits = [e for e in result.evidence if e.kind == "content_type_match"]
        assert hits
        assert hits[0].polarity is EvidencePolarity.SUPPORTS
        assert hits[0].strength is EvidenceStrength.WEAK
        assert ctx.extracted["content_type"] == "tenth_marksheet"
        assert ctx.extracted["content_type_confidence"] == 1.0
        assert ctx.extracted["content_type_scores"] == {"tenth_marksheet": 2}

    def test_strong_disagreement_moderate_refute(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        ctx = _ctx_with_text(path, TWELFTH_STRONG_TEXT, "tenth_marksheet")
        result = DocClassificationStage().run(ctx)
        hits = [e for e in result.evidence if e.kind == "content_type_mismatch"]
        assert hits
        assert hits[0].polarity is EvidencePolarity.REFUTES
        assert hits[0].strength is EvidenceStrength.MODERATE
        assert ctx.extracted["content_type"] == "twelfth_marksheet"
        assert ctx.extracted["content_type_scores"]["twelfth_marksheet"] == 4

    def test_weak_disagreement_two_hits(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        ctx = _ctx_with_text(
            path, "Class XII Senior School Result", "tenth_marksheet"
        )
        result = DocClassificationStage().run(ctx)
        hits = [e for e in result.evidence if e.kind == "content_type_mismatch"]
        assert hits
        assert hits[0].strength is EvidenceStrength.WEAK
        assert ctx.extracted["content_type_scores"] == {"twelfth_marksheet": 2}

    def test_unresolved_text_is_neutral_gap(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        ctx = _ctx_with_text(
            path, "Name Roll Number Percentage", "tenth_marksheet"
        )
        result = DocClassificationStage().run(ctx)
        hits = [e for e in result.evidence if e.kind == "content_type_unresolved"]
        assert hits
        assert hits[0].polarity is EvidencePolarity.NEUTRAL
        assert ctx.extracted["content_type"] is None
        assert ctx.extracted["content_type_scores"] == {}

    def test_tied_signals_are_unresolved(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        ctx = _ctx_with_text(
            path, "Class X Result and Class XII Certificate", "tenth_marksheet"
        )
        result = DocClassificationStage().run(ctx)
        assert any(
            e.kind == "content_type_unresolved" for e in result.evidence
        )
        assert ctx.extracted["content_type"] is None
        assert set(ctx.extracted["content_type_scores"]) == {
            "tenth_marksheet",
            "twelfth_marksheet",
        }

    def test_no_text_skips_with_bus_defaults(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        ctx = _ctx(path)  # no OCR stage ran -> no raw_text on the bus
        result = DocClassificationStage().run(ctx)
        assert result.skipped is True
        assert not result.evidence
        assert ctx.extracted["content_type"] is None
        assert ctx.extracted["content_type_confidence"] == 0.0
        assert ctx.extracted["content_type_scores"] == {}

    def test_injected_signal_table(self):
        stage = DocClassificationStage(
            signals={"custom_type": (r"\bwidget\scertificate\b",)}
        )
        best, _, scores = stage.classify("Widget Certificate of Origin")
        assert best == "custom_type"
        assert scores == {"custom_type": 1}


class TestLayoutHelpers:
    def test_pdf_geometry(self):
        path = _make_pdf(width=200, height=283)
        geo = pdf_geometry(path)
        assert geo is not None
        assert geo["pages"] == 1
        assert abs(geo["aspect"] - 200 / 283) < 0.001
        os.remove(path)

    def test_pdf_geometry_invalid_returns_none(self):
        path = _tmp_file(".pdf", b"%PDF-1.4 not really a pdf")
        assert pdf_geometry(path) is None
        os.remove(path)

    def test_image_aspect(self):
        path = _make_png(size=(400, 200))
        assert image_aspect(path) == 2.0
        os.remove(path)

    def test_image_aspect_invalid_returns_none(self):
        path = _tmp_file(".png", PNG_HEAD + b"not an image")
        assert image_aspect(path) is None
        os.remove(path)

    def test_text_line_metrics(self):
        metrics = text_line_metrics("HEADLINE TEXT\nsecond line\n\n")
        assert metrics["text_lines"] == 2
        assert metrics["total_lines"] == 3
        assert metrics["headline_is_caps"] is True
        assert metrics["max_line_len"] == 13
        assert metrics["whitespace_ratio"] == 0.333

    def test_text_line_metrics_empty(self):
        metrics = text_line_metrics("\n\n")
        assert metrics["text_lines"] == 0
        assert metrics["whitespace_ratio"] == 1.0
        assert metrics["headline_is_caps"] is False
        assert metrics["mean_line_len"] == 0.0


class TestLayoutAnalysisStage:
    def _run(self, ctx, text=None):
        if text is not None:
            ctx.extracted["raw_text"] = text
        return LayoutAnalysisStage().run(ctx)

    def test_png_geometry_and_text_metrics(self):
        path = _make_png(size=(400, 200))
        ctx = _ctx_with_text(path, "HEADLINE TEXT\nsecond line\n\n", "id_proof")
        result = self._run(ctx)
        layout = ctx.extracted["layout"]
        assert result.skipped is False
        assert layout["aspect"] == 2.0
        assert layout["geometry_measured"] is True
        assert layout["aspect_implausible"] is False
        assert layout["has_text_metrics"] is True
        assert layout["text_lines"] == 2
        assert layout["headline_is_caps"] is True
        assert not result.evidence  # plausible geometry -> no verdict
        os.remove(path)

    def test_implausible_aspect_refutes_weak(self):
        path = _make_png(size=(2000, 100))  # aspect 20.0, way past 4.0
        ctx = _ctx(path)
        result = self._run(ctx)
        hits = [e for e in result.evidence if e.kind == "aspect_ratio_anomaly"]
        assert hits
        assert hits[0].polarity is EvidencePolarity.REFUTES
        assert hits[0].strength is EvidenceStrength.WEAK
        layout = ctx.extracted["layout"]
        assert layout["aspect_implausible"] is True
        assert layout["has_text_metrics"] is False
        os.remove(path)

    def test_pdf_geometry(self):
        path = _make_pdf(width=200, height=283)
        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)  # sets sniffed_format='pdf'
        self._run(ctx)
        layout = ctx.extracted["layout"]
        assert layout["aspect"] == round(200 / 283, 4)
        assert layout["pages"] == 1
        assert layout["geometry_measured"] is True
        os.remove(path)

    def test_pdf_multi_page_count(self):
        path = _make_pdf(pages=3, width=595, height=842)
        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)
        self._run(ctx)
        layout = ctx.extracted["layout"]
        assert layout["pages"] == 3
        assert layout["aspect"] == round(595 / 842, 4)
        assert layout["aspect_implausible"] is False
        os.remove(path)

    def test_unreadable_image_is_gap_not_verdict(self):
        path = _tmp_file(".png", PNG_HEAD + b"not an image")
        ctx = _ctx(path)
        result = self._run(ctx)
        assert result.skipped is True  # nothing measurable at all
        assert not result.evidence
        layout = ctx.extracted["layout"]
        assert layout["geometry_measured"] is False
        assert layout["aspect"] is None
        assert layout["pages"] == 1  # safe default
        assert layout["has_text_metrics"] is False
        os.remove(path)

    def test_pdf_text_only_still_publishes_layout(self):
        # Unreadable PDF bytes + text on the bus: text metrics alone keep
        # the stage useful, so it must NOT skip.
        path = _tmp_file(".pdf", b"%PDF-1.4 not really a pdf")
        ctx = _ctx_with_text(path, "SOP headline line\nbody text\n\n", "sop")
        result = self._run(ctx)
        layout = ctx.extracted["layout"]
        assert result.skipped is False
        assert layout["geometry_measured"] is False
        assert layout["has_text_metrics"] is True
        assert layout["text_lines"] == 2
        assert not result.evidence  # no geometry -> no aspect verdict
        os.remove(path)


class TestForensicsBusPublications:
    """Additive slice-2 publications on the extraction bus."""

    def test_ela_stats_on_bus(self):
        path = _make_png(size=(400, 400))
        ctx = _ctx(path, doc_type="id_proof")
        FileInspectionStage().run(ctx)
        result = VisualForensicsStage().run(ctx)
        assert result.skipped is False
        assert ctx.extracted["ela_stats"]["risk"] == "low"
        assert ctx.extracted["ela_stats"]["max_error_level"] >= 0
        os.remove(path)

    def test_ela_skipped_for_pdf_leaves_bus_absent(self):
        path = _make_pdf()
        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)
        result = VisualForensicsStage().run(ctx)
        assert result.skipped is True
        assert "ela_stats" not in ctx.extracted
        os.remove(path)

    def test_metadata_software_pdf_clean(self):
        path = _make_pdf()  # default '/Producer': 'pypdf'
        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)
        result = MetadataAnalysisStage().run(ctx)
        assert result.skipped is False
        assert ctx.extracted["metadata_software"] == ["pypdf"]
        assert not result.evidence  # 'pypdf' is neither suspicious nor trusted
        os.remove(path)

    def test_metadata_software_pdf_design_tool(self):
        path = _make_pdf(
            metadata={"/Producer": "Adobe Photoshop 25.0", "/Creator": "pypdf"}
        )
        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)
        result = MetadataAnalysisStage().run(ctx)
        assert result.skipped is False
        assert "Adobe Photoshop 25.0" in ctx.extracted["metadata_software"]
        assert any(e.kind == "pdf_design_tool_metadata" for e in result.evidence)
        os.remove(path)

    def test_metadata_software_image_empty_when_no_exif(self):
        path = _make_png()
        ctx = _ctx(path, doc_type="id_proof")
        FileInspectionStage().run(ctx)
        result = MetadataAnalysisStage().run(ctx)
        assert result.skipped is False
        assert ctx.extracted["metadata_software"] == []
        assert any(e.kind == "no_exif_software" for e in result.evidence)
        os.remove(path)


class TestDocumentIntelligenceChains:
    """Stage-chains (engine wiring belongs to slice 3)."""

    def test_chain_classification_agreement_with_layout(self):
        path = _make_png(size=(400, 560))
        ctx = _ctx_with_text(path, TENTH_TEXT, "tenth_marksheet")
        LayoutAnalysisStage().run(ctx)
        result = DocClassificationStage().run(ctx)
        assert any(e.kind == "content_type_match" for e in result.evidence)
        assert ctx.extracted["content_type"] == "tenth_marksheet"
        assert ctx.extracted["layout"]["aspect"] == round(400 / 560, 4)
        os.remove(path)

    def test_chain_classification_disagreement_with_layout(self):
        path = _make_png(size=(400, 560))
        ctx = _ctx_with_text(path, TWELFTH_STRONG_TEXT, "tenth_marksheet")
        LayoutAnalysisStage().run(ctx)
        result = DocClassificationStage().run(ctx)
        hits = [e for e in result.evidence if e.kind == "content_type_mismatch"]
        assert hits
        assert hits[0].strength is EvidenceStrength.MODERATE
        assert ctx.extracted["content_type"] == "twelfth_marksheet"
        assert ctx.extracted["layout"]["aspect"] == round(400 / 560, 4)
        os.remove(path)



