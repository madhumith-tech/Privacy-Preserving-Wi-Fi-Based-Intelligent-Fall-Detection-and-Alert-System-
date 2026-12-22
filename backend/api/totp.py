"""RFC 6238 TOTP two-factor authentication with AES-256-GCM encryption and Argon2id recovery codes.

Plaintext TOTP secrets, OTP codes, recovery codes, and encryption keys are NEVER stored in SQLite
and NEVER logged.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Optional
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_RECOVERY_HASHER = PasswordHasher()
_TOTP_GCM_AAD = b"wifisense:totp:secret:v2"


def generate_totp_secret(num_bytes: int = 20) -> str:
    """Generate a random RFC 4648 Base32 TOTP secret (unpadded uppercase)."""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def _b32decode_padded(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    pad = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + pad, casefold=True)


def compute_totp(
    secret: str,
    *,
    for_time: Optional[float] = None,
    step_seconds: int = 30,
    digits: int = 6,
) -> tuple[str, int]:
    """Compute RFC 6238 HMAC-SHA1 TOTP code and time-step index."""
    ts = time.time() if for_time is None else float(for_time)
    step = int(ts // step_seconds)
    key = _b32decode_padded(secret)
    counter = struct.pack(">Q", step)
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    code = str(code_int % (10**digits)).zfill(digits)
    return code, step


def verify_totp(
    secret: str,
    code: str,
    *,
    for_time: Optional[float] = None,
    step_seconds: int = 30,
    digits: int = 6,
    window: int = 1,
    last_verified_step: Optional[int] = None,
) -> Optional[int]:
    """Verify a TOTP code with constant-time comparison and replay protection.

    Returns the matched time-step index if valid (and strictly newer than
    `last_verified_step`), otherwise None.
    """
    cleaned = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(cleaned) != digits:
        return None
    ts = time.time() if for_time is None else float(for_time)
    current_step = int(ts // step_seconds)
    for offset in range(-window, window + 1):
        candidate_step = current_step + offset
        if last_verified_step is not None and candidate_step <= last_verified_step:
            continue
        expected, _ = compute_totp(
            secret,
            for_time=candidate_step * step_seconds,
            step_seconds=step_seconds,
            digits=digits,
        )
        if hmac.compare_digest(cleaned, expected):
            return candidate_step
    return None


def build_otpauth_uri(secret: str, username: str, issuer: str = "Wi-FiSense") -> str:
    """Build standard otpauth:// URI compatible with common authenticator apps."""
    label = f"{quote(issuer)}:{quote(username)}"
    return (
        f"otpauth://totp/{label}?secret={quote(secret)}"
        f"&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    )


def _derive_aes256_key(master_key: bytes) -> bytes:
    """Derive a domain-separated 256-bit AES-GCM key from caller key material via HKDF-SHA256."""
    if not master_key or len(master_key) < 16:
        raise ValueError("Encryption key material must be at least 16 bytes.")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"wifisense-totp-gcm-salt-v2",
        info=b"wifisense-totp-secret-aes-256-gcm",
    ).derive(master_key)


def _derive_legacy_v1_stream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Legacy v1 HMAC-CTR keystream helper retained solely to decrypt v1 secrets for migration."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + struct.pack(">I", counter), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plaintext: str, master_key: bytes) -> str:
    """Encrypt a TOTP secret using AES-256-GCM with a random 96-bit nonce (format: v2:<b64>)."""
    aes_key = _derive_aes256_key(master_key)
    nonce = secrets.token_bytes(12)  # 96-bit random nonce
    ct = AESGCM(aes_key).encrypt(nonce, plaintext.encode("utf-8"), _TOTP_GCM_AAD)
    blob = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"v2:{blob}"


def decrypt_v1_secret(ciphertext: str, legacy_key: bytes) -> str:
    """Decrypt and verify a legacy v1 HMAC-CTR+MAC ciphertext (for migration only)."""
    if not ciphertext or not ciphertext.startswith("v1:"):
        raise ValueError("Expected v1 encrypted secret prefix.")
    try:
        raw = base64.urlsafe_b64decode(ciphertext[3:].encode("ascii"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Corrupt v1 encrypted secret encoding.") from exc
    if len(raw) < 16 + 32:
        raise ValueError("Corrupt v1 encrypted secret payload.")
    nonce = raw[:16]
    ct = raw[16:-32]
    tag = raw[-32:]
    enc_key = hmac.new(legacy_key, b"wifisense-totp-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(legacy_key, b"wifisense-totp-mac-v1", hashlib.sha256).digest()
    expected_tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Legacy v1 TOTP secret failed integrity verification.")
    stream = _derive_legacy_v1_stream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, stream))
    return pt.decode("utf-8")


def decrypt_secret(ciphertext: str, master_key: bytes) -> str:
    """Decrypt and authenticate an encrypted TOTP secret (v2 AES-256-GCM, or v1 legacy)."""
    if not ciphertext:
        raise ValueError("Empty encrypted secret payload.")
    if ciphertext.startswith("v2:"):
        try:
            raw = base64.urlsafe_b64decode(ciphertext[3:].encode("ascii"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("Corrupt v2 encrypted secret encoding.") from exc
        if len(raw) < 12 + 16:
            raise ValueError("Corrupt v2 encrypted secret payload.")
        nonce = raw[:12]
        ct = raw[12:]
        aes_key = _derive_aes256_key(master_key)
        try:
            pt = AESGCM(aes_key).decrypt(nonce, ct, _TOTP_GCM_AAD)
        except InvalidTag as exc:
            raise ValueError(
                "Encrypted TOTP secret failed AES-256-GCM authentication (tampered data or wrong key)."
            ) from exc
        return pt.decode("utf-8")
    if ciphertext.startswith("v1:"):
        return decrypt_v1_secret(ciphertext, master_key)
    raise ValueError("Unsupported encrypted secret format.")


def is_legacy_secret_format(ciphertext: Optional[str]) -> bool:
    return bool(ciphertext and str(ciphertext).startswith("v1:"))


def generate_recovery_codes(count: int = 8) -> list[str]:
    """Generate human-readable single-use recovery codes (e.g., XXXX-XXXX)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes: list[str] = []
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part1}-{part2}")
    return codes


def normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def hash_recovery_code(code: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Hash a normalized recovery code with Argon2id (returns ('argon2id', phc_hash))."""
    normalized = normalize_recovery_code(code)
    phc_hash = _RECOVERY_HASHER.hash(normalized)
    return "argon2id", phc_hash


def is_legacy_recovery_hash(expected_hash: str) -> bool:
    return not str(expected_hash or "").startswith("$argon2")


def verify_recovery_code(code: str, salt: str, expected_hash: str) -> bool:
    """Verify a recovery code against Argon2id (preferred) or legacy salted SHA-256."""
    normalized = normalize_recovery_code(code)
    if not normalized or not expected_hash:
        return False
    if expected_hash.startswith("$argon2"):
        try:
            _RECOVERY_HASHER.verify(expected_hash, normalized)
            return True
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    # Legacy salted SHA-256 transition fallback
    legacy_digest = hashlib.sha256(f"{salt}:{normalized}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(legacy_digest, expected_hash)
