"""LOOP 7 tests: GLM client, issuer adapters, issuer stage, semantic stage."""

import os
import tempfile
from unittest.mock import MagicMock

from src.backend.modules.verify.config.glm import GLMSettings
from src.backend.modules.verify.config.glm_client import GLMClient
from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
    EvidenceSource,
    EvidenceStrength,
)
from src.backend.modules.verify.issuers import (
    DigiLockerAdapter,
    IeltsAdapter,
    IssuerRequest,
    UniversityPortalAdapter,
    adapter_inventory,
    get_adapter,
)
from src.backend.modules.verify.pipeline.stages.issuer import (
    IssuerVerificationStage,
)
from src.backend.modules.verify.pipeline.stages.semantic import (
    SemanticAssistStage,
)

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


class _FakeResponse:
    def __init__(self, text):
        message = MagicMock()
        message.content = text
        self.choices = [MagicMock(message=message)]


def _tmp_png(data: bytes = PNG_HEAD) -> str:
    fd, path = tempfile.mkstemp(suffix=".png")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _ctx(path, record=None, doc_type="tenth_marksheet"):
    return DocumentContext(
        doc_id="d1",
        student_id="LIVE-test",
        university_id="UNIV_IN_IGIT",
        declared_type=doc_type,
        file_path=path,
        filename=os.path.basename(path),
        trace_id="V-test",
        applicant_record=record or {},
    )


class TestGLMClientValidation:
    def _client(self, responses):
        """Client with a mocked SDK; responses is a list of message texts."""
        settings = GLMSettings(
            api_key="test-key",
            base_url="https://open.bigmodel.cn/api/paas/v4",
            model="glm-5.3",
            timeout_seconds=1.0,
            max_retries=1,
        )
        client = GLMClient(settings)
        fake = MagicMock()
        sequence = list(responses)
        fake.chat.completions.create.side_effect = lambda **kw: _FakeResponse(
            sequence.pop(0) if sequence else "garbage"
        )
        client._client = fake
        client._settings = settings
        return client

    def test_valid_json_returned(self):
        client = self._client(
            ['{"consistency_score": 92, "mismatched_fields": [], "reasoning": "ok"}']
        )
        answer = client.ask_json(
            "prompt",
            {"consistency_score": int, "mismatched_fields": list, "reasoning": str},
        )
        assert answer == {
            "consistency_score": 92,
            "mismatched_fields": [],
            "reasoning": "ok",
        }

    def test_fenced_json_stripped(self):
        client = self._client(['```json\n{"a": 1}\n```'])
        assert client.ask_json("p", {"a": int}) == {"a": 1}

    def test_malformed_then_valid_retry(self):
        client = self._client(["not json at all", '{"a": 2}'])
        assert client.ask_json("p", {"a": int}) == {"a": 2}

    def test_malformed_exhausted_returns_none(self):
        client = self._client(["nope", "still nope"])
        assert client.ask_json("p", {"a": int}) is None

    def test_wrong_type_returns_none_after_retries(self):
        client = self._client(['{"a": "str not int"}', '{"a": "still str"}'])
        assert client.ask_json("p", {"a": int}) is None

    def test_missing_key_returns_none(self):
        client = self._client(['{"b": 1}', '{"b": 2}'])
        assert client.ask_json("p", {"a": int}) is None

    def test_disabled_client_returns_none_fast(self):
        client = GLMClient(
            GLMSettings(api_key=None, base_url="x", model="m", timeout_seconds=1, max_retries=1)
        )
        assert client.enabled is False
        assert client.ask_json("p", {"a": int}) is None


class TestIssuerAdapters:
    def test_digilocker_confirmed_from_mock_data(self):
        adapter = DigiLockerAdapter()
        request = IssuerRequest(
            registry_key="digilocker",
            student_id="APP2026001",
            doc_type="tenth_marksheet",
            file_path=_tmp_png(),
        )
        result = adapter.verify(request)
        assert result.status == "confirmed"
        assert result.is_mock is True  # clearly labelled
        assert result.issuer == "CBSE + Delhi Directorate of Education"
        # Hash will NOT match (uploaded bytes differ) -- advisory-only by design.
        assert result.hash_matches is False

    def test_digilocker_no_record_for_unknown_student(self):
        result = DigiLockerAdapter().verify(
            IssuerRequest(
                registry_key="digilocker",
                student_id="UNKNOWN-STUDENT",
                doc_type="tenth_marksheet",
                file_path=_tmp_png(),
            )
        )
        assert result.status == "no_record"

    def test_ielts_adapter_confirms_with_score(self):
        result = IeltsAdapter().verify(
            IssuerRequest(
                registry_key="ielts",
                student_id="LIVE-x",
                doc_type="english_proficiency",
                file_path=_tmp_png(),
                extracted_fields={"score": "7.5", "test_type": "IELTS"},
            )
        )
        assert result.status == "confirmed"
        assert result.is_mock is True

    def test_generic_fallback_unreachable(self):
        result = UniversityPortalAdapter().verify(
            IssuerRequest(
                registry_key="generic",
                student_id="s",
                doc_type="sop",
                file_path=_tmp_png(),
            )
        )
        assert result.status == "unreachable"

    def test_get_adapter_resolves_and_inventory_labels_mocks(self):
        assert get_adapter("digilocker").is_mock is True
        inventory = adapter_inventory()
        assert all(entry["is_mock"] is True for entry in inventory)
        assert any(e["registry_key"] == "digilocker" for e in inventory)


