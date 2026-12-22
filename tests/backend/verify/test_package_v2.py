"""LOOP 8 tests: fusion, packaging, apply handoff writer, v2 API surface."""

import json
import os
import tempfile

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.core.decision import (
    decide_application,
    decide_document,
)
from src.backend.modules.verify.core.risk import assess_risk
from src.backend.modules.verify.core.states import (
    APPLY_STATUS_MAP,
    V1_VERDICT_MAP,
    VerificationState,
    worst_state,
)
from src.backend.modules.verify.issuers import (
    IssuerRequest,
    IssuerResult,
    adapter_inventory,
    get_adapter,
)
from src.backend.modules.verify.pipeline.engine import VerificationEngine
from src.backend.modules.verify.pipeline.package_writer import (
    read_apply_documents,
    write_apply_documents,
)
from src.backend.modules.verify.pipeline.stages.ocr import OcrStage
from src.backend.modules.verify.pipeline.stages.packaging import fuse_evidence

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _tmp_png(data: bytes = PNG_HEAD) -> str:
    fd, path = tempfile.mkstemp(suffix=".png")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _decision(state):
    """Build a real DocumentDecision for the requested final state."""
    if state in (VerificationState.VERIFIED, VerificationState.ACCEPTABLE):
        evidence = [
            EvidenceItem(
                kind="ok", stage="t", polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.MODERATE,
            )
        ]
        return decide_document(evidence, assess_risk(evidence), [])
    if state is VerificationState.SUSPICIOUS:
        # A single strong refute is the hard floor -> SUSPICIOUS.
        evidence = [
            EvidenceItem(
                kind="fraud", stage="t", polarity=EvidencePolarity.REFUTES,
                strength=EvidenceStrength.STRONG,
            )
        ]
        return decide_document(evidence, assess_risk(evidence), [])
    # REVIEW_REQUIRED / UNSUPPORTED via moderate refute / hint.
    if state is VerificationState.UNSUPPORTED:
        evidence = []
        return decide_document(
            evidence, assess_risk(evidence), [VerificationState.UNSUPPORTED]
        )
    evidence = [
        EvidenceItem(
            kind="bad", stage="t", polarity=EvidencePolarity.REFUTES,
            strength=EvidenceStrength.MODERATE,
        )
    ]
    return decide_document(evidence, assess_risk(evidence), [])


class TestFusion:
    def test_duplicates_collapse_with_max_confidence(self):
        items = [
            EvidenceItem(
                kind="no_exif", stage="a", polarity=EvidencePolarity.NEUTRAL,
                strength=EvidenceStrength.WEAK, confidence=0.4,
            ),
            EvidenceItem(
                kind="no_exif", stage="b", polarity=EvidencePolarity.NEUTRAL,
                strength=EvidenceStrength.WEAK, confidence=0.9,
            ),
            EvidenceItem(
                kind="ela_clean", stage="c", polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.WEAK,
            ),
        ]
        fused = fuse_evidence(items)
        assert len(fused["items"]) == 2
        assert fused["items"][0].confidence == 0.9
        assert fused["tier_summary"]["total"] == 2
        assert fused["tier_summary"]["by_strength"]["weak"] == 2

    def test_different_polarity_never_fuses(self):
        items = [
            EvidenceItem(
                kind="x", stage="a", polarity=EvidencePolarity.SUPPORTS,
                strength=EvidenceStrength.WEAK,
            ),
            EvidenceItem(
                kind="x", stage="b", polarity=EvidencePolarity.REFUTES,
                strength=EvidenceStrength.WEAK,
            ),
        ]
        assert len(fuse_evidence(items)["items"]) == 2


class TestApplyPackageWriter:
    def test_verified_opens_the_gate(self):
        tmp = tempfile.mkdtemp()
        report = {"doc_type": "tenth_marksheet", "filename": "marksheet.png"}
        decision = _decision(VerificationState.VERIFIED)
        result = write_apply_documents(
            student_id="LIVE-writer-test",
            university_id="UNIV_IN_IGIT",
            documents=[report],
            decisions={"tenth_marksheet": decision},
            trace_id="V-1",
            docs_dir=tmp,
        )
        assert result["written"] is True
        assert result["gate_opens"] is True

        records = read_apply_documents("LIVE-writer-test", docs_dir=tmp)
        assert len(records) == 1
        record = records[0]
        # Exactly the fields apply's LiveDocVerificationService honours:
        assert record["doc_type"] == "tenth_marksheet"
        assert record["status"] == "verified"
        assert record["verdict"] == "VERIFIED"
        assert record["uploaded"] is True
        assert record["verified_by"] == "DocumentVerificationAgent"

    def test_suspicious_blocks_as_rejected(self):
        tmp = tempfile.mkdtemp()
        write_apply_documents(
            student_id="LIVE-writer-test",
            university_id="UNIV_IN_IGIT",
            documents=[{"doc_type": "id_proof", "filename": "id.png"}],
            decisions={"id_proof": _decision(VerificationState.SUSPICIOUS)},
            docs_dir=tmp,
        )
        records = read_apply_documents("LIVE-writer-test", docs_dir=tmp)
        assert records[0]["status"] == "rejected"

    def test_unsupported_and_review_block_as_pending(self):
        tmp = tempfile.mkdtemp()
        for state in (VerificationState.UNSUPPORTED, VerificationState.REVIEW_REQUIRED):
            write_apply_documents(
                student_id=f"LIVE-block-{state.value}",
                university_id="UNIV_IN_IGIT",
                documents=[{"doc_type": "sop", "filename": "sop.pdf"}],
                decisions={"sop": _decision(state)},
                docs_dir=tmp,
            )
            records = read_apply_documents(f"LIVE-block-{state.value}", docs_dir=tmp)
            assert records[0]["status"] == "pending"

    def test_merge_preserves_other_doc_types(self):
        tmp = tempfile.mkdtemp()
        write_apply_documents(
            student_id="LIVE-merge",
            university_id="UNIV_IN_IGIT",
            documents=[{"doc_type": "tenth_marksheet", "filename": "m.png"}],
            decisions={"tenth_marksheet": _decision(VerificationState.VERIFIED)},
            docs_dir=tmp,
        )
        write_apply_documents(
            student_id="LIVE-merge",
            university_id="UNIV_IN_IGIT",
            documents=[{"doc_type": "id_proof", "filename": "i.png"}],
            decisions={"id_proof": _decision(VerificationState.VERIFIED)},
            docs_dir=tmp,
        )
        records = {
            r["doc_type"]: r
            for r in read_apply_documents("LIVE-merge", docs_dir=tmp)
        }
        assert set(records) == {"tenth_marksheet", "id_proof"}

    def test_apply_reader_maps_our_records_correctly(self):
        """Integration with the REAL apply adapter (read-only, no edits)."""
        from src.backend.modules.apply.integrations.live import (
            LiveDocVerificationService,
        )

        tmp = tempfile.mkdtemp()
        write_apply_documents(
            student_id="LIVE-apply-reads",
            university_id="UNIV_IN_IGIT",
            documents=[
                {"doc_type": "tenth_marksheet", "filename": "m.png"},
                {"doc_type": "id_proof", "filename": "i.png"},
            ],
            decisions={
                "tenth_marksheet": _decision(VerificationState.VERIFIED),
                "id_proof": _decision(VerificationState.SUSPICIOUS),
            },
            docs_dir=tmp,
        )
        # apply's reader honours our record shape (verdict first, then status).
        records = read_apply_documents("LIVE-apply-reads", docs_dir=tmp)
        statuses = {
            r["doc_type"]: LiveDocVerificationService._status_for(r)
            for r in records
        }
        assert statuses["tenth_marksheet"] == "verified"
        assert statuses["id_proof"] == "rejected"


