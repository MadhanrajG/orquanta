# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta BYOK Encryption Foundation — Phase 3
==============================================
Symmetric encryption for customer-owned provider credentials (BYOK).

Security design:
- Fernet (AES-128 CBC + HMAC-SHA256) from the `cryptography` library — no custom crypto.
- Master key sourced exclusively from ORQUANTA_ENCRYPTION_KEY env var.
- Production fails closed: if the env var is absent, credential storage is rejected.
- Key versioning: each credential records the key_version used to encrypt it.
- Plaintext credentials are never logged, never returned in API responses, never persisted.
"""
from __future__ import annotations

import base64
import logging
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("orquanta.byok.encryption")

# Master key env var. Must be a URL-safe base64-encoded 32-byte value.
ENCRYPTION_KEY_ENV = "ORQUANTA_ENCRYPTION_KEY"


def _load_master_key() -> Optional[bytes]:
    """Load and validate the master encryption key from the environment.

    Returns the raw 32-byte key, or None when not configured.
    Never logs the key value.
    """
    raw = os.getenv(ENCRYPTION_KEY_ENV, "").strip()
    if not raw:
        return None
    try:
        decoded = base64.urlsafe_b64decode(raw + "==")
    except Exception:
        logger.warning("[BYOK] ORQUANTA_ENCRYPTION_KEY is not valid base64")
        return None
    if len(decoded) != 32:
        logger.warning("[BYOK] ORQUANTA_ENCRYPTION_KEY must decode to 32 bytes (got %d)", len(decoded))
        return None
    return decoded


def generate_encryption_key() -> str:
    """Generate a new base64-encoded Fernet master key for local development.

    Print once and store securely — ORQUANTA_ENCRYPTION_KEY=<value>.
    """
    return Fernet.generate_key().decode()


class BYOKEncryption:
    """Symmetric encryption wrapper for provider credentials.

    Fail-closed: construction raises when no encryption key is configured.
    Callers must handle this at service boundaries (refuse to store credentials
    rather than falling back to plaintext).
    """

    def __init__(self, key_version: int = 1) -> None:
        key_bytes = _load_master_key()
        if key_bytes is None:
            raise RuntimeError(
                "ORQUANTA_ENCRYPTION_KEY is not configured. "
                "Set it to a Fernet key (run: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())') "
                "or credential storage will be unavailable."
            )
        self._fernet = Fernet(base64.urlsafe_b64encode(key_bytes))
        self._key_version = key_version

    @property
    def key_version(self) -> int:
        return self._key_version

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a plaintext credential. Returns a base64-encoded Fernet token."""
        token = self._fernet.encrypt(plaintext.encode("utf-8"))
        return token.decode("utf-8")

    def decrypt(self, token: str) -> Optional[str]:
        """Decrypt a Fernet token. Returns None if the token is invalid/expired."""
        try:
            return self._fernet.decrypt(token.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            logger.warning("[BYOK] Failed to decrypt credential token (key version mismatch or corruption)")
            return None
        except Exception:
            logger.warning("[BYOK] Decryption error")
            return None

    def rotate_key(self, new_key_version: int) -> "BYOKEncryption":
        """Return a new BYOKEncryption instance with a different key version.

        The same master key is used; key_version is a logical marker for
        future multi-key rotation support.
        """
        key_bytes = _load_master_key()
        if key_bytes is None:
            raise RuntimeError("ORQUANTA_ENCRYPTION_KEY is not configured")
        instance = BYOKEncryption.__new__(BYOKEncryption)
        instance._fernet = Fernet(base64.urlsafe_b64encode(key_bytes))
        instance._key_version = new_key_version
        return instance


# ---------------------------------------------------------------------------
# Lazy singleton (constructed on first use to avoid failing import at startup
# when no encryption key is configured — callers handle the absence).
# ---------------------------------------------------------------------------

_encryption: Optional[BYOKEncryption] = None
_encryption_error: Optional[str] = None


def get_encryption() -> Optional[BYOKEncryption]:
    """Return the singleton BYOKEncryption, or None if not configured.

    Callers must check for None and fail closed (reject credential storage).
    """
    global _encryption, _encryption_error
    if _encryption is None and _encryption_error is None:
        try:
            _encryption = BYOKEncryption()
        except RuntimeError as exc:
            _encryption_error = str(exc)
            logger.warning("[BYOK] %s", exc)
    return _encryption


def encryption_required() -> BYOKEncryption:
    """Return the encryption instance or raise if unavailable (fail-closed)."""
    enc = get_encryption()
    if enc is None:
        raise RuntimeError(_encryption_error or "BYOK encryption is not configured")
    return enc


def mask_credential(value: str, show: int = 4) -> str:
    """Mask a credential for safe display. Shows only the last `show` characters."""
    if not value or len(value) <= show:
        return "****"
    return "*" * (len(value) - show) + value[-show:]
