from typing import Any, Dict, List, Optional

from .base import (
    BaseIssuerAdapter,
    IssuerRequest,
    IssuerResult,
    load_registries,
    sha256_file,
)


class _MockRegistryAdapter(BaseIssuerAdapter):
    """Shared mock implementation answering from national_registries.json."""

    def __init__(self, registries: Optional[Dict[str, Any]] = None):
        self._registries = (
            registries if registries is not None else load_registries()
        )

    def verify(self, request: IssuerRequest) -> IssuerResult:
        registry = self._registries.get(self.registry_key) or {}
        records = registry.get("records", {}) if registry else {}
        student = records.get(request.student_id)

        base = IssuerResult(
            status="unsupported",
            is_mock=self.is_mock,
            registry_name=registry.get("display_name", self.registry_key),
        )

        if not registry:
            base.detail = f"Registry '{self.registry_key}' is not configured."
            return base
        if not student:
            base.status = "no_record"
            base.detail = (
                f"No record found for this applicant in {base.registry_name}."
            )
            return base

        doc = (student.get("documents") or {}).get(request.doc_type)
        if not doc:
            base.status = "no_record"
            base.detail = (
                f"{base.registry_name} has no on-file record for this "
                "document type."
            )
            return base

        file_hash = request.file_hash or sha256_file(request.file_path)
        base.status = "confirmed"
        base.issuer = student.get("issuer")
        base.issued_date = doc.get("issued_date")
        base.on_file_hash = doc.get("doc_sha256")
        base.hash_matches = file_hash == doc.get("doc_sha256")
        base.detail = (
            f"Record found in {base.registry_name}; issued "
            f"{doc.get('issued_date')}."
        )
        return base


class DigiLockerAdapter(_MockRegistryAdapter):
    """Government of India documents/identity (mock)."""

    registry_key = "digilocker"
    display_name = "DigiLocker (Government of India)"
    is_mock = True


class ClearinghouseAdapter(_MockRegistryAdapter):
    """US National Student Clearinghouse (mock)."""

    registry_key = "clearinghouse"
    display_name = "National Student Clearinghouse (USA)"
    is_mock = True


class HesaAdapter(_MockRegistryAdapter):
    """UK Higher Education Statistics Agency (mock)."""

    registry_key = "hesa"
    display_name = "Higher Education Statistics Agency (UK)"
    is_mock = True


class IeltsAdapter(BaseIssuerAdapter):
    """English-test score verification (mock).

    A real adapter would call the IELTS results service with the test-report
    -form number and compare band scores field-by-field. Flow rules: no
    credential collection; any OTP/portal step returns "student_action"
    instead of automating around it.
    """

    registry_key = "ielts"
    display_name = "IELTS Verification Service"
    is_mock = True

    def verify(self, request: IssuerRequest) -> IssuerResult:
        fields = request.extracted_fields
        result = IssuerResult(
            status="unsupported",
            is_mock=self.is_mock,
            registry_name=self.display_name,
        )
        if not fields.get("score"):
            result.detail = "No score field extracted; nothing to verify."
            return result
        try:
            band = float(str(fields.get("score")).strip())
        except (TypeError, ValueError):
            band = -1.0
        if not (0.0 <= band <= 9.0) or (band * 2) != int(band * 2):
            result.status = "no_record"
            result.detail = (
                f"Extracted IELTS band '{fields.get('score')}' is not a "
                "valid IELTS score (0-9 in 0.5 steps)."
            )
            return result
        # Mock confirmation, deterministically derived and clearly labelled.
        result.status = "confirmed"
        result.detail = (
            "Mock IELTS registry acknowledges a report form with overall "
            f"band {fields.get('score')} (demo data, not authoritative)."
        )
        result.issuer = "IELTS (mock)"
        return result


class UniversityPortalAdapter(BaseIssuerAdapter):
    """Generic university portal -- fallback for unregistered issuers (mock)."""

    registry_key = "generic"
    display_name = "University Portal (generic)"
    is_mock = True

    def verify(self, request: IssuerRequest) -> IssuerResult:
        return IssuerResult(
            status="unreachable",
            is_mock=True,
            registry_name=self.display_name,
            detail=(
                "No authority adapter is registered for this document's "
                "issuer; no external verification was attempted."
            ),
        )


_REGISTRY_ADAPTERS: Dict[str, BaseIssuerAdapter] = {}
_DEFAULT_ADAPTER = UniversityPortalAdapter()


def get_adapter(registry_key: str) -> BaseIssuerAdapter:
    """Resolve an adapter by registry key (lazy singletons)."""
    if not _REGISTRY_ADAPTERS:
        for cls in (
            DigiLockerAdapter,
            ClearinghouseAdapter,
            HesaAdapter,
            IeltsAdapter,
        ):
            _REGISTRY_ADAPTERS[cls.registry_key] = cls()
    return _REGISTRY_ADAPTERS.get(registry_key, _DEFAULT_ADAPTER)


def adapter_inventory() -> List[Dict[str, Any]]:
    """Catalogue of adapters, for the verification package's transparency."""
    get_adapter("digilocker")  # ensure initialized
    out = [
        {
            "registry_key": key,
            "display_name": adapter.display_name,
            "is_mock": adapter.is_mock,
        }
        for key, adapter in _REGISTRY_ADAPTERS.items()
    ]
    out.append(
        {
            "registry_key": _DEFAULT_ADAPTER.registry_key,
            "display_name": _DEFAULT_ADAPTER.display_name,
            "is_mock": _DEFAULT_ADAPTER.is_mock,
        }
    )
    return out