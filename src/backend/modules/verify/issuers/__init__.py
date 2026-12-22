"""Issuer-verification authority adapters (stage 14 backbone).

Public surface: ``get_adapter`` (resolve by registry key), ``adapter_inventory``
(transparency catalogue), and the ``IssuerRequest``/``IssuerResult`` envelopes.
Implementations live in ``adapters.py``; the contract in ``base.py``.
"""

from .adapters import (
    ClearinghouseAdapter,
    DigiLockerAdapter,
    HesaAdapter,
    IeltsAdapter,
    UniversityPortalAdapter,
    adapter_inventory,
    get_adapter,
)
from .base import (
    BaseIssuerAdapter,
    IssuerRequest,
    IssuerResult,
    load_registries,
    sha256_file,
)

__all__ = [
    "BaseIssuerAdapter",
    "IssuerRequest",
    "IssuerResult",
    "DigiLockerAdapter",
    "ClearinghouseAdapter",
    "HesaAdapter",
    "IeltsAdapter",
    "UniversityPortalAdapter",
    "get_adapter",
    "adapter_inventory",
    "load_registries",
    "sha256_file",
]