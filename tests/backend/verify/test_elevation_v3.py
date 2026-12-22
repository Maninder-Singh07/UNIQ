"""Elevation tests: C2PA validation, DigiLocker QR/client, IELTS TRF
arithmetic, MRZ TD1/composite, credential equivalency preview.

All offline: C2PA assets are signed in-test with a throwaway CA,
DigiLocker runs against the mock transport.
"""

import json
import os
from datetime import date

import pytest

from src.backend.modules.verify.core.evidence import (
    DocumentContext,
    EvidencePolarity,
    EvidenceStrength,
)
from src.backend.modules.verify.pipeline.c2pa_check import validate_c2pa
from src.backend.modules.verify.pipeline.credential_equivalency import (
    equivalency_preview,
    india_percentage_to_gpa,
)
from src.backend.modules.verify.pipeline.digilocker_client import (
    ConsentRecord,
    DigiLockerClient,
    MockDigiLockerTransport,
)
from src.backend.modules.verify.pipeline.forensics_core import _mrz_signals
from src.backend.modules.verify.pipeline.ielts_check import (
    check_ielts_trf,
    overall_band,
)
from src.backend.modules.verify.pipeline.qr_payloads import (
    is_lookalike_host,
    is_trusted_host,
    parse_qr_payload,
)
from src.backend.modules.verify.pipeline.stages.qr import QrBarcodeStage
from src.backend.modules.verify.pipeline.stages.signatures import (
    DigitalSignatureStage,
)

TD3_LINE2 = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
TD1 = [
    "I<UTOD231458907<<<<<<<<<<<<<<<",
    "7408122F1204159UTO<<<<<<<<<<<6",
    "ERIKSSON<<ANNA<MARIA<<<<<<<<<<",
]


def _ctx(path, text=""):
    ctx = DocumentContext(
        doc_id="d1", student_id="LIVE-test", university_id="UNIV_X",
        declared_type="tenth_marksheet", file_path=path,
        filename=os.path.basename(path), trace_id="V-test",
        applicant_record={},
    )
    if text:
        ctx.extracted["raw_text"] = text
    return ctx


# ---------------------------------------------------------------- QR
class TestQrPayloads:
    def test_trusted_host_dot_boundary(self):
        assert is_trusted_host("nad.digilocker.gov.in")
        assert is_trusted_host("cbse.gov.in")
        assert is_trusted_host("verify.igit.ac.in")
        # The old bare-endswith bug:
        assert not is_trusted_host("evilgov.in")
        assert not is_trusted_host("fakeedu")
        assert not is_trusted_host("digilocker.gov.in.evil.com")
        assert not is_trusted_host("notcbse.gov.in.evil.org")

    def test_lookalike_detection(self):
        assert is_lookalike_host("digilocker-verify.example.com")
        assert is_lookalike_host("cbse-results.example.org")
        assert not is_lookalike_host("digilocker.gov.in")
        assert not is_lookalike_host("example.com")

    def test_digilocker_uri_parse(self):
        parsed = parse_qr_payload("CBSE-MSTN-22636726")
        assert parsed["kind"] == "digilocker_uri"
        assert parsed["issuer_name"].startswith("Central Board")
        assert parsed["doctype_name"] == "Marksheet"
        dotted = parse_qr_payload("in.gov.pan-PANCR-ABC1234")
        assert dotted["kind"] == "digilocker_uri"
        # Random hyphenated token is not a DigiLocker URI.
        assert parse_qr_payload("DIGILOCKER-TOKEN-8812")["kind"] == "text"
        assert parse_qr_payload("COURIER-PKG-998877")["kind"] == "text"

    def test_url_with_embedded_uri(self):
        parsed = parse_qr_payload(
            "https://digilocker.gov.in/doc/CBSE-MSTN-22636726")
        assert parsed["trusted"] is True
        assert parsed["embedded_uri"]["issuer_code"] == "CBSE"

    def test_stage_digilocker_uri_supports(self, tmp_path):
        path = tmp_path / "doc.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
        stage = QrBarcodeStage(registry={},
                               decode=lambda p: ["CBSE-MSTN-22636726"])
        result = stage.run(_ctx(str(path)))
        hits = [e for e in result.evidence if e.kind == "qr_digilocker_uri"]
        assert hits and hits[0].polarity is EvidencePolarity.SUPPORTS
        assert hits[0].strength is EvidenceStrength.MODERATE

    def test_stage_lookalike_strong_refute(self, tmp_path):
        path = tmp_path / "doc.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
        stage = QrBarcodeStage(
            registry={},
            decode=lambda p: ["https://digilocker-verify.example.com/x"])
        result = stage.run(_ctx(str(path)))
        hits = [e for e in result.evidence
                if e.kind == "qr_lookalike_domain"]
        assert hits and hits[0].strength is EvidenceStrength.STRONG
        assert hits[0].polarity is EvidencePolarity.REFUTES

    def test_stage_official_host_trusted_without_registry(self, tmp_path):
        path = tmp_path / "doc.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
        stage = QrBarcodeStage(
            registry={},
            decode=lambda p: ["https://nad.digilocker.gov.in/verify/1"])
        result = stage.run(_ctx(str(path)))
        assert any(e.kind == "qr_trusted_domain" for e in result.evidence)


