"""Unit tests for the v2 core domain model (states, evidence, risk, decision)."""

from src.backend.modules.verify.core.decision import (
    decide_application,
    decide_document,
)
from src.backend.modules.verify.core.evidence import (
    EvidenceItem,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.core.risk import assess_risk
from src.backend.modules.verify.core.states import (
    APPLY_STATUS_MAP,
    V1_VERDICT_MAP,
    VerificationState,
    worst_state,
)
from src.backend.modules.verify.core.trace import redact_payload, redact_text


def ev(kind, polarity, strength, confidence=1.0):
    return EvidenceItem(
        kind=kind,
        stage="test",
        polarity=polarity,
        strength=strength,
        confidence=confidence,
        detail=kind,
    )


class TestStates:
    def test_worst_state_weakest_link(self):
        assert (
            worst_state([VerificationState.VERIFIED, VerificationState.ACCEPTABLE])
            is VerificationState.ACCEPTABLE
        )
        assert (
            worst_state([VerificationState.SUSPICIOUS, VerificationState.VERIFIED])
            is VerificationState.SUSPICIOUS
        )

    def test_apply_gate_contract(self):
        # Only VERIFIED/ACCEPTABLE may unblock the Applying Agent gate.
        assert APPLY_STATUS_MAP[VerificationState.VERIFIED] == "verified"
        assert APPLY_STATUS_MAP[VerificationState.ACCEPTABLE] == "verified"
        for blocked in (
            VerificationState.REVIEW_REQUIRED,
            VerificationState.SUSPICIOUS,
            VerificationState.UNSUPPORTED,
        ):
            assert APPLY_STATUS_MAP[blocked] in ("pending", "rejected")

    def test_v1_wire_map_never_calls_unsupported_fraud(self):
        assert V1_VERDICT_MAP[VerificationState.UNSUPPORTED] == "FLAGGED"
        assert V1_VERDICT_MAP[VerificationState.SUSPICIOUS] == "REJECTED"


class TestRedaction:
    def test_redact_text_masks_values(self):
        assert redact_text("") == ""
        assert redact_text("AB") == "***"
        masked = redact_text("Ananya Sharma")
        assert "Ananya Sharma" not in masked
        assert masked.startswith("A") and masked.endswith("rma")

    def test_redact_payload_pii_keys(self):
        payload = {
            "name": "Ananya Sharma",
            "nested": {"passport_number": "P4471029", "score": "7.5"},
            "items": [{"email": "a@b.com"}],
        }
        out = redact_payload(payload)
        assert out["name"] != "Ananya Sharma"
        assert out["nested"]["passport_number"] != "P4471029"
        assert out["nested"]["score"] == "7.5"  # non-PII untouched
        assert "@" not in out["items"][0]["email"]


class TestRisk:
    def test_score_math_and_clamp(self):
        a = assess_risk(
            [
                ev("a", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
                ev("b", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
            ]
        )
        assert a.score == 26  # 10 + 8 + 8

        b = assess_risk(
            [ev("x", EvidencePolarity.SUPPORTS, EvidenceStrength.STRONG)] * 10
        )
        assert b.score == 0  # mitigation clamps at the floor

    def test_confidence_scales_weight(self):
        half = assess_risk(
            [ev("h", EvidencePolarity.REFUTES, EvidenceStrength.MODERATE, 0.5)]
        )
        assert half.score == 20  # 10 + 20*0.5

    def test_neutral_evidence_ignored(self):
        assessment = assess_risk(
            [ev("n", EvidencePolarity.NEUTRAL, EvidenceStrength.STRONG)]
        )
        assert assessment.score == 10

    def test_factors_explain_themselves(self):
        assessment = assess_risk(
            [ev("ela_anomaly", EvidencePolarity.REFUTES, EvidenceStrength.MODERATE)]
        )
        factor = assessment.factors[0]
        assert factor.direction == "risk"
        assert factor.evidence_ids
        assert "ela_anomaly" in factor.name


class TestDocumentDecision:
    def test_clean_document_is_verified(self):
        evidence = [
            ev("format_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.MODERATE),
            ev("type_supported", EvidencePolarity.SUPPORTS, EvidenceStrength.WEAK),
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.VERIFIED
        assert decision.apply_status == "verified"

    def test_strong_refutes_floor_is_suspicious(self):
        evidence = [
            ev("signature_invalid", EvidencePolarity.REFUTES, EvidenceStrength.STRONG),
            ev("format_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.WEAK),
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.SUSPICIOUS
        assert decision.reasons

    def test_unsupported_is_not_fraud(self):
        evidence = [
            ev("unsupported_doc_type", EvidencePolarity.NEUTRAL, EvidenceStrength.MODERATE)
        ]
        decision = decide_document(
            evidence, assess_risk(evidence), [VerificationState.UNSUPPORTED]
        )
        assert decision.state is VerificationState.UNSUPPORTED
        assert decision.apply_status == "pending"  # gate stays blocked

    def test_failed_stage_fails_safe_to_review(self):
        evidence = [ev("format_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.WEAK)]
        decision = decide_document(
            evidence, assess_risk(evidence), [], failed_stages=["ocr"]
        )
        assert decision.state is VerificationState.REVIEW_REQUIRED

    def test_strong_support_overrides_weak_negatives(self):
        evidence = [
            ev("issuer_confirmed", EvidencePolarity.SUPPORTS, EvidenceStrength.STRONG),
            ev("ela_anomaly", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
            ev("no_exif", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state in (
            VerificationState.VERIFIED,
            VerificationState.ACCEPTABLE,
        )
        assert decision.overridden_evidence  # weak negatives were overridden

    def test_moderate_refute_forces_review(self):
        evidence = [
            ev("field_mismatch", EvidencePolarity.REFUTES, EvidenceStrength.MODERATE)
        ]
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.REVIEW_REQUIRED

    def test_weak_refute_caps_at_acceptable(self):
        evidence = [
            ev("ela_anomaly", EvidencePolarity.REFUTES, EvidenceStrength.WEAK),
            ev("format_ok", EvidencePolarity.SUPPORTS, EvidenceStrength.MODERATE),
        ]
        # score = 10 + 8 - 4 = 14, but any refute blocks VERIFIED.
        decision = decide_document(evidence, assess_risk(evidence), [])
        assert decision.state is VerificationState.ACCEPTABLE


class TestApplicationDecision:
    def test_weakest_link_and_missing(self):
        evidence_ok = [ev("ok", EvidencePolarity.SUPPORTS, EvidenceStrength.MODERATE)]
        ok = decide_document(evidence_ok, assess_risk(evidence_ok), [])
        evidence_bad = [
            ev("mismatch", EvidencePolarity.REFUTES, EvidenceStrength.MODERATE)
        ]
        bad = decide_document(evidence_bad, assess_risk(evidence_bad), [])

        app = decide_application(
            {"tenth_marksheet": ok, "id_proof": bad},
            ["tenth_marksheet", "id_proof", "passport"],
        )
        assert app.state is VerificationState.REVIEW_REQUIRED
        assert app.missing_documents == ["passport"]
        assert app.complete is False

    def test_all_verified_application_is_verified(self):
        evidence = [ev("ok", EvidencePolarity.SUPPORTS, EvidenceStrength.MODERATE)]
        ok = decide_document(evidence, assess_risk(evidence), [])
        app = decide_application({"tenth_marksheet": ok}, ["tenth_marksheet"])
        assert app.state is VerificationState.VERIFIED
        assert app.complete is True

    def test_empty_application(self):
        app = decide_application({}, ["passport"])
        assert app.state is VerificationState.UNSUPPORTED
        assert app.complete is False
        assert app.missing_documents == ["passport"]
