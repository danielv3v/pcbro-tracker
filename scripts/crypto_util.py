"""AES-256-GCM encryption utilities interoperable with Browser Web Crypto API.

Uses PBKDF2-HMAC-SHA256 (600,000 iterations) to derive a 256-bit AES-GCM key
from a user passphrase, with fresh random 16-byte salt and 12-byte IV on every
encryption call.
"""

from __future__ import annotations

import base64
import json
import os
import zlib
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

DEFAULT_ITERATIONS = 600_000
SALT_BYTES = 16
IV_BYTES = 12
KEY_BYTES = 32


def _derive_key(passphrase: str, salt: bytes, iterations: int = DEFAULT_ITERATIONS) -> bytes:
    if not passphrase:
        raise ValueError("Passphrase must not be empty.")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_BYTES,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_bytes(
    plaintext: bytes,
    passphrase: str,
    *,
    compress: bool = False,
    iterations: int = DEFAULT_ITERATIONS,
) -> dict[str, Any]:
    """Encrypt arbitrary bytes into a JSON-serializable AES-256-GCM envelope."""
    payload = zlib.compress(plaintext, level=6) if compress else plaintext
    salt = os.urandom(SALT_BYTES)
    iv = os.urandom(IV_BYTES)
    key = _derive_key(passphrase, salt, iterations=iterations)
    ciphertext = AESGCM(key).encrypt(iv, payload, None)
    return {
        "v": 1,
        "alg": "AES-256-GCM",
        "kdf": "PBKDF2-SHA256",
        "iterations": iterations,
        "compressed": compress,
        "salt": base64.b64encode(salt).decode("ascii"),
        "iv": base64.b64encode(iv).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
    }


def decrypt_bytes(envelope: dict[str, Any], passphrase: str) -> bytes:
    """Decrypt an AES-256-GCM envelope back to raw bytes."""
    if envelope.get("v") != 1 or envelope.get("alg") != "AES-256-GCM":
        raise ValueError(f"Unsupported encryption envelope: {envelope.get('alg')}")
    salt = base64.b64decode(envelope["salt"])
    iv = base64.b64decode(envelope["iv"])
    ciphertext = base64.b64decode(envelope["ct"])
    iterations = int(envelope.get("iterations", DEFAULT_ITERATIONS))
    key = _derive_key(passphrase, salt, iterations=iterations)
    plaintext = AESGCM(key).decrypt(iv, ciphertext, None)
    if envelope.get("compressed"):
        return zlib.decompress(plaintext)
    return plaintext


def encrypt_json_to_file(
    data: Any,
    output_path: Path,
    passphrase: str,
    *,
    iterations: int = DEFAULT_ITERATIONS,
) -> None:
    """Encrypt JSON data (uncompressed UTF-8) for direct Browser Web Crypto decryption."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    envelope = encrypt_bytes(raw, passphrase, compress=False, iterations=iterations)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(envelope, separators=(",", ":")), encoding="utf-8")


def decrypt_json_from_file(input_path: Path, passphrase: str) -> Any:
    """Decrypt an encrypted JSON file created by encrypt_json_to_file."""
    envelope = json.loads(input_path.read_text(encoding="utf-8"))
    raw = decrypt_bytes(envelope, passphrase)
    return json.loads(raw.decode("utf-8"))


def encrypt_file(
    source_path: Path,
    dest_path: Path,
    passphrase: str,
    *,
    compress: bool = True,
    iterations: int = DEFAULT_ITERATIONS,
) -> None:
    """Encrypt a binary file (such as SQLite DB) with optional zlib compression."""
    raw = source_path.read_bytes()
    envelope = encrypt_bytes(raw, passphrase, compress=compress, iterations=iterations)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(json.dumps(envelope, separators=(",", ":")), encoding="utf-8")


def decrypt_file(source_path: Path, dest_path: Path, passphrase: str) -> None:
    """Decrypt an encrypted binary file back to disk."""
    envelope = json.loads(source_path.read_text(encoding="utf-8"))
    raw = decrypt_bytes(envelope, passphrase)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(raw)