class TestV2HttpSurface:
    def test_health_v2_and_v1_still_mounted(self):
        from fastapi.testclient import TestClient

        from src.backend.main import app

        with TestClient(app) as client:
            response = client.get("/api/v1/verify/v2/health")
            assert response.status_code == 200
            body = response.json()
            assert body["pipeline"] == "v2"
            assert body["deterministic_first"] is True
            assert isinstance(body["issuer_adapters"], list)

            # v1 endpoints unchanged and mounted:
            assert client.get("/api/v1/verify/health").status_code == 200
            assert (
                client.get("/api/v1/verify/universities").status_code == 200
            )

    def test_application_package_contract(self):
        from fastapi.testclient import TestClient

        from src.backend.main import app

        path = _tmp_png(PNG_HEAD + b"unique-bytes")
        os.environ["UNIQ_UPLOAD_DIR"] = os.path.dirname(path)
        payload = {
            "student_id": "LIVE-http-test",
            "university_id": "UNIV_IN_IGIT",
            "documents": [{"doc_type": "tenth_marksheet", "file_path": path}],
            "applicant_record": {"name": "Ananya Sharma", "percentage": "94.2"},
        }
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/verify/v2/application-package", json=payload
            )
            assert response.status_code == 200
            package = response.json()

        assert package["trace_id"].startswith("V-")
        assert package["student_id"] == "LIVE-http-test"
        assert package["university_id"] == "UNIV_IN_IGIT"
        # Five-state outcome + v1-compatible fields:
        assert package["verification_state"] in (
            "VERIFIED", "ACCEPTABLE", "REVIEW_REQUIRED",
            "SUSPICIOUS", "UNSUPPORTED",
        )
        assert package["overall_verdict"] in (
            "VERIFIED", "FLAGGED", "REJECTED", "INCOMPLETE",
        )
        assert package["documents"]
        doc = package["documents"][0]
        assert doc["doc_type"] == "tenth_marksheet"
        assert doc["evidence"]
        assert doc["risk"]["factors"]
        assert "apply_handoff" in package
        # Missing required docs reported (IGIT requires 4):
        assert "twelfth_marksheet" in package["missing_documents"]

    def test_application_package_unknown_university_404(self):
        from fastapi.testclient import TestClient

        from src.backend.main import app

        path = _tmp_png()
        os.environ["UNIQ_UPLOAD_DIR"] = os.path.dirname(path)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/verify/v2/application-package",
                json={
                    "student_id": "s1",
                    "university_id": "UNIV_NOPE",
                    "documents": [{"doc_type": "sop", "file_path": path}],
                },
            )
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"

    def test_application_package_missing_file_400(self):
        from fastapi.testclient import TestClient

        from src.backend.main import app

        with TestClient(app) as client:
            response = client.post(
                "/api/v1/verify/v2/application-package",
                json={
                    "student_id": "s1",
                    "university_id": "UNIV_IN_IGIT",
                    "documents": [
                        {"doc_type": "sop", "file_path": "C:/no/such/file.png"}
                    ],
                },
            )
            assert response.status_code == 400

    def test_multipart_verify_writes_apply_store(self):
        """End-to-end: upload -> package -> apply store -> apply reader."""
        from fastapi.testclient import TestClient

        from src.backend.main import app
        from src.backend.modules.apply.integrations.live import (
            LiveDocVerificationService,
        )

        repo_root = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
        )
        store = os.path.join(
            repo_root, "src", "backend", "modules", "apply",
            "storage", "data", "documents",
        )
        student = "LIVE-multipart-e2e"
        target = os.path.join(store, f"{student}.json")
        if os.path.exists(target):
            os.remove(target)

        with TestClient(app) as client:
            with open(_tmp_png(PNG_HEAD + b"e2e"), "rb") as fh:
                response = client.post(
                    "/api/v1/verify/v2/verify",
                    data={
                        "student_id": student,
                        "university_id": "UNIV_IN_IGIT",
                        "doc_types": "tenth_marksheet",
                        "applicant_record": json.dumps(
                            {"name": "Ananya Sharma", "percentage": "94.2"}
                        ),
                    },
                    files={"files": ("marksheet.png", fh, "image/png")},
                )
            assert response.status_code == 200
            package = response.json()

        assert package["apply_handoff"]["written"] is True
        # The apply store now holds exactly what the gate reads:
        records = read_apply_documents(student)
        assert records
        record = records[0]
        assert record["doc_type"] == "tenth_marksheet"
        # And apply's own reader maps it consistently:
        assert LiveDocVerificationService._status_for(record) == record["status"]


# ── Generic universities (frontend-synthesized "generic-<key>" ids) ──────────


class TestUniversityCatalogueResolution:
    """The resolver that keeps real universities outside the demo catalogue
    verifiable instead of 404-ing (v1 and v2 share it)."""

    def test_known_id_returns_catalogue_record(self):
        from src.backend.modules.verify.services.university_catalogue import (
            resolve_university,
        )

        record = resolve_university("UNIV_IN_IGIT")
        assert record is not None
        assert record["name"] == "Indira Gandhi Institute of Technology"
        assert record["registry"] == "digilocker"
        assert "synthetic" not in record

    def test_generic_id_synthesizes_a_record(self):
        from src.backend.modules.verify.services.university_catalogue import (
            GENERIC_ID_PREFIX,
            resolve_university,
        )

        assert GENERIC_ID_PREFIX == "generic-"
        record = resolve_university("generic-mit-usa")
        assert record is not None
        assert record["name"] == "MIT USA"
        assert record["country"] == "Unknown"
        assert record["registry"] == "generic"
        assert record["synthetic"] is True
        # The checklist mirrors VerifyFlow's generic entry exactly, so
        # backend missing-document reports match what the student saw.
        assert record["required_documents"] == [
            "tenth_marksheet",
            "twelfth_marksheet",
            "bachelor_transcript",
            "passport",
            "english_proficiency",
        ]

    def test_generic_key_humanizes_long_slugs(self):
        from src.backend.modules.verify.services.university_catalogue import (
            resolve_university,
        )

        record = resolve_university(
            "generic-university-of-california-berkeley-usa"
        )
        assert record["name"] == "University of California Berkeley USA"

    def test_unknown_and_degenerate_ids_resolve_none(self):
        from src.backend.modules.verify.services.university_catalogue import (
            resolve_university,
        )

        # Non-generic unknown ids still fail -> existing 404s stay green.
        assert resolve_university("UNIV_NOPE") is None
        assert resolve_university("UNIV_NOT_A_REAL_ID") is None
        # Degenerate generics: no key after the prefix, or an empty id.
        assert resolve_university("generic-") is None
        assert resolve_university("generic-   ") is None
        assert resolve_university("") is None