# ---------------------------------------------------------------- MRZ
class TestMrz:
    def test_td3_specimen_passes_checksums(self):
        signals = _mrz_signals(TD3_LINE2)
        assert not any(s["kind"] == "mrz_checksum_fail" for s in signals)
        # Specimen expired 2012: weak eligibility flag only.
        assert any(s["kind"] == "mrz_document_expired"
                   and s["strength"] == "weak" for s in signals)

    def test_td1_specimen_passes(self):
        signals = _mrz_signals("\n".join(TD1))
        assert not any(s["kind"] == "mrz_checksum_fail" for s in signals)

    def test_td3_tampered_doc_number_fails(self):
        bad = TD3_LINE2[:2] + "7" + TD3_LINE2[3:]
        signals = _mrz_signals(bad)
        assert any(s["kind"] == "mrz_checksum_fail"
                   and s["strength"] == "strong" for s in signals)

    def test_td3_composite_only_tamper_fails(self):
        # Change personal-number filler region + fix its own check is
        # complex; instead corrupt only the composite digit itself.
        bad = TD3_LINE2[:43] + ("0" if TD3_LINE2[43] != "0" else "1")
        signals = _mrz_signals(bad)
        assert any(s["payload"].get("failed_check") == "composite"
                   for s in signals)

    def test_ocr_confusable_in_date_repaired(self):
        conf = TD3_LINE2[:13] + "74O812" + TD3_LINE2[19:]
        signals = _mrz_signals(conf)
        assert not any(s["kind"] == "mrz_checksum_fail" for s in signals)

    def test_truncated_line_not_checked(self):
        assert _mrz_signals(TD3_LINE2[:40]) == []


# ---------------------------------------------------------------- IELTS
class TestIelts:
    def test_overall_rounding_official(self):
        assert overall_band(7.0, 6.5, 6.0, 6.5) == 6.5
        assert overall_band(7.5, 7.0, 6.0, 6.5) == 7.0   # 6.75 -> 7.0
        assert overall_band(8.0, 7.5, 6.5, 7.0) == 7.5   # 7.25 -> 7.5
        assert overall_band(6.0, 6.0, 6.0, 6.5) == 6.0   # 6.125 -> 6.0
        assert overall_band(9.0, 9.0, 9.0, 9.0) == 9.0

    _TRF = (
        "IELTS Test Report Form\n"
        "Listening 7.5\nReading 7.0\nWriting 6.0\nSpeaking 6.5\n"
        "Overall Band Score 7.0\n"
        "Test Report Form Number 24IN001234ABCD56\n"
        "Test Date 12/Jan/2026\n"
    )

    def test_consistent_trf_no_issues(self):
        out = check_ielts_trf(self._TRF, today=date(2026, 12, 22))
        assert out["applicable"] and out["issues"] == []
        assert out["computed_overall"] == 7.0

    def test_edited_overall_is_strong(self):
        out = check_ielts_trf(self._TRF.replace("Score 7.0", "Score 8.0"),
                              today=date(2026, 12, 22))
        assert any(i["kind"] == "ielts_overall_mismatch"
                   and i["severity"] == "strong" for i in out["issues"])

    def test_stale_score_weak(self):
        out = check_ielts_trf(self._TRF.replace("2026", "2020"),
                              today=date(2026, 12, 22))
        assert any(i["kind"] == "ielts_score_stale"
                   and i["severity"] == "weak" for i in out["issues"])

    def test_non_ielts_text_not_applicable(self):
        assert check_ielts_trf("CBSE marksheet 92%")["applicable"] is False