class TestIssuerStage:
    def test_mock_confirmed_is_weak_support_only(self):
        path = _tmp_png()
        ctx = _ctx(path, record={"registry": "digilocker"})
        ctx.student_id = "APP2026001"
        stage = IssuerVerificationStage(adapter=DigiLockerAdapter())
        result = stage.run(ctx)
        confirmed = [
            e for e in result.evidence if e.kind == "issuer_record_confirmed"
        ]
        assert confirmed
        assert confirmed[0].strength is EvidenceStrength.WEAK  # mock never STRONG
        assert confirmed[0].source is EvidenceSource.ISSUER_ADAPTER
        # Mock adapter -> capped confidence + visible label.
        assert confirmed[0].confidence == 0.5
        assert result.meta["adapter_is_mock"] is True
        assert any("MOCK" in flag for flag in result.flags)

    def test_mock_no_record_is_neutral_weak(self):
        path = _tmp_png()
        ctx = _ctx(path, record={"registry": "digilocker"})
        ctx.student_id = "UNKNOWN"
        stage = IssuerVerificationStage(adapter=DigiLockerAdapter())
        result = stage.run(ctx)
        no_record = [
            e for e in result.evidence if e.kind == "issuer_no_record"
        ]
        assert no_record
        assert no_record[0].strength is EvidenceStrength.WEAK  # mock absence != fraud
        assert no_record[0].polarity is EvidencePolarity.NEUTRAL  # mock absence

    def test_generic_adapter_is_neutral_gap(self):
        path = _tmp_png()
        ctx = _ctx(path, record={})  # no registry -> generic fallback
        result = IssuerVerificationStage().run(ctx)
        assert result.evidence
        assert all(
            e.polarity is EvidencePolarity.NEUTRAL for e in result.evidence
        )


class _FakeGLM:
    """Duck-typed GLMClient double for semantic-stage tests."""

    def __init__(self, enabled=True, answer=None):
        self.enabled = enabled
        self._answer = answer

    def ask_json(self, prompt, schema):
        return self._answer

    @staticmethod
    def redact_for_prompt(payload):
        return payload


class TestSemanticAssistStage:
    def _filled_ctx(self, text, record):
        from src.backend.modules.verify.pipeline.stages.fields import (
            FieldExtractionStage,
        )
        from src.backend.modules.verify.pipeline.stages.identify import (
            IdentificationStage,
        )
        from src.backend.modules.verify.pipeline.stages.inspect_file import (
            FileInspectionStage,
        )
        from src.backend.modules.verify.pipeline.stages.ocr import OcrStage

        ctx = _ctx(_tmp_png(), record=record)
        FileInspectionStage().run(ctx)
        IdentificationStage().run(ctx)
        OcrStage(ocr_image=lambda p: text).run(ctx)
        FieldExtractionStage().run(ctx)
        return ctx

    def test_disabled_skips_neutral(self):
        ctx = self._filled_ctx(
            "Name : Ananya Sharma\nPercentage : 94.2\n",
            {"name": "Ananya Sharma", "percentage": "94.2"},
        )
        result = SemanticAssistStage(client=_FakeGLM(enabled=False)).run(ctx)
        assert result.skipped is True
        assert not result.evidence

    def test_consistent_answer_weak_support_labelled_llm(self):
        ctx = self._filled_ctx(
            "Name : Ananya Sharma\nPercentage : 94.2\n",
            {"name": "Ananya Sharma", "percentage": "94.2"},
        )
        answer = {
            "consistency_score": 95,
            "mismatched_fields": [],
            "reasoning": "names match",
        }
        result = SemanticAssistStage(
            client=_FakeGLM(enabled=True, answer=answer)
        ).run(ctx)
        hits = [
            e for e in result.evidence if e.kind == "llm_semantic_consistent"
        ]
        assert hits
        assert hits[0].strength is EvidenceStrength.WEAK  # always weak
        assert hits[0].source is EvidenceSource.LLM

    def test_mismatch_answer_weak_refute(self):
        ctx = self._filled_ctx(
            "Name : Ananya Sharma\nPercentage : 94.2\n",
            {"name": "Meera Nair"},
        )
        answer = {
            "consistency_score": 20,
            "mismatched_fields": ["name"],
            "reasoning": "names differ",
        }
        result = SemanticAssistStage(
            client=_FakeGLM(enabled=True, answer=answer)
        ).run(ctx)
        hits = [e for e in result.evidence if e.kind == "llm_field_mismatch"]
        assert hits
        assert hits[0].strength is EvidenceStrength.WEAK

    def test_safe_fail_emits_no_evidence(self):
        ctx = self._filled_ctx("Name : Ananya Sharma\n", {"name": "Ananya Sharma"})
        result = SemanticAssistStage(
            client=_FakeGLM(enabled=True, answer=None)
        ).run(ctx)
        assert not result.evidence
        assert result.meta["outcome"] == "safe_fail"

    def test_no_overlap_skips(self):
        ctx = self._filled_ctx("Name : Ananya Sharma\n", {})
        result = SemanticAssistStage(
            client=_FakeGLM(enabled=True, answer={})
        ).run(ctx)
        assert result.skipped is True