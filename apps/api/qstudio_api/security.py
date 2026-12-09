"""Password hashing, opaque tokens, TOTP and secret encryption."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# scrypt parameters (OWASP-recommended minimum N=2^17 for interactive logins is
# expensive on small containers; N=2^15, r=8, p=1 ≈ 32 MiB, ~50–100 ms).
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 1

_COMMON = {"password", "password123", "123456789012", "qwertyuiop12", "letmein12345", "quantum12345",
           "qiskit123456", "administrator", "welcome12345", "iloveyou1234", "passw0rd1234"}


class PasswordPolicyError(ValueError):
    pass


def check_password_policy(password: str, email: str = "") -> None:
    if len(password) < 12:
        raise PasswordPolicyError("Password must be at least 12 characters long")
    if len(password) > 256:
        raise PasswordPolicyError("Password must be at most 256 characters long")
    if password.lower() in _COMMON:
        raise PasswordPolicyError("Password is too common")
    local = email.split("@")[0].lower()
    if local and len(local) >= 4 and local in password.lower():
        raise PasswordPolicyError("Password must not contain your email name")
    if len(set(password)) < 5:
        raise PasswordPolicyError("Password is too repetitive")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
                        maxmem=64 * 1024 * 1024, dklen=32)
    return "scrypt${}${}${}${}${}".format(_SCRYPT_N, _SCRYPT_R, _SCRYPT_P,
                                          base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        # Constant-ish work to reduce user-enumeration timing differences.
        hashlib.scrypt(b"x", salt=b"0" * 16, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, maxmem=64 * 1024 * 1024, dklen=32)
        return False
    try:
        algo, n, r, p, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=int(n), r=int(r), p=int(p),
                            maxmem=64 * 1024 * 1024, dklen=len(base64.b64decode(dk_b64)))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except (ValueError, TypeError):
        return False


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_api_key() -> tuple[str, str, str]:
    """Return (full key, display prefix, hash)."""
    raw = "qsk_" + secrets.token_urlsafe(32)
    return raw, raw[:12], token_hash(raw)


# ------------------------------------------------------------------ TOTP
def totp_new_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def totp_code(secret: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    counter = int((at if at is not None else time.time()) // step)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return str(code).zfill(digits)


def totp_verify(secret: str, code: str, window: int = 1) -> bool:
    code = re.sub(r"\s", "", code or "")
    if not code.isdigit():
        return False
    now = time.time()
    return any(hmac.compare_digest(totp_code(secret, now + k * 30), code) for k in range(-window, window + 1))


def totp_uri(secret: str, email: str, issuer: str = "Q-Studio by QIRIS") -> str:
    from urllib.parse import quote
    return f"otpauth://totp/{quote(issuer)}:{quote(email)}?secret={secret}&issuer={quote(issuer)}"


# ------------------------------------------------------- secret envelope
class SecretBox:
    """AES-256-GCM authenticated encryption for provider credentials and MFA secrets.

    Ciphertext layout: version(1) | nonce(12) | ciphertext+tag.  In AWS the
    32-byte data key is itself stored in Secrets Manager (see SECURITY.md).
    """

    VERSION = 1

    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("SecretBox key must be 32 bytes")
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: bytes, aad: bytes = b"") -> bytes:
        nonce = os.urandom(12)
        return bytes([self.VERSION]) + nonce + self._aead.encrypt(nonce, plaintext, aad)

    def decrypt(self, blob: bytes, aad: bytes = b"") -> bytes:
        if not blob or blob[0] != self.VERSION:
            raise ValueError("Unknown secret envelope version")
        return self._aead.decrypt(blob[1:13], blob[13:], aad)


def redact(text: str, secrets_: list[str]) -> str:
    for s in secrets_:
        if s and len(s) >= 4:
            text = text.replace(s, "•••redacted•••")
    return text