# ------------------------------------------------------- DigiLocker client
class TestDigiLockerClient:
    def _consent(self, **kw):
        return ConsentRecord(student_id="S1",
                             purpose="admission_document_verification", **kw)

    def test_unconfigured_is_honest(self, monkeypatch):
        for var in list(os.environ):
            if var.startswith("VERIFY_DIGILOCKER"):
                monkeypatch.delenv(var)
        client = DigiLockerClient()
        assert client.is_configured() is False
        assert client.authorize_url(self._consent())["status"] == \
            "not_configured"

    def test_consent_required(self):
        client = DigiLockerClient(transport=MockDigiLockerTransport())
        revoked = self._consent(revoked=True)
        assert client.authorize_url(revoked)["status"] == "consent_required"
        expired = self._consent(expires_at=1.0)
        assert client.list_issued_documents("tok", expired)["status"] == \
            "consent_required"

    def test_mock_flow_end_to_end(self):
        client = DigiLockerClient(transport=MockDigiLockerTransport())
        consent = self._consent()
        auth = client.authorize_url(consent)
        assert auth["status"] == "ok" and auth["is_mock"] is True
        assert "code_challenge=" in auth["url"]
        assert "code_challenge_method=S256" in auth["url"]
        token = client.exchange_code("code123", auth["code_verifier"])
        assert token["status"] == "ok" and token["is_mock"] is True
        docs = client.list_issued_documents(
            token["token"]["access_token"], consent)
        assert docs["documents"][0]["uri"] == "CBSE-MSTN-22636726"
        fetched = client.fetch_document(
            token["token"]["access_token"], "CBSE-MSTN-22636726", consent)
        assert fetched["status"] == "ok" and fetched["is_mock"] is True


# ------------------------------------------------------- equivalency
class TestEquivalency:
    def test_india_bachelor_preview_with_disclaimer(self):
        out = equivalency_preview("India", "bachelor_3yr", "us")
        assert out["status"] == "preview"
        assert "Bachelor" in out["equivalency"]
        assert "Unofficial" in out["disclaimer"]

    def test_unknown_combo_says_so(self):
        out = equivalency_preview("India", "diploma_xyz")
        assert out["status"] == "unknown"

    def test_percentage_bands(self):
        assert india_percentage_to_gpa(72)["gpa_4_0"] == 4.0
        assert india_percentage_to_gpa(65)["letter"] == "B"
        assert india_percentage_to_gpa(55)["gpa_4_0"] == 2.0
        assert india_percentage_to_gpa(101)["status"] == "invalid"


