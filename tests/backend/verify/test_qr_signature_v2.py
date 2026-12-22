"""LOOP 6 tests: QR/SSRF, digital signatures, synthetic-content risk."""

import os
import tempfile

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.pipeline.engine import VerificationEngine
from src.backend.modules.verify.pipeline.stages.fields import FieldExtractionStage
from src.backend.modules.verify.pipeline.stages.identify import IdentificationStage
from src.backend.modules.verify.pipeline.stages.inspect_file import (
    FileInspectionStage,
)
from src.backend.modules.verify.pipeline.stages.ocr import OcrStage
from src.backend.modules.verify.pipeline.stages.qr import (
    QrBarcodeStage,
    classify_payload,
    is_forbidden_host,
)
from src.backend.modules.verify.pipeline.stages.signatures import (
    DigitalSignatureStage,
    SyntheticContentStage,
)

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24

REGISTRY = {
    "verify.igit.edu.in": {
        "university_name": "Indira Gandhi Institute of Technology",
        "domain_status": "ACTIVE",
    },
    "verify.fakeuni-degrees.co": {
        "university_name": "Unknown / Unregistered Institute",
        "domain_status": "NOT_FOUND",
    },
}


def _tmp_png(data: bytes = PNG_HEAD) -> str:
    fd, path = tempfile.mkstemp(suffix=".png")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _ctx(path, doc_type="tenth_marksheet", text="", doc_id="d1"):
    ctx = DocumentContext(
        doc_id=doc_id,
        student_id="LIVE-test",
        university_id="UNIV_IN_IGIT",
        declared_type=doc_type,
        file_path=path,
        filename=os.path.basename(path),
        trace_id="V-test",
        applicant_record={},
    )
    if text:
        FileInspectionStage().run(ctx)
        IdentificationStage().run(ctx)
        OcrStage(ocr_image=lambda p: text).run(ctx)
        FieldExtractionStage().run(ctx)
    return ctx


class TestQrHelpers:
    def test_forbidden_hosts(self):
        assert is_forbidden_host("localhost")
        assert is_forbidden_host("127.0.0.1")
        assert is_forbidden_host("169.254.169.254")  # cloud metadata
        assert is_forbidden_host("192.168.1.5")
        assert not is_forbidden_host("verify.igit.edu.in")

    def test_classify_payload_url_vs_other(self):
        info = classify_payload("https://verify.igit.edu.in/doc/123", REGISTRY)
        assert info["kind"] == "url"
        assert info["trusted"] is True

        info = classify_payload("DIGILOCKER-TOKEN-8812", REGISTRY)
        assert info["kind"] == "other"

        info = classify_payload("http://internal.local/x", REGISTRY)
        assert info["forbidden"] is True


class TestQrBarcodeStage:
    def _run(self, payloads, fetch=None):
        path = _tmp_png()
        stage = QrBarcodeStage(
            registry=REGISTRY,
            decode=lambda p: payloads,
            fetch=fetch,
        )
        return stage.run(_ctx(path))

    def test_no_qr_is_neutral(self):
        result = self._run([])
        assert any(
            e.kind == "no_qr_present"
            and e.polarity is EvidencePolarity.NEUTRAL
            for e in result.evidence
        )

    def test_trusted_domain_supports(self):
        result = self._run(["https://verify.igit.edu.in/verify?id=1"])
        assert any(
            e.kind == "qr_trusted_domain"
            and e.polarity is EvidencePolarity.SUPPORTS
            for e in result.evidence
        )

    def test_untrusted_domain_weak_refute(self):
        result = self._run(["https://verify.example-unknown.org/x"])
        untrusted = [
            e for e in result.evidence if e.kind == "qr_untrusted_domain"
        ]
        assert untrusted
        assert untrusted[0].strength is EvidenceStrength.WEAK

    def test_internal_host_is_strong_refute(self):
        # The SSRF guard: a QR to internal infra never gets fetched, and is
        # itself a strong tamper signal.
        result = self._run(["http://192.168.0.10/admin"])
        forbidden = [
            e for e in result.evidence if e.kind == "qr_forbidden_host"
        ]
        assert forbidden
        assert forbidden[0].strength is EvidenceStrength.STRONG

    def test_fetch_never_called_for_forbidden_host(self):
        calls = []

        def evil_fetch(url):
            calls.append(url)
            return {"status": 200}

        result = self._run(
            ["http://169.254.169.254/latest/meta-data/"],
            fetch=evil_fetch,
        )
        assert calls == []  # the guard must prevent the fetch entirely
        assert result.meta.get("fetch") is None

    def test_fetch_opt_in_only(self):
        # Default construction has no fetcher: nothing crashes, no requests.
        stage = QrBarcodeStage(
            registry=REGISTRY,
            decode=lambda p: ["https://verify.igit.edu.in/x"],
        )
        result = stage.run(_ctx(_tmp_png()))
        assert "fetch" not in result.meta


