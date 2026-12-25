"""
Application settings and configuration.

Reads from environment variables with sensible defaults.
"""

import os
from typing import List


class Settings:
    """Application configuration settings."""

    # Application
    APP_NAME: str = os.getenv("APP_NAME", "Study Abroad AI Platform")
    APP_VERSION: str = os.getenv("APP_VERSION", "2.0.0")
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")

    # API
    API_HOST: str = os.getenv("API_HOST", "127.0.0.1")
    API_PORT: int = int(os.getenv("API_PORT", "8000"))
    API_RELOAD: bool = os.getenv("API_RELOAD", "false").lower() == "true"

    # CORS
    @property
    def CORS_ORIGINS(self) -> List[str]:
        origins = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
        parsed = [o.strip() for o in origins.split(",") if o.strip()]
        # Credentialed CORS + "*" reflects any origin: never allow it.
        return [o for o in parsed if o != "*"] or ["http://localhost:3000"]

    # Logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FORMAT: str = os.getenv("LOG_FORMAT", "json")

    # Security
    SECRET_KEY: str = os.getenv("SECRET_KEY", "")

    def validate_production(self) -> None:
        """Fail fast: production must not run with placeholder secrets.

        Reads the env live (not the class attributes frozen at import) so
        the check reflects the actual process environment. Called at app
        startup from api/routes.py — before 23 Dec 2026 this method was
        never called, so SECRET_KEY/DEBUG were unenforced in production.
        """
        env = os.getenv("ENVIRONMENT", self.ENVIRONMENT).lower()
        if env not in ("production", "prod"):
            return
        secret = os.getenv("SECRET_KEY", "")
        if (
            not secret
            or secret.startswith("change-this")
            or len(secret) < 32
        ):
            raise RuntimeError(
                "SECRET_KEY must be set in production to a long random "
                'value (generate: python -c "import secrets; '
                'print(secrets.token_urlsafe(48))").'
            )
        if not (os.getenv("UNIQ_API_KEY") or os.getenv("SOP_API_KEY")):
            raise RuntimeError(
                "UNIQ_API_KEY must be set in production (auth is "
                "default-deny only when a key is configured)."
            )
        # Batch 3 fail-closed: opening the document/SOP gate in
        # production requires auth + storage + consent config, so one
        # env flip can never expose personal routes on its own.
        if os.getenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", "").strip().lower() in (
            "true", "1", "yes", "on",
        ):
            missing = [name for name in (
                "UNIQ_JWKS_URL", "UNIQ_JWT_AUDIENCE", "UNIQ_JWT_ISSUER",
                "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY",
                "UNIQ_CONSENT_NOTICE_VERSION",
                # Loophole P0: per-user auth must be WIRED to every
                # personal route (require_user_id + owner check), not
                # merely configured. Set only after that audit passes.
                "UNIQ_AUTH_WIRING_CONFIRMED",
            ) if not os.getenv(name)]
            if missing:
                raise RuntimeError(
                    "UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP is on but required "
                    "auth/storage/consent config is missing: "
                    + ", ".join(missing)
                    + ". Keep the gate closed until all are set.")
        if os.getenv("DEBUG", "false").lower() == "true":
            raise RuntimeError("DEBUG must be false in production.")
        if os.getenv("ENABLE_RATE_LIMITING", "true").strip().lower() in (
            "false", "0", "no", "off",
        ):
            raise RuntimeError(
                "ENABLE_RATE_LIMITING must not be disabled in production."
            )
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"

    # Performance
    CACHE_TTL: int = int(os.getenv("CACHE_TTL", "3600"))
    MAX_REQUEST_SIZE: int = int(os.getenv("MAX_REQUEST_SIZE", "10485760"))

    # Feature Flags
    ENABLE_ANALYTICS: bool = os.getenv("ENABLE_ANALYTICS", "false").lower() == "true"
    ENABLE_CACHING: bool = os.getenv("ENABLE_CACHING", "true").lower() == "true"
    # Rate limiting is ON by default (core/ratelimit.py reads the env live
    # so limits can be tuned without a code change). Set
    # ENABLE_RATE_LIMITING=false only for local debugging/load tests.
    # Per-tier limits: RATE_LIMIT_{AI,UPLOAD,WRITE,SEARCH,READ}_PER_MINUTE,
    # RATE_LIMIT_WINDOW_SECONDS, RATE_LIMIT_TRUST_PROXY (see .env.example).
    ENABLE_RATE_LIMITING: bool = os.getenv("ENABLE_RATE_LIMITING", "true").lower() in ("true", "1", "yes", "on")


# Global settings instance
settings = Settings()