class TestBachelorTranscriptDocType:
    """bachelor_transcript is on the generic checklist, so the catalogue and
    the classifier must know it: supported at identification, and genuine
    transcript content must never read as a content-type mismatch."""

    def test_document_type_catalogued(self):
        from src.backend.modules.verify.pipeline.stages.identify import (
            _load_document_types,
        )

        meta = _load_document_types()["bachelor_transcript"]
        assert meta["label"] == "Bachelor's Transcript"
        assert meta["fields"] == ["name", "gpa", "school_name", "graduation_year"]

    def test_identification_supports_bachelor_transcript(self):
        from src.backend.modules.verify.pipeline.stages.identify import (
            IdentificationStage,
        )

        path = _tmp_png()
        ctx = DocumentContext(
            doc_id="d1",
            student_id="LIVE-test",
            university_id="generic-mit-usa",
            declared_type="bachelor_transcript",
            file_path=path,
            filename=os.path.basename(path),
            trace_id="V-test",
        )
        result = IdentificationStage().run(ctx)
        assert result.state_hint is None  # supported, NOT UNSUPPORTED
        assert result.meta["label"] == "Bachelor's Transcript"

    def test_classification_bachelor_text_matches(self):
        from src.backend.modules.verify.pipeline.stages.classification import (
            DocClassificationStage,
        )

        text = (
            "Official Transcript\n"
            "Bachelor of Technology\n"
            "Semester VII\n"
            "Cumulative GPA 3.80\n"
            "Name : Ananya Sharma\n"
        )
        best, _, scores = DocClassificationStage().classify(text)
        assert best == "bachelor_transcript"
        assert scores["bachelor_transcript"] > scores["high_school_transcript"]

    def test_plain_transcript_text_ties_neutral(self):
        from src.backend.modules.verify.pipeline.stages.classification import (
            DocClassificationStage,
        )

        # No degree-level words -> ties with high_school_transcript ->
        # unresolved/neutral. A generic transcript must never be called a
        # content-type mismatch (that would be a false fraud signal).
        best, _, scores = DocClassificationStage().classify(
            "Official Transcript Cumulative GPA 3.8 Semester credits"
        )
        assert best is None
        assert scores["bachelor_transcript"] == scores["high_school_transcript"]


# --- Generic-id HTTP e2e (the user-facing 404 repro, both surfaces) --------
# Everything below runs the real FastAPI app in-process over a genuine
# flat-colour PNG, so outcomes stay deterministic regardless of OCR tooling.


def _real_png() -> str:
    """A genuine flat-colour PNG (the live probe's fixture): ELA/QR/EXIF
    forensics come out deterministic and text extraction is empty either
    way (no text present / no OCR engine), so the only environment fork
    left is whether the pytesseract package is importable at all."""
    from PIL import Image

    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    Image.new("RGB", (400, 200), (200, 30, 30)).save(path)
    return path


def _pytesseract_importable() -> bool:
    """The one environment fork the textless-PNG fixture cannot hide:
    when the pytesseract PACKAGE is absent the OCR stage reports a
    capability gap (UNSUPPORTED state hint) instead of a failed
    extraction, which changes the document's final state."""
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return True


_GENERIC_REQUIRED = [
    "tenth_marksheet",
    "twelfth_marksheet",
    "bachelor_transcript",
    "passport",
    "english_proficiency",
]


def _apply_store_target(student_id: str) -> str:
    """The per-student JSON file apply's LiveDocVerificationService reads."""
    repo_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
    )
    return os.path.join(
        repo_root, "src", "backend", "modules", "apply",
        "storage", "data", "documents", f"{student_id}.json",
    )


class TestGenericUniversityV1EndToEnd:
    """The user-facing repro: a frontend-synthesized ``generic-<key>`` id
    must run the v1 five-step pipeline (200) instead of 404-ing, while
    genuinely unknown ids keep 404-ing exactly as before."""

    def test_generic_id_verifies_instead_of_404(self):
        from fastapi.testclient import TestClient

        from src.backend.main import app

        png = _real_png()
        try:
            with TestClient(app) as client:
                with open(png, "rb") as fh:
                    response = client.post(
                        "/api/v1/verify/verify",
                        data={
                            "student_id": "LIVE-generic-v1-e2e",
                            "university_id": "generic-mit-usa",
                            "doc_types": "tenth_marksheet",
                            "applicant_record": json.dumps(
                                {"name": "Ananya Sharma"}
                            ),
                        },
                        files={"files": ("marksheet.png", fh, "image/png")},
                    )
            assert response.status_code == 200  # the fix: not 404
            result = response.json()
        finally:
            os.remove(png)

        # The synthesized record keeps every v1 field populated:
        assert result["university_id"] == "generic-mit-usa"
        assert result["university_name"] == "MIT USA"
        assert result["university_country"] == "Unknown"
        assert result["registry_name"] == "Standard Document Verification"
        # 1 of 5 checklist docs submitted -> INCOMPLETE, never an error:
        assert result["overall_verdict"] == "INCOMPLETE"
        assert result["overall_verdict_label"] == (
            "Incomplete Application - 4 Document(s) Missing"
        )
        assert result["overall_trust_score"] == 75
        # Missing LABELS, alphabetically sorted by doc type (v1 contract):
        assert result["missing_documents"] == [
            "Bachelor's Transcript",
            "English Proficiency Score (TOEFL / IELTS)",
            "Passport",
            "12th Grade Marksheet",
        ]

        assert len(result["documents"]) == 1
        doc = result["documents"][0]
        assert doc["doc_type"] == "tenth_marksheet"
        # Flat PNG + no readable text: cross-check is inconclusive (25 of
        # 100, re-upload guidance), so FLAGGED/75, never REJECTED.
        assert doc["verdict"] == "FLAGGED"
        assert doc["verdict_label"] == "Flagged for Manual Review"
        assert doc["trust_score"] == 75
        registry_step = next(
            s for s in doc["steps"] if s["step"] == "national_registry_check"
        )
        assert registry_step["suspicious"] is False
        assert (
            registry_step["registry_name"] == "Standard Document Verification"
        )

    def test_generic_registry_step_is_never_suspicious(self):
        """Long humanized generic keys resolve too, and the generic-registry
        treatment stays a neutral capability gap: the national registry
        step never turns suspicious (which would read as fraud)."""
        from fastapi.testclient import TestClient

        from src.backend.main import app

        png = _real_png()
        try:
            with TestClient(app) as client:
                with open(png, "rb") as fh:
                    response = client.post(
                        "/api/v1/verify/verify",
                        data={
                            "student_id": "LIVE-generic-v1-e2e",
                            "university_id": (
                                "generic-university-of-california-berkeley-usa"
                            ),
                            "doc_types": "tenth_marksheet",
                        },
                        files={"files": ("marksheet.png", fh, "image/png")},
                    )
            assert response.status_code == 200
            result = response.json()
        finally:
            os.remove(png)

        assert (
            result["university_name"]
            == "University of California Berkeley USA"
        )

        doc = result["documents"][0]
        # Empty-text cross-check is inconclusive (not suspicious/fraud) and
        # the registry gap never flags:
        suspicious_steps = [
            s["step"] for s in doc["steps"] if s.get("suspicious")
        ]
        assert suspicious_steps == []
        registry_step = next(
            s for s in doc["steps"] if s["step"] == "national_registry_check"
        )
        assert registry_step["suspicious"] is False
        assert registry_step["registry_name"] == "Standard Document Verification"
        assert registry_step["registry_key"] == "generic"

    def test_unknown_id_still_404s_on_v1(self):
        """Regression guard: only ``generic-<key>`` ids gained a path to a
        200; a genuinely unknown id keeps the original 404 envelope."""
        from fastapi.testclient import TestClient

        from src.backend.main import app

        png = _real_png()
        try:
            with TestClient(app) as client:
                with open(png, "rb") as fh:
                    response = client.post(
                        "/api/v1/verify/verify",
                        data={
                            "student_id": "LIVE-generic-v1-e2e",
                            "university_id": "UNIV_NOPE",
                            "doc_types": "tenth_marksheet",
                        },
                        files={"files": ("marksheet.png", fh, "image/png")},
                    )
        finally:
            os.remove(png)

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


