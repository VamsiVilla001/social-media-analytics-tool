"""Symmetric encryption for platform credentials stored in the database.

Secrets are written encrypted and are never returned to any client. Only the worker
and the connector layer ever decrypt them, and only in-process.
"""

from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

log = logging.getLogger(__name__)


class CredentialCipherError(RuntimeError):
    """Raised when a credential cannot be encrypted or decrypted."""


def _build_cipher() -> Fernet:
    key = settings.credential_encryption_key.strip()
    if not key:
        if settings.is_production:
            raise CredentialCipherError(
                "CREDENTIAL_ENCRYPTION_KEY must be set in production"
            )
        # Deterministic development key derived from SECRET_KEY so local restarts can
        # still read previously stored credentials. Never used in production.
        log.warning(
            "CREDENTIAL_ENCRYPTION_KEY is unset — deriving a development key from "
            "SECRET_KEY. Set a real key before deploying."
        )
        derived = hashlib.sha256(settings.secret_key.encode()).digest()
        key = base64.urlsafe_b64encode(derived).decode()
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:  # malformed key
        raise CredentialCipherError(
            "CREDENTIAL_ENCRYPTION_KEY is not a valid Fernet key. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet;"
            'print(Fernet.generate_key().decode())"'
        ) from exc


_cipher: Fernet | None = None


def _cipher_instance() -> Fernet:
    global _cipher
    if _cipher is None:
        _cipher = _build_cipher()
    return _cipher


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        raise CredentialCipherError("refusing to encrypt an empty secret")
    return _cipher_instance().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    try:
        return _cipher_instance().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise CredentialCipherError(
            "stored credential could not be decrypted — the encryption key changed"
        ) from exc


def mask_secret(plaintext: str) -> str:
    """Display hint only: never enough to reconstruct the secret."""
    if len(plaintext) <= 8:
        return "•" * len(plaintext)
    return f"{plaintext[:4]}{'•' * 8}{plaintext[-4:]}"
