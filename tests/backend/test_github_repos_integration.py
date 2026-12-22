"""GitHub-repo integrations (22 Dec 2026): pyHanko PDF signature
integrity, jiwer OCR CER/WER, SOP eval harness (promptfoo/DeepEval
pattern, deterministic). Loop-tested: signed -> intact_untrusted,
tampered -> broken, unsigned -> unsigned.
"""
import datetime

import pytest

from src.backend.modules.verify.pipeline.ocr_quality import (
    cer_wer, corpus_score, quality_gate,
)
from src.backend.modules.verify.pipeline.pdf_signature import (
    validate_pdf_signatures,
)


# ---------------------------------------------------------------- jiwer
def test_cer_wer_perfect_and_bad():
    assert cer_wer("Maninder Singh 92", "maninder singh 92") == \
        {"cer": 0.0, "wer": 0.0}
    bad = cer_wer("Maninder Singh scored 92 percent", "garbage text here")
    assert bad["cer"] > 0.4 and bad["wer"] > 0.5
    assert cer_wer("abc", "") == {"cer": 1.0, "wer": 1.0}
    assert cer_wer("", "") == {"cer": 0.0, "wer": 0.0}


def test_corpus_and_gate():
    score = corpus_score([("hello world", "hello world"),
                          ("marks 92", "marks 92")])
    assert score["n"] == 2 and score["mean_cer"] == 0.0
    assert quality_gate(95)["usable"] is True
    assert quality_gate(30)["action"] == "reupload"
    assert quality_gate(95, cer=0.5)["usable"] is False


# --------------------------------------------------------------- pyHanko
def _make_signed_pdf(tmp_path):
    pytest.importorskip("pyhanko")
    fitz = pytest.importorskip("fitz")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers

    key = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Board")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .sign(key, hashes.SHA256()))
    key_p, cert_p = tmp_path / "key.pem", tmp_path / "cert.pem"
    key_p.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    unsigned = tmp_path / "unsigned.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Marksheet 92 percent")
    doc.save(str(unsigned))

    signer = signers.SimpleSigner.load(str(key_p), str(cert_p))
    signed = tmp_path / "signed.pdf"
    with open(unsigned, "rb") as inf:
        writer = IncrementalPdfFileWriter(inf)
        fields.append_signature_field(
            writer, fields.SigFieldSpec(sig_field_name="Sig1"))
        pdf_signer = signers.PdfSigner(
            signers.PdfSignatureMetadata(field_name="Sig1"), signer=signer)
        with open(signed, "wb") as out:
            pdf_signer.sign_pdf(writer, output=out)
    return unsigned, signed


def test_pdf_signature_tiers(tmp_path):
    unsigned, signed = _make_signed_pdf(tmp_path)
    assert validate_pdf_signatures(str(unsigned))["status"] == "unsigned"

    ok = validate_pdf_signatures(str(signed))
    assert ok["status"] == "intact_untrusted"  # self-signed: honest tier
    assert ok["signatures"][0]["intact"] is True
    assert ok["signatures"][0]["trusted"] is False

    data = bytearray(signed.read_bytes())
    data[300] = (data[300] + 1) % 256  # inside signed byte range
    tampered = tmp_path / "tampered.pdf"
    tampered.write_bytes(bytes(data))
    broken = validate_pdf_signatures(str(tampered))
    assert broken["status"] == "broken"
    assert broken["signatures"][0]["intact"] is False


def test_pdf_signature_missing_file():
    assert validate_pdf_signatures("/nonexistent/x.pdf")["status"] == "error"


# ------------------------------------------------------------ SOP evals
def test_sop_eval_harness_scores():
    from src.backend.modules.sop.services.eval_harness import run_evals
    report = run_evals()
    assert report["out_of"] == 50 and len(report["cases"]) == 3
    by_name = {c["case"]: c for c in report["cases"]}
    # rich answers must outscore thin ones; hard rules pass on template path
    assert by_name["rich_melbourne"]["score"] > \
        by_name["thin_melbourne"]["score"]
    assert by_name["rich_melbourne"]["parts"]["factcheck"] == 10.0
    assert by_name["rich_melbourne"]["parts"]["no_placeholders"] == 5.0
    assert report["mean_score"] >= 30  # regression floor