# --- Generic-id v2 HTTP e2e (evidence pipeline + apply-store handoff) -----
# The v2 surface also writes the per-student record the Applying Agent
# reads, so these tests assert the HTTP package AND the persisted handoff
# (including the gate decision) together. Every test cleans its store
# file afterwards: the writer merges by doc_type, so leftovers would
# leak between runs.


def _v2_post(university_id: str, student_id: str):
    """One live v2 verify call over the flat-PNG fixture, using the live
    probe's exact request shape; the PNG is removed either way."""
    from fastapi.testclient import TestClient

    from src.backend.main import app

    png = _real_png()
    try:
        with TestClient(app) as client:
            with open(png, "rb") as fh:
                return client.post(
                    "/api/v1/verify/v2/verify",
                    data={
                        "student_id": student_id,
                        "university_id": university_id,
                        "doc_types": "tenth_marksheet",
                        "applicant_record": json.dumps(
                            {"name": "Ananya Sharma"}
                        ),
                    },
                    files={"files": ("marksheet.png", fh, "image/png")},
                )
    finally:
        os.remove(png)


class TestGenericUniversityV2EndToEnd:
    """The generic-university fix, codified on the v2 evidence pipeline:
    a frontend-synthesized ``generic-<key>`` id runs the full pipeline
    (200 + apply handoff) while genuinely unknown ids keep the 404
    envelope; the generic registry gap stays a neutral capability gap,
    and a catalogue university's ``no_record`` is a moderate refute that
    never becomes a fraud verdict (review territory at worst)."""

    def test_unknown_id_keeps_v2_404_envelope(self):
        """Only ``generic-<key>`` ids gained a path to a 200; anything
        else keeps the original 404 envelope, and nothing reaches the
        apply store because the engine never runs."""
        student = "LIVE-v2-404"
        store = _apply_store_target(student)
        if os.path.exists(store):
            os.remove(store)

        response = _v2_post("UNIV_NOPE", student)

        assert response.status_code == 404
        # The exact VerifyError envelope, byte for byte:
        assert response.json() == {
            "error": {
                "code": "not_found",
                "message": "Unknown university_id 'UNIV_NOPE'.",
                "details": None,
            }
        }
        # The 404 short-circuits before the engine, so the Applying
        # Agent's store never hears about this student.
        assert not os.path.exists(store)

    def test_generic_id_runs_pipeline_and_hands_off(self):
        """The user-facing repro on the v2 pipeline: a synthesized
        ``generic-<key>`` id resolves, the engine runs end to end (200),
        the package carries the synthetic university's identity and the
        generic registry treatment, and the writer persists the exact
        per-student record the Applying Agent's gate reads -- while raw
        engine debug data stays off the wire."""
        student = "LIVE-v2-generic-e2e"
        store = _apply_store_target(student)
        if os.path.exists(store):
            os.remove(store)

        response = _v2_post("generic-mit-usa", student)
        assert response.status_code == 200
        package = response.json()

        try:
            # The synthesized record keeps the pipeline running and the
            # package honest about what was actually resolved:
            assert package["university_id"] == "generic-mit-usa"
            assert package["university_name"] == "MIT USA"
            assert package["registry"] == "generic"
            assert package["required_documents"] == _GENERIC_REQUIRED
            assert package["missing_documents"] == _GENERIC_REQUIRED[1:]
            assert package["trace_id"].startswith("V-")

            doc = package["documents"][0]
            assert doc["doc_type"] == "tenth_marksheet"
            # Raw engine debug data is popped off the HTTP surface:
            assert "_engine_debug" not in package
            # Adapter transparency rides along with every package:
            assert any(
                a["registry_key"] == "generic"
                for a in package["issuer_adapters"]
            )

            # The Applying Agent's store got the handoff record:
            assert package["apply_handoff"]["written"] is True
            records = read_apply_documents(student)
            assert len(records) == 1
            record = records[0]
            assert record["doc_type"] == "tenth_marksheet"
            assert record["university_id"] == "generic-mit-usa"
            assert record["trace_id"] == package["trace_id"]
            assert record["uploaded"] is True

            if _pytesseract_importable():
                # OCR found no text and no meaningful support exists:
                # REVIEW_REQUIRED, apply gate stays CLOSED.
                assert package["verification_state"] == "REVIEW_REQUIRED"  # missing required docs cap
                assert doc["state"] == "REVIEW_REQUIRED"
                assert any("supporting evidence" in r
                           for r in doc["decision"]["reasons"])
                assert record["verification_state"] == "REVIEW_REQUIRED"
                assert record["status"] == "pending"
                assert record["verdict"] == "FLAGGED"
                assert record["verified_by"] is None
                assert package["apply_handoff"]["gate_opens"] is False
            else:
                # OCR tooling is a capability gap -> UNSUPPORTED -> the
                # gate blocks on "pending", never on a fraud verdict.
                assert package["verification_state"] == "UNSUPPORTED"
                assert doc["decision"]["reasons"] == [
                    "Pipeline cannot fully process this document "
                    "(unsupported type/format or unavailable tooling)."
                ]
                assert record["verification_state"] == "UNSUPPORTED"
                assert record["status"] == "pending"
                assert record["verdict"] == "FLAGGED"
                assert record["verified_by"] is None
                assert package["apply_handoff"]["gate_opens"] is False
        finally:
            if os.path.exists(store):
                os.remove(store)

    def test_catalogue_no_record_is_review_not_fraud(self):
        """A known university's registry answering ``no_record`` for the
        uploaded file is a moderate refute: it must land the document in
        review territory with the exact explainable reason and the 41
        score floor (registries lag), or an OCR capability gap when
        tooling is absent -- but never a SUSPICIOUS/REJECTED verdict."""
        student = "LIVE-v2-norecord-e2e"
        store = _apply_store_target(student)
        if os.path.exists(store):
            os.remove(store)

        # IGIT -> digilocker registry; the fixture file's hash is not the
        # registry's pristine copy and the student id is not on file.
        response = _v2_post("UNIV_IN_IGIT", student)
        assert response.status_code == 200
        package = response.json()

        try:
            doc = package["documents"][0]
            decision = doc["decision"]
            if _pytesseract_importable():
                assert doc["state"] == "REVIEW_REQUIRED"
                # Mock registry absence is neutral now; review comes
                # from insufficient meaningful supporting evidence.
                assert any("supporting evidence" in r
                           for r in decision["reasons"])
                # The moderate-refute floor: whatever the weak signals
                # scored, review territory starts at 41.
                assert decision["risk_score"] >= 41
                assert decision["apply_status"] == "pending"
                assert decision["v1_verdict"] == "FLAGGED"
                # The hash mismatch itself is advisory only: re-photographed
                # genuine documents never byte-match the registry copy.
                assert all(
                    "hash" not in reason for reason in decision["reasons"]
                )
            else:
                assert doc["state"] == "UNSUPPORTED"
                assert decision["reasons"] == [
                    "Pipeline cannot fully process this document "
                    "(unsupported type/format or unavailable tooling)."
                ]
                assert decision["apply_status"] == "pending"
            # Either way: never a fraud verdict, and the gate blocks.
            assert package["verification_state"] in (
                "REVIEW_REQUIRED", "UNSUPPORTED",
            )
            assert package["overall_verdict"] == "FLAGGED"
            assert package["apply_handoff"]["gate_opens"] is False
            record = read_apply_documents(student)[0]
            assert record["status"] == "pending"
        finally:
            if os.path.exists(store):
                os.remove(store)


