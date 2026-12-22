"""Pure-stdlib RFC 6238 TOTP two-factor authentication with authenticated encryption at rest.

Zero external dependencies required. Plaintext TOTP secrets, OTP codes, and recovery
codes are NEVER stored in SQLite and NEVER logged.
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


def generate_totp_secret(num_bytes: int = 20) -> str:
    """Generate a random RFC 4648 Base32 TOTP secret (unpadded uppercase)."""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def _b32decode_padded(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    pad = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + pad, casefold=True)


def compute_totp(secret: str, *, for_time: Optional[float] = None, step_seconds: int = 30, digits: int = 6) -> tuple[str, int]:
    """Compute RFC 6238 HMAC-SHA1 TOTP code and time-step index."""
    ts = time.time() if for_time is None else float(for_time)
    step = int(ts // step_seconds)
    key = _b32decode_padded(secret)
    counter = struct.pack(">Q", step)
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    code = str(code_int % (10 ** digits)).zfill(digits)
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


def _derive_stream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Derive a deterministic keystream using HMAC-SHA256 in counter mode (stdlib only)."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + struct.pack(">I", counter), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plaintext: str, master_key: bytes) -> str:
    """Encrypt a TOTP secret using HMAC-SHA256 CTR + Encrypt-then-MAC (format: v1:<b64>)."""
    enc_key = hmac.new(master_key, b"wifisense-totp-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(master_key, b"wifisense-totp-mac-v1", hashlib.sha256).digest()
    nonce = secrets.token_bytes(16)
    pt = plaintext.encode("utf-8")
    stream = _derive_stream(enc_key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, stream))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    blob = base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")
    return f"v1:{blob}"


def decrypt_secret(ciphertext: str, master_key: bytes) -> str:
    """Decrypt and authenticate a v1-encrypted TOTP secret."""
    if not ciphertext or not ciphertext.startswith("v1:"):
        raise ValueError("Unsupported encrypted secret format.")
    raw = base64.urlsafe_b64decode(ciphertext[3:].encode("ascii"))
    if len(raw) < 16 + 32:
        raise ValueError("Corrupt encrypted secret payload.")
    nonce = raw[:16]
    ct = raw[16:-32]
    tag = raw[-32:]
    enc_key = hmac.new(master_key, b"wifisense-totp-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(master_key, b"wifisense-totp-mac-v1", hashlib.sha256).digest()
    expected_tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Encrypted TOTP secret failed integrity check (check WIFISENSE_SECRET_KEY).")
    stream = _derive_stream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, stream))
    return pt.decode("utf-8")


def generate_recovery_codes(count: int = 8) -> list[str]:
    """Generate human-readable single-use recovery codes (e.g., XXXX-XXXX)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes: list[str] = []
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part1}-{part2}")
    return codes


def hash_recovery_code(code: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Normalize and SHA-256 hash a recovery code with a per-code random salt."""
    normalized = "".join(ch for ch in code.upper() if ch.isalnum())
    chosen_salt = salt or secrets.token_hex(16)
    digest = hashlib.sha256(f"{chosen_salt}:{normalized}".encode("utf-8")).hexdigest()
    return chosen_salt, digest


def verify_recovery_code(code: str, salt: str, expected_sha256: str) -> bool:
    """Verify a recovery code against its salted SHA-256 digest in constant time."""
    _, digest = hash_recovery_code(code, salt=salt)
    return hmac.compare_digest(digest, expected_sha256)
