"""Stage-level tests: file inspection, identification, engine behaviour.

All tests are stdlib-only and deliberately run WITHOUT Pillow/pypdf installed
(where absent), exercising the graceful-degradation paths that the v1
pipeline crashed on.
"""

import os
import tempfile

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.pipeline.engine import VerificationEngine
from src.backend.modules.verify.pipeline.stages.base import safe_run
from src.backend.modules.verify.pipeline.stages.identify import IdentificationStage
from src.backend.modules.verify.pipeline.stages.inspect_file import (
    FileInspectionStage,
)

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG_HEAD = b"\xff\xd8\xff\xe0" + b"\x00" * 28
PDF_HEAD = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n" + b"0" * 8

FIVE_STATES = {
    "VERIFIED", "ACCEPTABLE", "REVIEW_REQUIRED", "SUSPICIOUS", "UNSUPPORTED"
}


def _tmp_file(suffix, data):
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _ctx(path, doc_type="tenth_marksheet", filename=None, doc_id="d1"):
    return DocumentContext(
        doc_id=doc_id,
        student_id="LIVE-test",
        university_id="UNIV_IN_IGIT",
        declared_type=doc_type,
        file_path=path,
        filename=filename or os.path.basename(path),
        trace_id="V-test",
    )


class TestFileInspection:
    def test_valid_png(self):
        path = _tmp_file(".png", PNG_HEAD + b"payload")
        stage = FileInspectionStage()
        ctx = _ctx(path)
        result = stage.run(ctx)
        kinds = {(e.kind, e.polarity) for e in result.evidence}
        assert ("format_consistent", EvidencePolarity.SUPPORTS) in kinds
        assert result.state_hint is None
        assert ctx.file_hash and len(ctx.file_hash) == 64
        assert ctx.sniffed_format == "png"
        assert ctx.file_size > 0

    def test_extension_content_mismatch(self):
        path = _tmp_file(".png", JPEG_HEAD + b"x")  # JPEG bytes, .png name
        result = FileInspectionStage().run(_ctx(path))
        kinds = {(e.kind, e.polarity, e.strength) for e in result.evidence}
        assert (
            "extension_content_mismatch",
            EvidencePolarity.REFUTES,
            EvidenceStrength.MODERATE,
        ) in kinds

    def test_pdf_sniffed(self):
        path = _tmp_file(".pdf", PDF_HEAD)
        ctx = _ctx(path, doc_type="sop")
        result = FileInspectionStage().run(ctx)
        assert ctx.sniffed_format == "pdf"
        assert ctx.mime == "application/pdf"

    def test_empty_file_hints_unsupported(self):
        path = _tmp_file(".png", b"")
        result = FileInspectionStage().run(_ctx(path))
        assert result.state_hint is not None
        assert result.state_hint.value == "UNSUPPORTED"

    def test_oversized_policy(self):
        path = _tmp_file(".png", PNG_HEAD + b"x")
        result = FileInspectionStage(max_upload_bytes=2).run(_ctx(path))
        assert any(e.kind == "oversized_upload" for e in result.evidence)

    def test_disallowed_extension_is_gap_not_fraud(self):
        path = _tmp_file(".exe", b"MZ\x90\x00")
        result = FileInspectionStage().run(_ctx(path))
        assert result.state_hint.value == "UNSUPPORTED"
        # Capability gap is neutral evidence -- never a fraud signal.
        assert all(
            e.polarity is not EvidencePolarity.REFUTES for e in result.evidence
        )

    def test_missing_file_fails_contained(self):
        ctx = _ctx(os.path.join(tempfile.gettempdir(), "no-such-file.png"))
        result = FileInspectionStage().run(ctx)
        assert result.ok is False
        assert result.error


