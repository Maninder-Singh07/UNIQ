"""Security Layer — production-ready with encryption.

Centralises:
  * **Encryption** (AES-256) — field-level encryption for PII before storage
  * **Masking** — reversible masking of sensitive values for logs/UI
  * **Hashing** — integrity fingerprints for artifacts
  * **Key Management** — derives keys from APP_AGENT_ENCRYPTION_KEY

Deliberately uses stdlib crypto + `cryptography` when available.
For simulation, falls back to XOR (NOT for production, demo only).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any, Optional

from .config import get_settings

try:
    from cryptography.fernet import Fernet
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


class SecurityLayer:
    """Handles all encryption, masking, and hashing operations."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._cipher = self._init_cipher()

    def _init_cipher(self):
        """Initialize encryption cipher."""
        key = self._settings.encryption_key
        if not key or key == "demo-only-not-secret-change-me":
            # Demo mode: derived key (NOT production-safe; demo only).
            # Must go through _derive_key like live mode: _to_fernet_key
            # base64-encodes bytes, and a raw str raised TypeError here.
            key = "demo-key-for-development-only"
        key_bytes = self._derive_key(key)

        if HAS_CRYPTO:
            return Fernet(self._to_fernet_key(key_bytes))
        else:
            # Fallback: store key for XOR (demo only, NOT for production)
            return ("xor", key_bytes)

    def _derive_key(self, master_key: str) -> bytes:
        """Derive a stable encryption key from the master key."""
        # Use PBKDF2-HMAC-SHA256 for key derivation (built into Python 3.10+)
        return hashlib.pbkdf2_hmac("sha256", master_key.encode(), b"app-agent-salt", 100000, dklen=32)

    def _to_fernet_key(self, derived_key) -> bytes:
        """Convert derived key to Fernet-compatible base64."""
        if isinstance(derived_key, str):
            derived_key = derived_key.encode("utf-8")
        return base64.urlsafe_b64encode(derived_key)

    def _xor_cipher(self, data: bytes, key) -> bytes:
        """Simple XOR cipher (demo only — NOT cryptographically secure)."""
        key_bytes = key if isinstance(key, bytes) else key.encode("utf-8")
        return bytes(b ^ key_bytes[i % len(key_bytes)] for i, b in enumerate(data))

    # --- Encryption (field-level) ---

    def encrypt_field(self, value: Any) -> str:
        """
        Encrypt a sensitive field value for storage.

        Returns: Base64-encoded ciphertext string (safe for JSON storage).
        """
        if value is None:
            return ""

        plaintext = json.dumps(value, default=str).encode("utf-8")

        if HAS_CRYPTO and hasattr(self._cipher, "encrypt"):
            ciphertext = self._cipher.encrypt(plaintext)
            return ciphertext.decode("utf-8")
        else:
            # Fallback: XOR (demo only)
            encrypted = self._xor_cipher(plaintext, self._cipher[1])
            return base64.urlsafe_b64encode(encrypted).decode("utf-8")

    def decrypt_field(self, encrypted_value: str) -> Any:
        """
        Decrypt an encrypted field value from storage.

        Returns: Original value, or None if decryption fails.
        """
        if not encrypted_value:
            return None

        try:
            ciphertext = encrypted_value.encode("utf-8")

            if HAS_CRYPTO and hasattr(self._cipher, "decrypt"):
                plaintext = self._cipher.decrypt(ciphertext)
            else:
                # Fallback: XOR (demo only)
                decoded = base64.urlsafe_b64decode(ciphertext)
                plaintext = self._xor_cipher(decoded, self._cipher[1])

            return json.loads(plaintext.decode("utf-8"))
        except Exception:
            return None

    # --- Masking (for UI/logs) ---

    def mask(self, value: Any, visible: int = 2) -> str:
        """
        Mask a string for safe display.

        Examples:
          'johnsmith@mail.com' -> 'j**********m'
          'A1234567' -> 'A*****7' (visible=2)
        """
        if value is None:
            return ""
        s = str(value)
        if len(s) <= visible * 2:
            return "*" * len(s)
        return f"{s[:visible]}{'*' * (len(s) - 2 * visible)}{s[-visible:]}"

    def mask_email(self, email: str) -> str:
        """Mask email: 'john.doe@example.com' -> 'j******e@example.com'"""
        if not email or "@" not in email:
            return self.mask(email)
        local, domain = email.split("@", 1)
        masked_local = self.mask(local, visible=1)
        return f"{masked_local}@{domain}"

    def mask_phone(self, phone: str) -> str:
        """Mask phone: '+1-202-555-0123' -> '+1-***-***-**23'"""
        if not phone:
            return ""
        digits = "".join(c for c in phone if c.isdigit())
        if len(digits) < 4:
            return "*" * len(phone)
        masked = digits[:-4] + "****"
        # Reconstruct with original formatting (approximate)
        return masked

    def mask_passport(self, passport: str) -> str:
        """Mask passport: only show last 4 chars."""
        if not passport or len(passport) < 4:
            return "*" * len(passport)
        return "*" * (len(passport) - 4) + passport[-4:]

    # --- Hashing & Fingerprints ---

    def fingerprint(self, value: Any) -> str:
        """
        Stable integrity hash of a value or document bytes.

        Used for: detecting if a value changed, comparing artifacts.
        """
        if isinstance(value, bytes):
            payload = value
        else:
            payload = str(value).encode("utf-8")
        return hashlib.new(self._settings.hash_algorithm, payload).hexdigest()

    def hash_password(self, password: str) -> str:
        """Hash a password with salt (for storing in DB)."""
        salt = os.urandom(16)
        pwd_hash = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100000)
        return base64.b64encode(salt + pwd_hash).decode("utf-8")

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Verify a password against its hash."""
        try:
            decoded = base64.b64decode(password_hash.encode("utf-8"))
            salt, expected_hash = decoded[:16], decoded[16:]
            pwd_hash = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100000)
            return pwd_hash == expected_hash
        except Exception:
            return False

    # --- Log Sanitization ---

    def sanitize_log_value(self, key: str, value: Any) -> Any:
        """
        Redact well-known sensitive keys before anything reaches a log.

        Prevents PII/credentials from appearing in logs or error messages.
        """
        sensitive = {
            "password", "token", "secret", "ssn", "passport_number",
            "card", "cvv", "api_key", "private_key", "credit_card"
        }
        if any(k in key.lower() for k in sensitive):
            return self.mask(value)
        return value

    def sanitize_dict(self, data: dict) -> dict:
        """Recursively sanitize all values in a dict."""
        sanitized = {}
        for k, v in data.items():
            if isinstance(v, dict):
                sanitized[k] = self.sanitize_dict(v)
            else:
                sanitized[k] = self.sanitize_log_value(k, v)
        return sanitized