class TestDigitalSignature:
    def _pdf(self):
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        fd, path = tempfile.mkstemp(suffix=".pdf")
        with os.fdopen(fd, "wb") as fh:
            writer.write(fh)
        return path

    def test_image_skips_neutral(self):
        path = _tmp_png()
        ctx = _ctx(path)
        FileInspectionStage().run(ctx)
        result = DigitalSignatureStage().run(ctx)
        assert result.skipped is True
        assert not result.evidence

    def test_plain_pdf_no_signature_neutral(self):
        path = self._pdf()
        ctx = _ctx(path, doc_type="sop")
        FileInspectionStage().run(ctx)
        result = DigitalSignatureStage().run(ctx)
        assert any(
            e.kind == "no_digital_signature"
            and e.polarity is EvidencePolarity.NEUTRAL
            for e in result.evidence
        )
        os.remove(path)


class TestSyntheticContent:
    def test_lorem_is_strong_refute(self):
        path = _tmp_png()
        ctx = _ctx(
            path,
            text="Name : Lorem Ipsum\nPercentage : 90.0\nYear : 2026\n",
        )
        result = SyntheticContentStage().run(ctx)
        hits = [
            e for e in result.evidence if e.kind == "placeholder_text_present"
        ]
        assert hits
        assert hits[0].strength is EvidenceStrength.STRONG

    def test_diploma_mill_marker(self):
        path = _tmp_png()
        ctx = _ctx(path, text="This is a novelty degree replica certificate.\n")
        result = SyntheticContentStage().run(ctx)
        assert any(e.kind == "diploma_mill_marker" for e in result.evidence)

    def test_ai_watermark_moderate_refute(self):
        path = _tmp_png()
        ctx = _ctx(
            path,
            text="As an AI language model I cannot provide real documents.\n",
        )
        result = SyntheticContentStage().run(ctx)
        hits = [e for e in result.evidence if e.kind == "ai_generated_marker"]
        assert hits
        assert hits[0].strength is EvidenceStrength.MODERATE

    def test_clean_text_supports(self):
        path = _tmp_png()
        ctx = _ctx(path, text="Name : Ananya Sharma\nPercentage : 94.2\nYear : 2026\n")
        result = SyntheticContentStage().run(ctx)
        assert any(e.kind == "no_synthetic_markers" for e in result.evidence)

    def test_engine_full_chain_suspicious_on_lorem(self):
        # End-to-end: lorem text drives the whole pipeline to SUSPICIOUS via
        # the strong-refute floor.
        path = _tmp_png()
        engine = VerificationEngine(
            stages={
                "file_inspection": FileInspectionStage(),
                "identification": IdentificationStage(),
                "ocr": OcrStage(
                    ocr_image=lambda p: "Name : Lorem Ipsum Dolor Sit Amet\n"
                ),
                "field_extraction": FieldExtractionStage(),
                "synthetic_content_risk": SyntheticContentStage(),
            }
        )
        report = engine.run_application([_ctx(path)], ["tenth_marksheet"])
        assert report["documents"][0]["decision"]["state"] == "SUSPICIOUS"
        assert report["application"]["state"] == "SUSPICIOUS"