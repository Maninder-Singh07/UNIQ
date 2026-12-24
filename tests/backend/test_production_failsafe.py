"""Production fail-safe tests (23 Dec 2026 guard scan).

settings.validate_production() existed but was never called, and the SOP
router only checked SOP_API_KEY (documented to stay unset), leaving SOP
generation unauthenticated in production. Both are pinned here.
"""
import pytest
from fastapi.testclient import TestClient

from src.backend.config.settings import settings
from src.backend.core.ratelimit import reset_rate_limits
from src.backend.main import app

_LONG = "x" * 48


@pytest.fixture(autouse=True)
def _clean_buckets():
    reset_rate_limits()
    yield
    reset_rate_limits()


def _prod_env(monkeypatch, **overrides):
    env = {
        "ENVIRONMENT": "production",
        "SECRET_KEY": _LONG,
        "UNIQ_API_KEY": "test-service-key",
        "DEBUG": "false",
        "ENABLE_RATE_LIMITING": "true",
    }
    # Batch 3: gate-open now requires auth/storage/consent config;
    # this suite tests the closed-gate production baseline.
    monkeypatch.delenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", raising=False)
    env.update(overrides)
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)


def test_production_ok_with_both_keys(monkeypatch):
    _prod_env(monkeypatch)
    settings.validate_production()  # must not raise


@pytest.mark.parametrize(
    "overrides",
    [
        {"SECRET_KEY": None},
        {"SECRET_KEY": "change-this-in-production-use-strong-random-value"},
        {"SECRET_KEY": "short"},
        {"UNIQ_API_KEY": None},
        {"DEBUG": "true"},
        {"ENABLE_RATE_LIMITING": "false"},
    ],
)
def test_production_refuses_unsafe_env(monkeypatch, overrides):
    _prod_env(monkeypatch, **overrides)
    monkeypatch.delenv("SOP_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        settings.validate_production()


def test_development_is_noop(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("UNIQ_API_KEY", raising=False)
    settings.validate_production()  # must not raise


def test_sop_requires_uniq_api_key_when_configured(monkeypatch):
    monkeypatch.setenv("UNIQ_API_KEY", "test-service-key")
    monkeypatch.delenv("SOP_API_KEY", raising=False)
    with TestClient(app) as c:
        # No key: SOP endpoints default-deny (health included, router-level).
        assert c.get("/api/v1/sop/health").status_code == 401
        assert c.get(
            "/api/v1/sop/health", headers={"X-API-Key": "wrong"}
        ).status_code == 401
        # The middleware-injected service key works.
        r = c.get(
            "/api/v1/sop/health", headers={"X-API-Key": "test-service-key"}
        )
        assert r.status_code == 200