# ---------------------------------------------------------------- C2PA
def _make_ca_and_leaf(tmp_path):
    """Throwaway CA + leaf (c2pa rejects self-signed signers)."""
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    def name(cn):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn),
                          x509.NameAttribute(NameOID.ORGANIZATION_NAME,
                                             "UniQ Test")])

    now = dt.datetime.now(dt.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_cert = (
        x509.CertificateBuilder().subject_name(name("UniQ Test CA"))
        .issuer_name(name("UniQ Test CA")).public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(True, None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(
            ca_key.public_key()), critical=False)
        .add_extension(x509.KeyUsage(
            digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False,
            key_agreement=False, key_cert_sign=True, crl_sign=True,
            encipher_only=False, decipher_only=False), critical=True)
        .sign(ca_key, hashes.SHA256()))
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_cert = (
        x509.CertificateBuilder().subject_name(name("UniQ Test Signer"))
        .issuer_name(ca_cert.subject).public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(False, None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(
            leaf_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
            ca_key.public_key()), critical=False)
        .add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=False,
            key_encipherment=False, data_encipherment=False,
            key_agreement=False, key_cert_sign=False, crl_sign=False,
            encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage(
            [ExtendedKeyUsageOID.CODE_SIGNING,
             ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
        .sign(ca_key, hashes.SHA256()))
    chain = (leaf_cert.public_bytes(serialization.Encoding.PEM)
             + ca_cert.public_bytes(serialization.Encoding.PEM))
    key_pem = leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    return chain, key_pem


@pytest.fixture(scope="module")
def c2pa_assets(tmp_path_factory):
    c2pa = pytest.importorskip("c2pa")
    from PIL import Image

    tmp = tmp_path_factory.mktemp("c2pa")
    plain = tmp / "plain.jpg"
    Image.new("RGB", (96, 96), (30, 90, 160)).save(plain)
    chain, key_pem = _make_ca_and_leaf(tmp)
    signer = c2pa.Signer.from_info(c2pa.C2paSignerInfo(
        alg="es256", sign_cert=chain, private_key=key_pem, ta_url=None))

    def sign(source_type, dest):
        manifest = json.dumps({
            "claim_generator": "uniq-test/1.0", "title": dest.name,
            "assertions": [{"label": "c2pa.actions", "data": {"actions": [
                {"action": "c2pa.created",
                 "digitalSourceType": source_type}]}}]})
        c2pa.Builder(manifest).sign_file(str(plain), str(dest), signer)
        return dest

    signed = sign(
        "http://cv.iptc.org/newscodes/digitalsourcetype/digitalCapture",
        tmp / "signed.jpg")
    ai = sign(
        "http://cv.iptc.org/newscodes/digitalsourcetype/"
        "trainedAlgorithmicMedia", tmp / "ai.jpg")
    tampered = tmp / "tampered.jpg"
    data = bytearray(signed.read_bytes())
    data[-200] ^= 0xFF
    tampered.write_bytes(bytes(data))
    return {"plain": plain, "signed": signed, "ai": ai,
            "tampered": tampered}


class TestC2pa:
    def test_plain_image_no_manifest(self, c2pa_assets):
        out = validate_c2pa(str(c2pa_assets["plain"]))
        assert out["status"] == "no_manifest"

    def test_signed_intact_untrusted(self, c2pa_assets):
        out = validate_c2pa(str(c2pa_assets["signed"]))
        assert out["status"] == "intact_untrusted"
        assert out["signer"] == "UniQ Test Signer"
        assert out["ai_generated_declared"] is False

    def test_tampered_is_invalid(self, c2pa_assets):
        out = validate_c2pa(str(c2pa_assets["tampered"]))
        assert out["status"] == "invalid"
        assert any("mismatch" in c for c in out["failure_codes"])

    def test_ai_declared(self, c2pa_assets):
        out = validate_c2pa(str(c2pa_assets["ai"]))
        assert out["ai_generated_declared"] is True

    def test_stage_emits_strong_refute_on_tamper(self, c2pa_assets):
        ctx = _ctx(str(c2pa_assets["tampered"]))
        ctx.sniffed_format = "jpeg"
        result = DigitalSignatureStage().run(ctx)
        hits = [e for e in result.evidence
                if e.kind == "c2pa_manifest_invalid"]
        assert hits and hits[0].strength is EvidenceStrength.STRONG
        assert result.skipped is False

    def test_stage_plain_image_still_skips(self, c2pa_assets):
        ctx = _ctx(str(c2pa_assets["plain"]))
        ctx.sniffed_format = "jpeg"
        result = DigitalSignatureStage().run(ctx)
        assert result.skipped is True and not result.evidence
