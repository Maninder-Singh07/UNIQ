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
        """Fail fast: production must not run with placeholder secrets."""
        if self.ENVIRONMENT.lower() in ("production", "prod"):
            if not self.SECRET_KEY or self.SECRET_KEY == "change-this-in-production":
                raise RuntimeError("SECRET_KEY must be set in production.")
            if self.DEBUG:
                raise RuntimeError("DEBUG must be false in production.")
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"

    # Performance
    CACHE_TTL: int = int(os.getenv("CACHE_TTL", "3600"))
    MAX_REQUEST_SIZE: int = int(os.getenv("MAX_REQUEST_SIZE", "10485760"))

    # Feature Flags
    ENABLE_ANALYTICS: bool = os.getenv("ENABLE_ANALYTICS", "false").lower() == "true"
    ENABLE_CACHING: bool = os.getenv("ENABLE_CACHING", "true").lower() == "true"
    ENABLE_RATE_LIMITING: bool = os.getenv("ENABLE_RATE_LIMITING", "false").lower() == "true"


# Global settings instance
settings = Settings()