class TestIdentification:
    def test_known_type(self):
        path = _tmp_file(".png", PNG_HEAD)
        result = IdentificationStage().run(_ctx(path, "tenth_marksheet"))
        assert result.state_hint is None
        assert any(e.kind == "declared_type_supported" for e in result.evidence)
        assert result.meta["label"] == "10th Grade Marksheet"

    def test_unknown_type_is_unsupported_not_suspicious(self):
        path = _tmp_file(".png", PNG_HEAD)
        result = IdentificationStage().run(_ctx(path, "alien_certificate"))
        assert result.state_hint.value == "UNSUPPORTED"
        assert all(
            e.polarity is EvidencePolarity.NEUTRAL for e in result.evidence
        )


class TestEngine:
    # These tests pin the engine to the first two stages explicitly, so they
    # stay deterministic unit tests regardless of what the default
    # composition grows to include in later loops.
    def _two_stage_engine(self):
        return VerificationEngine(
            stages={
                "file_inspection": FileInspectionStage(),
                "identification": IdentificationStage(),
            }
        )

    def _run(self, docs, required):
        return self._two_stage_engine().run_application(docs, required)

    def test_two_stage_report_shape(self):
        path = _tmp_file(".png", PNG_HEAD + b"data")
        report = self._run([_ctx(path)], ["tenth_marksheet"])
        doc = report["documents"][0]

        # run_application now returns the verification package: the stage
        # manifest replaces the old flat not_implemented list.
        manifest = report["stage_manifest"]
        assert "ocr" in manifest["not_implemented"]
        assert "upload" in manifest["structural"]
        assert {s["stage"] for s in doc["stages"]} == {
            "file_inspection",
            "identification",
        }
        assert doc["decision"]["state"] in FIVE_STATES
        assert report["application"]["state"] in FIVE_STATES
        assert report["trace_id"].startswith("V-")
        assert report["pipeline_version"]
        assert doc["evidence"]  # evidence-first: report is evidence-backed
        # v1-compatible fields ride along for the existing frontend:
        assert "overall_verdict" in report and "verdict" in doc
        # No apply handoff for engine-level runs (router enables it):
        assert report["apply_handoff"] is None

    def test_blank_document_cannot_verify(self):
        path = _tmp_file(".png", PNG_HEAD + b"data")
        report = self._run([_ctx(path, "tenth_marksheet")], ["tenth_marksheet"])
        assert report["documents"][0]["decision"]["state"] == "REVIEW_REQUIRED"  # no meaningful evidence
        assert report["application"]["state"] == "REVIEW_REQUIRED"

    def test_unknown_doc_type_blocks_as_unsupported(self):
        path = _tmp_file(".png", PNG_HEAD)
        report = self._run([_ctx(path, "alien_certificate")], ["alien_certificate"])
        assert report["documents"][0]["decision"]["state"] == "UNSUPPORTED"
        assert report["application"]["state"] == "UNSUPPORTED"

    def test_crashing_stage_fails_safe(self):
        class Boom:
            name = "ocr"

            def run(self, ctx):
                raise RuntimeError("boom")

        result = safe_run(Boom(), _ctx(_tmp_file(".png", PNG_HEAD)))
        assert result.ok is False
        assert "RuntimeError" in result.error

    def test_duplicate_across_doc_types_flagged(self):
        data = PNG_HEAD + b"same-bytes"
        path1 = _tmp_file(".png", data)
        path2 = _tmp_file(".png", data)
        report = self._run(
            [
                _ctx(path1, "tenth_marksheet", doc_id="d1"),
                _ctx(path2, "id_proof", doc_id="d2"),
            ],
            ["tenth_marksheet", "id_proof"],
        )
        second = report["documents"][1]
        assert any(e["kind"] == "duplicate_upload" for e in second["evidence"])
        # Moderate refute -> at least REVIEW_REQUIRED for the duplicated doc.
        assert second["decision"]["state"] == "REVIEW_REQUIRED"
        assert report["application"]["state"] == "REVIEW_REQUIRED"

    def test_missing_required_documents_reported(self):
        path = _tmp_file(".png", PNG_HEAD)
        report = self._run(
            [_ctx(path, "tenth_marksheet")], ["tenth_marksheet", "id_proof"]
        )
        assert report["application"]["missing_documents"] == ["id_proof"]
        assert report["application"]["complete"] is False