# --- Decision contract (rules, reasons, score floors) ---------------------
# The reason strings below are asserted verbatim: explainability is the
# v2 contract -- a reviewer must see exactly these words for each rule.


def _ev(kind, polarity, strength, confidence=1.0):
    return EvidenceItem(
        kind=kind, stage="t", polarity=polarity,
        strength=strength, confidence=confidence,
    )


class TestDecisionContract:
    """Rule-by-rule contract for decide_document/decide_application:
    the exact reason strings, the score cap/floor arithmetic, and the
    evaluation order (strong refute > unsupported hint > failed stage)."""

    def test_rule1_strong_refute_short_circuits_to_suspicious(self):
        evidence = [
            _ev("forged_hash", EvidencePolarity.REFUTES, EvidenceStrength.STRONG)
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.SUSPICIOUS
        assert decision.reasons == [
            "Strong refuting evidence present: forged_hash"
        ]
        # The hard floor keeps the raw risk score (base 10 + 45):
        assert decision.risk_score == 55
        assert decision.apply_status == "rejected"
        assert decision.v1_verdict == "REJECTED"

    def test_rule1_beats_every_later_rule(self):
        # Neither an UNSUPPORTED hint nor a failed stage can soften a
        # strong refute: rule 1 is evaluated first and returns early.
        evidence = [
            _ev("crypto_bad", EvidencePolarity.REFUTES, EvidenceStrength.STRONG)
        ]
        decision = decide_document(
            evidence, assess_risk(evidence),
            [VerificationState.UNSUPPORTED], ["ocr"],
        )
        assert decision.state is VerificationState.SUSPICIOUS
        assert decision.reasons == [
            "Strong refuting evidence present: crypto_bad"
        ]

    def test_rule2_unsupported_hint_beats_failed_stage(self):
        decision = decide_document(
            [], assess_risk([]),
            [VerificationState.UNSUPPORTED], ["ocr"],
        )
        assert decision.state is VerificationState.UNSUPPORTED
        assert decision.reasons == [
            "Pipeline cannot fully process this document "
            "(unsupported type/format or unavailable tooling)."
        ]
        # UNSUPPORTED is a capability gap, not an allegation: apply sees
        # "pending", the v1 wire sees FLAGGED (manual review), and the
        # score stays at the base -- gaps add no risk.
        assert decision.apply_status == "pending"
        assert decision.v1_verdict == "FLAGGED"
        assert decision.risk_score == 10

    def test_rule3_failed_stage_fails_safe_to_review(self):
        decision = decide_document(
            [], assess_risk([]), [], ["qr_barcode", "ocr"],
        )
        assert decision.state is VerificationState.REVIEW_REQUIRED
        # Failed stage names are sorted so the reason is stable:
        assert decision.reasons == [
            "Stage(s) failed to run: ocr, qr_barcode."
        ]
        assert decision.apply_status == "pending"

    def test_rule4_strong_support_overrides_weak_refutes(self):
        evidence = [
            _ev("issuer_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.STRONG),
            _ev("tiny_image", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
            _ev("blurry", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
        ]
        assessment = assess_risk(evidence)
        decision = decide_document(evidence, assessment, [])
        # Raw score: 10 + 8 + 8 - 30 = -4 -> clamped to 0.
        assert assessment.score == 0
        assert decision.state is VerificationState.VERIFIED
        assert decision.overridden_evidence == [
            e.id for e in evidence
            if e.strength is EvidenceStrength.WEAK
            and e.polarity is EvidencePolarity.REFUTES
        ]
        assert decision.reasons == [
            "Strong supporting evidence overrides weak negative signals: "
            "tiny_image; blurry"
        ]
        assert decision.risk_score == 0

    def test_rule4_caps_the_score_at_35(self):
        # 7 weak refutes alone would score 10 + 56 - 30 = 36 (review
        # territory); strong support caps the score at 35 and the
        # overridden weak refutes no longer block VERIFIED.
        evidence = [
            _ev("issuer_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.STRONG),
        ] + [
            _ev(f"w{i}", EvidencePolarity.REFUTES, EvidenceStrength.WEAK)
            for i in range(7)
        ]
        assessment = assess_risk(evidence)
        assert assessment.score == 36
        decision = decide_document(evidence, assessment, [])
        assert decision.state is VerificationState.ACCEPTABLE
        assert decision.risk_score == 35
        assert len(decision.overridden_evidence) == 7
        assert decision.reasons == [
            "Strong supporting evidence overrides weak negative signals: "
            + "; ".join(f"w{i}" for i in range(7))
        ]

    def test_rule5_moderate_refute_floors_the_score_at_41(self):
        # A 0.6-confident moderate refute scores only 22 (10 + 12), but
        # rule 5 floors review territory at 41.
        evidence = [
            _ev(
                "issuer_no_record", EvidencePolarity.REFUTES,
                EvidenceStrength.MODERATE, confidence=0.6,
            )
        ]
        assessment = assess_risk(evidence)
        assert assessment.score == 22
        decision = decide_document(evidence, assessment, [])
        assert decision.state is VerificationState.REVIEW_REQUIRED
        assert decision.risk_score == 41
        assert decision.reasons == [
            "Moderate-or-strong negative evidence present: issuer_no_record"
        ]

    def test_rule5_cap_then_floor_ordering(self):
        # Rule 4 caps at 35 BEFORE rule 5 floors at 41, so strong support
        # plus one moderate refute still lands in review at exactly 41.
        evidence = [
            _ev("issuer_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.STRONG),
            _ev("issuer_no_record", EvidencePolarity.REFUTES, EvidenceStrength.MODERATE),
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.REVIEW_REQUIRED
        assert decision.risk_score == 41

    def test_rule5_any_remaining_refute_blocks_verified(self):
        # A half-confident weak refute scores only 14 (no floor -- the
        # 41 floor is for moderate+ refutes), but any remaining refute
        # still blocks VERIFIED.
        evidence = [
            _ev("blurry", EvidencePolarity.REFUTES, EvidenceStrength.WEAK, 0.5),
            _ev("fields_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.MODERATE),
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.risk_score == 2
        assert decision.state is VerificationState.ACCEPTABLE
        assert decision.reasons == [
            "Unresolved negative observation(s) prevent VERIFIED."
        ]

    def test_rule6_acceptable_band_reason(self):
        evidence = [
            _ev(f"w{i}", EvidencePolarity.REFUTES, EvidenceStrength.WEAK, 0.75)
            for i in range(4)
        ] + [_ev("fields_ok", EvidencePolarity.SUPPORTS,
                 EvidenceStrength.MODERATE)]
        decision = decide_document(evidence, assess_risk(evidence), [])
        # 10 + 4 * (8 * 0.75) - 12 = 22 -> the 21-40 ACCEPTABLE band.
        assert decision.risk_score == 22
        assert decision.state is VerificationState.ACCEPTABLE
        assert decision.reasons == [
            "Minor unresolved observations keep this below VERIFIED."
        ]

    def test_clean_document_verifies(self):
        evidence = [
            _ev("format_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.MODERATE)
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.VERIFIED
        assert decision.reasons == []
        assert decision.risk_score == 0
        assert decision.apply_status == "verified"
        assert decision.v1_verdict == "VERIFIED"

    def test_application_weakest_link_and_missing_docs(self):
        verified = _decision(VerificationState.VERIFIED)
        suspicious = _decision(VerificationState.SUSPICIOUS)
        application = decide_application(
            {"tenth_marksheet": verified, "id_proof": suspicious},
            ["tenth_marksheet", "id_proof", "twelfth_marksheet"],
        )
        # Weakest link across documents; missing docs never fabricate a
        # state for themselves -- they are reported separately.
        assert application.state is VerificationState.SUSPICIOUS
        assert application.document_states == {
            "tenth_marksheet": VerificationState.VERIFIED,
            "id_proof": VerificationState.SUSPICIOUS,
        }
        assert application.missing_documents == ["twelfth_marksheet"]
        assert application.complete is False
        assert application.reasons == [
            "Missing required document(s): twelfth_marksheet."
        ]
        assert application.to_dict()["document_states"] == {
            "tenth_marksheet": "VERIFIED",
            "id_proof": "SUSPICIOUS",
        }

    def test_application_no_documents(self):
        application = decide_application({}, ["passport"])
        assert application.state is VerificationState.UNSUPPORTED
        assert application.reasons == [
            "No documents were submitted for verification."
        ]
        assert application.document_states == {}
        assert application.missing_documents == ["passport"]
        assert application.complete is False

    def test_application_unsupported_adds_its_reason(self):
        unsupported = _decision(VerificationState.UNSUPPORTED)
        application = decide_application({"sop": unsupported}, ["sop"])
        assert application.state is VerificationState.UNSUPPORTED
        assert application.complete is True
        assert application.reasons == [
            "At least one document could not be processed by the pipeline."
        ]


class TestStateMapContracts:
    """The frozen downstream maps: apply's gate vocabulary and the v1
    wire vocabulary. These dicts ARE the integration contract -- any
    change breaks apply's gate or the frontend, so they are pinned
    key for key."""

    def test_apply_status_map_exact(self):
        assert APPLY_STATUS_MAP == {
            VerificationState.VERIFIED: "verified",
            VerificationState.ACCEPTABLE: "verified",
            VerificationState.REVIEW_REQUIRED: "pending",
            VerificationState.SUSPICIOUS: "rejected",
            VerificationState.UNSUPPORTED: "pending",
        }

    def test_v1_verdict_map_exact(self):
        assert V1_VERDICT_MAP == {
            VerificationState.VERIFIED: "VERIFIED",
            VerificationState.ACCEPTABLE: "VERIFIED",
            VerificationState.REVIEW_REQUIRED: "FLAGGED",
            VerificationState.SUSPICIOUS: "REJECTED",
            VerificationState.UNSUPPORTED: "FLAGGED",
        }

    def test_every_state_maps_in_both_vocabularies(self):
        for state in VerificationState:
            assert state in APPLY_STATUS_MAP
            assert state in V1_VERDICT_MAP
        # Only "verified" opens the Applying Agent gate:
        assert set(APPLY_STATUS_MAP.values()) == {
            "verified", "pending", "rejected",
        }
        # A capability gap never reads as fraud on the v1 wire:
        assert V1_VERDICT_MAP[VerificationState.UNSUPPORTED] == "FLAGGED"

    def test_worst_state_ordering(self):
        assert worst_state([]) is None
        assert worst_state([VerificationState.VERIFIED]) is (
            VerificationState.VERIFIED
        )
        assert worst_state([
            VerificationState.SUSPICIOUS,
            VerificationState.VERIFIED,
            VerificationState.ACCEPTABLE,
        ]) is VerificationState.SUSPICIOUS
        # UNSUPPORTED sits positionally last ("most blocking" for the
        # application package) even though it carries no fraud meaning:
        assert worst_state([
            VerificationState.SUSPICIOUS,
            VerificationState.UNSUPPORTED,
        ]) is VerificationState.UNSUPPORTED
        assert worst_state([
            VerificationState.VERIFIED,
            VerificationState.UNSUPPORTED,
        ]) is VerificationState.UNSUPPORTED


class TestApplyWriterRecordShape:
    """The exact per-document record apply's LiveDocVerificationService
    reads: the 12-field shape, the per-state value mapping, and the
    first-3-reasons notes join -- pinned so any drift in the handoff
    breaks here rather than silently at the Apply gate."""

    _EXPECTED_FIELDS = {
        "doc_type", "filename", "verdict", "status", "uploaded",
        "notes", "verification_state", "risk_score", "verified_by",
        "university_id", "trace_id", "updated_at",
    }

    def test_verified_record_shape_and_values(self):
        tmp = tempfile.mkdtemp()
        decision = _decision(VerificationState.VERIFIED)
        write_apply_documents(
            student_id="SHAPE-verified",
            university_id="UNIV_IN_IGIT",
            documents=[{"doc_type": "tenth_marksheet", "filename": "m.png"}],
            decisions={"tenth_marksheet": decision},
            trace_id="V-shape",
            docs_dir=tmp,
        )
        record = read_apply_documents("SHAPE-verified", docs_dir=tmp)[0]
        # Exactly the fields apply honours + the verify-owned extras --
        # nothing more leaks into apply's store:
        assert set(record) == self._EXPECTED_FIELDS
        assert record["doc_type"] == "tenth_marksheet"
        assert record["filename"] == "m.png"
        assert record["verdict"] == "VERIFIED"
        assert record["status"] == "verified"
        assert record["uploaded"] is True
        assert record["verified_by"] == "DocumentVerificationAgent"
        # A clean VERIFIED has no reasons -> notes stays None, not "".
        assert record["notes"] is None
        assert record["verification_state"] == "VERIFIED"
        assert record["risk_score"] == 0
        assert record["university_id"] == "UNIV_IN_IGIT"
        assert record["trace_id"] == "V-shape"

    def test_per_state_mapping_matches_the_state_maps(self):
        _acc_ev = [
            _ev("blur", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
            _ev("fields_ok", EvidencePolarity.SUPPORTS,
                EvidenceStrength.MODERATE),
        ]
        acceptable = decide_document(_acc_ev, assess_risk(_acc_ev), [])
        assert acceptable.state is VerificationState.ACCEPTABLE
        expected = {
            VerificationState.VERIFIED: (
                "VERIFIED", "verified", True, "DocumentVerificationAgent",
            ),
            VerificationState.ACCEPTABLE: (
                "VERIFIED", "verified", True, "DocumentVerificationAgent",
            ),
            VerificationState.REVIEW_REQUIRED: (
                "FLAGGED", "pending", True, None,
            ),
            VerificationState.SUSPICIOUS: (
                "REJECTED", "rejected", False, None,
            ),
            VerificationState.UNSUPPORTED: (
                "FLAGGED", "pending", True, None,
            ),
        }
        decisions = {
            "VERIFIED": _decision(VerificationState.VERIFIED),
            "ACCEPTABLE": acceptable,
            "REVIEW_REQUIRED": _decision(VerificationState.REVIEW_REQUIRED),
            "SUSPICIOUS": _decision(VerificationState.SUSPICIOUS),
            "UNSUPPORTED": _decision(VerificationState.UNSUPPORTED),
        }
        tmp = tempfile.mkdtemp()
        for doc_type, decision in decisions.items():
            write_apply_documents(
                student_id=f"SHAPE-{doc_type}",
                university_id="UNIV_IN_IGIT",
                documents=[{"doc_type": doc_type, "filename": "d.png"}],
                decisions={doc_type: decision},
                docs_dir=tmp,
            )
            record = read_apply_documents(f"SHAPE-{doc_type}", docs_dir=tmp)[0]
            verdict, status, uploaded, verified_by = expected[decision.state]
            assert record["verdict"] == verdict
            assert record["status"] == status
            assert record["uploaded"] is uploaded
            assert record["verified_by"] == verified_by
            assert record["verification_state"] == decision.state.value
            # notes carry the reviewer-facing reasons verbatim (joined):
            if decision.reasons:
                assert record["notes"] == "; ".join(decision.reasons[:3])
            else:
                assert record["notes"] is None

    def test_gate_opens_only_when_every_doc_is_verified(self):
        tmp = tempfile.mkdtemp()
        doc = {"doc_type": "tenth_marksheet", "filename": "m.png"}
        iddoc = {"doc_type": "id_proof", "filename": "i.png"}

        # VERIFIED + ACCEPTABLE -> apply vocabulary "verified" everywhere.
        result = write_apply_documents(
            student_id="GATE-ok",
            university_id="UNIV_IN_IGIT",
            documents=[doc, iddoc],
            decisions={
                "tenth_marksheet": _decision(VerificationState.VERIFIED),
                "id_proof": _decision(VerificationState.ACCEPTABLE),
            },
            docs_dir=tmp,
        )
        assert result["gate_opens"] is True
        assert result["written"] is True
        assert result["documents"] == 2

        # Any non-verified document (worst case each) blocks the gate:
        for state in (
            VerificationState.REVIEW_REQUIRED,
            VerificationState.SUSPICIOUS,
            VerificationState.UNSUPPORTED,
        ):
            result = write_apply_documents(
                student_id=f"GATE-{state.value}",
                university_id="UNIV_IN_IGIT",
                documents=[doc, iddoc],
                decisions={
                    "tenth_marksheet": _decision(VerificationState.VERIFIED),
                    "id_proof": _decision(state),
                },
                docs_dir=tmp,
            )
            assert result["gate_opens"] is False


class TestOcrEnvironmentFork:
    """OCR is the pipeline's one environment-dependent stage. The fork
    contract: missing tooling is a capability gap (UNSUPPORTED hint,
    neutral evidence), never a fraud signal; injectable backends keep
    the rest deterministic."""

    @staticmethod
    def _ctx(path: str) -> DocumentContext:
        return DocumentContext(
            doc_id="d1", student_id="OCR-test", university_id="generic-x",
            declared_type="tenth_marksheet", file_path=path,
            filename=os.path.basename(path), trace_id="V-ocr",
        )

    def test_injected_backend_full_text_is_weak_support(self):
        text = "Name: Ananya Sharma\nPercentage: 94\nYear: 2024"
        stage = OcrStage(ocr_image=lambda path: text)
        ctx = self._ctx(_real_png())
        result = stage.run(ctx)
        assert result.ok is True
        assert ctx.extracted["raw_text"] == text
        assert ctx.extracted["ocr_method"] == "tesseract_ocr"
        assert ctx.extracted["ocr_chars"] == len(text)
        assert result.meta["usable"] is True
        assert result.meta["is_pdf"] is False
        assert [e.kind for e in result.evidence] == ["text_extracted"]
        assert result.evidence[0].polarity is EvidencePolarity.SUPPORTS
        assert result.evidence[0].strength is EvidenceStrength.WEAK

    def test_injected_backend_empty_text_is_weak_refute(self):
        stage = OcrStage(ocr_image=lambda path: "   ")
        result = stage.run(self._ctx(_real_png()))
        assert result.state_hint is None
        assert result.meta["usable"] is False
        assert result.meta["char_count"] == 0
        assert [e.kind for e in result.evidence] == ["no_text_extracted"]
        assert result.evidence[0].polarity is EvidencePolarity.REFUTES
        assert result.evidence[0].strength is EvidenceStrength.WEAK
        assert result.evidence[0].confidence == 0.5
        assert result.flags == [
            "Very little text extracted; document may be blank, "
            "low quality, or a pure image with no OCR engine."
        ]

    def test_default_backend_forks_on_pytesseract_availability(self):
        from src.backend.modules.verify.pipeline.stages.ocr import (
            tesseract_available,
        )

        result = OcrStage().run(self._ctx(_real_png()))
        kinds = [e.kind for e in result.evidence]
        if _pytesseract_importable():
            # The package imports, so the extraction path ran (whether
            # the binary answers is a separate capability); the stage
            # never reports the "tooling missing" capability gap.
            assert result.state_hint is None
            assert "ocr_unavailable" not in kinds
        else:
            # The package is absent -> capability gap, fail safe to
            # human handling, and NEVER a refuting fraud signal.
            assert tesseract_available() is False
            assert result.state_hint is VerificationState.UNSUPPORTED
            assert kinds == ["ocr_unavailable"]
            assert result.evidence[0].polarity is EvidencePolarity.NEUTRAL
            assert result.evidence[0].strength is EvidenceStrength.MODERATE
            assert result.flags == [
                "Image OCR unavailable (pytesseract not installed)."
            ]

    def test_pdf_falls_back_to_rasterized_ocr(self):
        # Native text extraction fails on a non-PDF payload (flagged,
        # never evidence), then the injectable rasterizer supplies text.
        stage = OcrStage(ocr_pdf=lambda path: "Name: Ravi Kumar " * 4)
        ctx = self._ctx(_tmp_png() + ".pdf")
        ctx.sniffed_format = "pdf"
        result = stage.run(ctx)
        assert result.meta["is_pdf"] is True
        assert ctx.extracted["ocr_method"] == "ocr_rasterized_pdf"
        assert result.meta["usable"] is True
        assert [e.kind for e in result.evidence] == ["text_extracted"]
        assert any(
            "Native PDF text extraction failed" in f for f in result.flags
        )


class TestEngineHandoff:
    """The engine's apply-handoff contract: the default engine writes
    NOTHING to apply's store (opt-in), the router's engine writes the
    handoff, and raw engine debug data stays internal to the engine."""

    @staticmethod
    def _context(student: str) -> DocumentContext:
        return DocumentContext(
            doc_id="V-handoff-0", student_id=student,
            university_id="UNIV_IN_IGIT", declared_type="tenth_marksheet",
            file_path=_tmp_png(), filename="m.png", trace_id="V-handoff",
        )

    def test_default_engine_writes_nothing(self):
        # write_apply defaults OFF for direct callers; tests must not
        # pollute the REAL apply store others read.
        engine = VerificationEngine(write_apply=False)
        ctx = self._context("HANDOFF-default")
        package = engine.run_application([ctx], required_types=[])
        assert package["apply_handoff"] is None
        assert read_apply_documents("HANDOFF-default") == []
        # The engine keeps its raw debug report internally (the router
        # pops it off the HTTP surface):
        assert "_engine_debug" in package
        assert package["_engine_debug"]["documents"]
        assert "duration_ms" in package["_engine_debug"]

    def test_write_apply_enabled_hands_off_to_apply_store(self):
        store = _apply_store_target("HANDOFF-writer")
        if os.path.exists(store):
            os.remove(store)
        engine = VerificationEngine(write_apply=True)
        ctx = self._context("HANDOFF-writer")
        package = engine.run_application([ctx], required_types=[])
        try:
            handoff = package["apply_handoff"]
            assert handoff["written"] is True
            assert handoff["trace_id"] == package["trace_id"]
            # The write went to the REAL store apply reads (router mode):
            records = read_apply_documents("HANDOFF-writer")
            assert len(records) == 1
            assert records[0]["doc_type"] == "tenth_marksheet"
            assert records[0]["university_id"] == "UNIV_IN_IGIT"
        finally:
            if os.path.exists(store):
                os.remove(store)

    def test_stage_manifest_is_honest_about_implementation(self):
        from src.backend.modules.verify.pipeline.stages.base import (
            CANONICAL_STAGE_ORDER,
        )

        engine = VerificationEngine(write_apply=False)
        ctx = self._context("HANDOFF-manifest")
        package = engine.run_application([ctx], required_types=[])
        manifest = package["stage_manifest"]
        assert manifest["implemented"] == engine.implemented_stages
        assert set(manifest["structural"]) == {
            "upload", "risk_scoring", "decision", "packaging", "apply_handoff",
        }
        assert manifest["not_implemented"] == []
        # Every implemented stage is canonical or auxiliary, in order:
        canonical = [
            s for s in CANONICAL_STAGE_ORDER if s in engine._stages
        ] + [
            s for s in ("semantic_assist",) if s in engine._stages
        ]
        assert manifest["implemented"] == canonical


class TestIssuerResultContract:
    """The authority-adapter envelopes: the IssuerResult serialization
    shape (with the registry-hash comparison fields deliberately
    excluded -- a byte mismatch is not fraud evidence), the mock
    digilocker statuses for the demo students, and the generic
    fallback for unregistered issuers (a neutral gap, never fraud)."""

    def test_to_dict_shape_excludes_internal_comparison_fields(self):
        result = IssuerResult(
            status="no_record", is_mock=True,
            registry_name="DigiLocker (Government of India)",
            detail="No record found.", issuer="CBSE",
            issued_date="2024-05-09",
            on_file_hash="abc", hash_matches=False, action_hint="log in",
        )
        assert set(result.to_dict()) == {
            "status", "is_mock", "registry_name", "detail",
            "issuer", "issued_date", "hash_matches",
        }
        # The pristine-copy hash never rides along...
        assert "on_file_hash" not in result.to_dict()
        # ...and neither does the human-gate action hint.
        assert "action_hint" not in result.to_dict()

    def test_mock_digilocker_confirms_registry_record(self):
        # APP2026001's tenth_marksheet is on file with a known hash and
        # issued date; a matching upload confirms the record exists.
        adapter = get_adapter("digilocker")
        assert adapter.registry_key == "digilocker"
        assert adapter.is_mock is True
        result = adapter.verify(
            IssuerRequest(
                registry_key="digilocker", student_id="APP2026001",
                doc_type="tenth_marksheet", file_path=_tmp_png(),
                file_hash="a3f5c9e2b1d4f6a8c0e2b4d6f8a0c2e4"
                          "b6d8f0a2c4e6b8d0f2a4c6e8b0d2f4a6",
            )
        )
        assert result.status == "confirmed"
        assert result.is_mock is True
        assert result.registry_name == "DigiLocker (Government of India)"
        assert result.issuer == "CBSE + Delhi Directorate of Education"
        assert result.issued_date == "2024-05-09"
        assert result.hash_matches is True
        assert "Record found" in result.detail

    def test_mock_digilocker_hash_mismatch_still_confirms(self):
        # Same record, wrong upload hash: still "confirmed" (the record
        # exists); the mismatch travels as hash_matches=False, advisory.
        result = get_adapter("digilocker").verify(
            IssuerRequest(
                registry_key="digilocker", student_id="APP2026001",
                doc_type="tenth_marksheet", file_path=_tmp_png(),
                file_hash="0" * 64,
            )
        )
        assert result.status == "confirmed"
        assert result.hash_matches is False

    def test_no_record_for_unknown_student(self):
        result = get_adapter("digilocker").verify(
            IssuerRequest(
                registry_key="digilocker", student_id="NOT-A-STUDENT",
                doc_type="tenth_marksheet", file_path=_tmp_png(),
            )
        )
        assert result.status == "no_record"
        assert result.hash_matches is None
        assert "No record found" in result.detail

    def test_unknown_registry_falls_back_to_generic_unreachable(self):
        adapter = get_adapter("not-a-registry")
        assert adapter.registry_key == "generic"
        result = adapter.verify(
            IssuerRequest(
                registry_key="not-a-registry", student_id="s",
                doc_type="tenth_marksheet", file_path=_tmp_png(),
            )
        )
        assert result.status == "unreachable"
        assert result.is_mock is True
        assert result.registry_name == "University Portal (generic)"

    def test_adapter_inventory_lists_every_registry(self):
        inventory = adapter_inventory()
        keys = {entry["registry_key"] for entry in inventory}
        assert keys == {
            "digilocker", "clearinghouse", "hesa", "ielts", "generic",
        }
        # Every entry is transparent about being demo data:
        assert all(entry["is_mock"] is True for entry in inventory)