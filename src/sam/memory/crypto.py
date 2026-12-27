"""Cryptographic foundation and Windows DPAPI key management for SAM V3 (M2).

Uses only vetted primitives from `cryptography` (AES-256-GCM, HKDF-SHA256) and
Python stdlib (`hmac`, `hashlib`, `os`, `ctypes` for Windows DPAPI).

Security invariants:
- Fresh 12-byte random nonce from `os.urandom` for every AES-256-GCM encryption.
- Domain-separated subkeys (CEK, VEK, IK) derived via HKDF-SHA256.
- Keyed HMAC-SHA256 integrity tags verified in constant time.
- Raw DEKs are NEVER exposed through public interfaces or logged.
- Missing, corrupt, or unreadable envelopes ALWAYS fail closed (no silent regeneration).
- Supports multi-version DEK envelopes for crash-safe key rotation (retiring DEKs
  are retained until explicitly finalized after verification).
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import getpass
import hashlib
import hmac
import json
import os
import shutil

# Fixed argv, shell=False, used strictly for icacls ACL hardening on key.envelope.
import subprocess  # nosec B404
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from sam.core.config import atomic_write_json
from sam.memory.errors import (
    MemoryBackupError,
    MemoryDecryptionError,
    MemoryDPAPIError,
    MemoryEncryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
)

KEY_SIZE_BYTES = 32  # 256-bit
NONCE_SIZE_BYTES = 12  # 96-bit recommended for AES-GCM
GCM_TAG_SIZE_BYTES = 16  # 128-bit authentication tag
ENVELOPE_FORMAT_VERSION = 1

# Domain-separation labels approved in docs/V3_MEMORY_DESIGN.md
INFO_CEK = b"sam-content-aead-v1"
INFO_VEK = b"sam-vector-aead-v1"
INFO_IK = b"sam-memory-integrity-v1"
INFO_BIK = b"sam-backup-manifest-hmac-v1"

# Versioned scrypt parameters and strict pre-allocation safety bounds
BACKUP_ENVELOPE_FORMAT_VERSION = 1
BACKUP_KDF_ALGORITHM = "scrypt"
SCRYPT_DEFAULT_N = 131_072  # 2**17 (128 MiB with r=8); older backups store their own N
SCRYPT_DEFAULT_R = 8
SCRYPT_DEFAULT_P = 1
SCRYPT_SALT_BYTES = 16
BACKUP_PASSPHRASE_MIN_CHARS = 12
BACKUP_PASSPHRASE_MIN_DISTINCT = 5
SCRYPT_MIN_N = 16_384  # 2**14
SCRYPT_MAX_N = 262_144  # 2**18
SCRYPT_MIN_R = 1
SCRYPT_MAX_R = 16
SCRYPT_MIN_P = 1
SCRYPT_MAX_P = 4
SCRYPT_MAX_MEM_BYTES = 256 * 1024 * 1024  # 256 MiB hard cap

# Windows DPAPI flag preventing UI prompts in CLI / background contexts
CRYPTPROTECT_UI_FORBIDDEN = 0x01


def generate_dek() -> bytes:
    """Generate a cryptographically secure random 256-bit DEK."""
    return os.urandom(KEY_SIZE_BYTES)


def generate_nonce() -> bytes:
    """Generate a fresh cryptographically secure 96-bit AES-GCM nonce."""
    return os.urandom(NONCE_SIZE_BYTES)


def _validate_bytes(
    value: object,
    name: str,
    *,
    min_len: int = 1,
    exact_len: int | None = None,
) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise MemoryEncryptionError(f"{name} must be bytes.")
    raw = bytes(value)
    if exact_len is not None and len(raw) != exact_len:
        raise MemoryEncryptionError(f"{name} must be exactly {exact_len} bytes.")
    if len(raw) < min_len:
        raise MemoryEncryptionError(f"{name} must be at least {min_len} bytes.")
    return raw


def derive_subkey(dek: bytes, info: bytes, *, salt: bytes | None = None) -> bytes:
    """Derive a 256-bit domain-separated subkey from a DEK using HKDF-SHA256."""
    if not isinstance(dek, (bytes, bytearray, memoryview)) or len(dek) != KEY_SIZE_BYTES:
        raise MemoryKeyError(f"DEK must be exactly {KEY_SIZE_BYTES} bytes.")
    if not isinstance(info, (bytes, bytearray, memoryview)) or len(info) == 0:
        raise MemoryKeyError("HKDF info label must be non-empty bytes.")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_SIZE_BYTES,
        salt=salt,
        info=bytes(info),
    )
    return hkdf.derive(bytes(dek))


@dataclass(frozen=True, slots=True)
class DerivedKeys:
    """Domain-separated subkeys derived from a single DEK (redacted from repr)."""

    cek: bytes = field(repr=False)
    vek: bytes = field(repr=False)
    ik: bytes = field(repr=False)


def derive_memory_keys(dek: bytes) -> DerivedKeys:
    """Derive CEK, VEK, and IK subkeys from a 256-bit DEK."""
    return DerivedKeys(
        cek=derive_subkey(dek, INFO_CEK),
        vek=derive_subkey(dek, INFO_VEK),
        ik=derive_subkey(dek, INFO_IK),
    )


def derive_backup_manifest_key(snapshot_dek: bytes) -> bytes:
    """Derive domain-separated HMAC key (`BIK`) for authenticating backup manifests."""
    return derive_subkey(snapshot_dek, INFO_BIK)


def validate_scrypt_params(n: object, r: object, p: object) -> tuple[int, int, int]:
    """Validate scrypt parameters strictly BEFORE allocating memory."""
    for name, val in (("n", n), ("r", r), ("p", p)):
        if isinstance(val, bool) or not isinstance(val, int):
            raise MemoryBackupError(f"scrypt parameter '{name}' must be an integer.")
    n_i, r_i, p_i = int(n), int(r), int(p)  # type: ignore[arg-type]
    if n_i < SCRYPT_MIN_N or n_i > SCRYPT_MAX_N or (n_i & (n_i - 1)) != 0:
        raise MemoryBackupError(
            f"scrypt 'n' must be a power of 2 in [{SCRYPT_MIN_N}, {SCRYPT_MAX_N}]."
        )
    if r_i < SCRYPT_MIN_R or r_i > SCRYPT_MAX_R:
        raise MemoryBackupError(f"scrypt 'r' must be in [{SCRYPT_MIN_R}, {SCRYPT_MAX_R}].")
    if p_i < SCRYPT_MIN_P or p_i > SCRYPT_MAX_P:
        raise MemoryBackupError(f"scrypt 'p' must be in [{SCRYPT_MIN_P}, {SCRYPT_MAX_P}].")
    est_bytes = 128 * n_i * r_i * p_i
    if est_bytes > SCRYPT_MAX_MEM_BYTES:
        raise MemoryBackupError("scrypt parameters exceed maximum allowed memory budget.")
    return n_i, r_i, p_i


def build_backup_envelope_aad(backup_id: str, key_version: int) -> bytes:
    """Build domain-separated AAD matching docs/V3_MEMORY_DESIGN.md."""
    if not isinstance(backup_id, str) or not backup_id.strip():
        raise MemoryBackupError("backup_id must be a non-empty string.")
    if isinstance(key_version, bool) or not isinstance(key_version, int) or key_version < 1:
        raise MemoryBackupError("key_version must be a positive integer.")
    return f"backup|v{BACKUP_ENVELOPE_FORMAT_VERSION}|{backup_id}|kv{key_version}".encode()


def validate_new_backup_passphrase(passphrase: object) -> None:
    """Refuse trivially guessable passphrases for NEW backups.

    Never apply this when opening a backup: older ones may use a shorter passphrase.
    """
    if not isinstance(passphrase, str) or not passphrase:
        raise MemoryBackupError("Backup passphrase must be a non-empty string.")
    if (
        len(passphrase.strip()) < BACKUP_PASSPHRASE_MIN_CHARS
        or len(set(passphrase)) < BACKUP_PASSPHRASE_MIN_DISTINCT
    ):
        raise MemoryBackupError(
            f"Backup passphrase must have at least {BACKUP_PASSPHRASE_MIN_CHARS} characters, "
            f"{BACKUP_PASSPHRASE_MIN_DISTINCT} of them different. "
            "A few unrelated words work well."
        )


def _derive_scrypt_kek(
    passphrase: str,
    salt: bytes,
    *,
    n: int,
    r: int,
    p: int,
) -> bytes:
    if not isinstance(passphrase, str) or not passphrase:
        raise MemoryBackupError("Backup passphrase must be a non-empty string.")
    n_i, r_i, p_i = validate_scrypt_params(n, r, p)
    if not isinstance(salt, (bytes, bytearray, memoryview)) or len(salt) < SCRYPT_SALT_BYTES:
        raise MemoryBackupError(f"scrypt salt must be at least {SCRYPT_SALT_BYTES} bytes.")
    kdf = Scrypt(salt=bytes(salt), length=KEY_SIZE_BYTES, n=n_i, r=r_i, p=p_i)
    return kdf.derive(passphrase.encode("utf-8"))


def create_backup_key_envelope(
    snapshot_dek: bytes,
    passphrase: str,
    *,
    backup_id: str,
    key_version: int = 1,
    n: int = SCRYPT_DEFAULT_N,
    r: int = SCRYPT_DEFAULT_R,
    p: int = SCRYPT_DEFAULT_P,
) -> dict[str, object]:
    """Wrap an independent snapshot DEK with scrypt + AES-256-GCM."""
    if (
        not isinstance(snapshot_dek, (bytes, bytearray, memoryview))
        or len(snapshot_dek) != KEY_SIZE_BYTES
    ):
        raise MemoryBackupError(f"snapshot_dek must be exactly {KEY_SIZE_BYTES} bytes.")
    n_i, r_i, p_i = validate_scrypt_params(n, r, p)
    salt = os.urandom(SCRYPT_SALT_BYTES)
    kek = _derive_scrypt_kek(passphrase, salt, n=n_i, r=r_i, p=p_i)
    aad = build_backup_envelope_aad(backup_id, key_version)
    encrypted = encrypt_aead(kek, bytes(snapshot_dek), aad)
    return {
        "format_version": BACKUP_ENVELOPE_FORMAT_VERSION,
        "algorithm": BACKUP_KDF_ALGORITHM,
        "backup_id": backup_id,
        "key_version": key_version,
        "kdf_params": {
            "n": n_i,
            "r": r_i,
            "p": p_i,
            "salt": base64.b64encode(salt).decode("ascii"),
            "dklen": KEY_SIZE_BYTES,
        },
        "nonce": base64.b64encode(encrypted.nonce).decode("ascii"),
        "wrapped_dek": base64.b64encode(encrypted.ciphertext).decode("ascii"),
    }


def unwrap_backup_dek(envelope: object, passphrase: str) -> bytes:
    """Validate envelope bounds before allocation, then derive KEK and unwrap snapshot DEK."""
    if not isinstance(envelope, dict):
        raise MemoryBackupError("Backup key envelope must be a JSON object.")
    if envelope.get("format_version") != BACKUP_ENVELOPE_FORMAT_VERSION:
        raise MemoryBackupError("Unsupported backup key envelope format version.")
    if envelope.get("algorithm") != BACKUP_KDF_ALGORITHM:
        raise MemoryBackupError("Unsupported backup key derivation algorithm.")

    backup_id = envelope.get("backup_id")
    key_version = envelope.get("key_version")
    aad = build_backup_envelope_aad(backup_id, key_version)  # type: ignore[arg-type]

    params = envelope.get("kdf_params")
    if not isinstance(params, dict):
        raise MemoryBackupError("Backup key envelope missing 'kdf_params'.")
    if params.get("dklen") != KEY_SIZE_BYTES:
        raise MemoryBackupError("Unsupported backup KDF derived key length.")
    n_i, r_i, p_i = validate_scrypt_params(params.get("n"), params.get("r"), params.get("p"))

    salt_b64 = params.get("salt")
    nonce_b64 = envelope.get("nonce")
    wrapped_b64 = envelope.get("wrapped_dek")
    for field_name, val in (
        ("salt", salt_b64),
        ("nonce", nonce_b64),
        ("wrapped_dek", wrapped_b64),
    ):
        if not isinstance(val, str) or not val:
            raise MemoryBackupError(f"Backup envelope missing valid '{field_name}'.")

    try:
        salt = base64.b64decode(salt_b64.encode("ascii"), validate=True)  # type: ignore[union-attr]
        nonce = base64.b64decode(nonce_b64.encode("ascii"), validate=True)  # type: ignore[union-attr]
        wrapped = base64.b64decode(wrapped_b64.encode("ascii"), validate=True)  # type: ignore[union-attr]
    except (ValueError, UnicodeEncodeError) as exc:
        raise MemoryBackupError("Backup envelope contains invalid base64 fields.") from exc

    kek = _derive_scrypt_kek(passphrase, salt, n=n_i, r=r_i, p=p_i)
    try:
        dek = decrypt_aead(kek, nonce, wrapped, aad)
    except MemoryDecryptionError as exc:
        raise MemoryBackupError(
            "Failed to unwrap backup DEK (wrong passphrase or tampered envelope)."
        ) from exc
    if len(dek) != KEY_SIZE_BYTES:
        raise MemoryBackupError("Unwrapped backup DEK has invalid length.")
    return dek


@dataclass(frozen=True, slots=True)
class EncryptedPayload:
    """AES-256-GCM nonce and ciphertext+tag container (redacted from repr)."""

    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


def encrypt_aead(key: bytes, plaintext: bytes, aad: bytes) -> EncryptedPayload:
    """Encrypt `plaintext` with AES-256-GCM using a fresh 12-byte random nonce."""
    if not isinstance(key, (bytes, bytearray, memoryview)) or len(key) != KEY_SIZE_BYTES:
        raise MemoryEncryptionError(f"AES-256-GCM key must be exactly {KEY_SIZE_BYTES} bytes.")
    pt_bytes = _validate_bytes(plaintext, "plaintext", min_len=0)
    aad_bytes = _validate_bytes(aad, "aad", min_len=1)
    nonce = generate_nonce()
    try:
        ciphertext = AESGCM(bytes(key)).encrypt(nonce, pt_bytes, aad_bytes)
    except Exception as exc:
        raise MemoryEncryptionError("AES-256-GCM encryption failed.") from exc
    return EncryptedPayload(nonce=nonce, ciphertext=ciphertext)


def decrypt_aead(key: bytes, nonce: bytes, ciphertext: bytes, aad: bytes) -> bytes:
    """Decrypt and authenticate AES-256-GCM ciphertext (fail closed on any error)."""
    if not isinstance(key, (bytes, bytearray, memoryview)) or len(key) != KEY_SIZE_BYTES:
        raise MemoryDecryptionError(f"AES-256-GCM key must be exactly {KEY_SIZE_BYTES} bytes.")
    if not isinstance(nonce, (bytes, bytearray, memoryview)) or len(nonce) != NONCE_SIZE_BYTES:
        raise MemoryDecryptionError(f"Nonce must be exactly {NONCE_SIZE_BYTES} bytes.")
    if (
        not isinstance(ciphertext, (bytes, bytearray, memoryview))
        or len(ciphertext) < GCM_TAG_SIZE_BYTES
    ):
        raise MemoryDecryptionError("Ciphertext is truncated or invalid.")
    if not isinstance(aad, (bytes, bytearray, memoryview)) or len(aad) == 0:
        raise MemoryDecryptionError("AAD must be non-empty bytes.")
    try:
        return AESGCM(bytes(key)).decrypt(bytes(nonce), bytes(ciphertext), bytes(aad))
    except InvalidTag as exc:
        raise MemoryDecryptionError(
            "Authentication failed (invalid tag, key, nonce, or AAD)."
        ) from exc
    except Exception as exc:
        raise MemoryDecryptionError("AES-256-GCM decryption failed.") from exc


def compute_hmac(integrity_key: bytes, data: bytes) -> bytes:
    """Compute keyed HMAC-SHA256 integrity tag over `data`."""
    if (
        not isinstance(integrity_key, (bytes, bytearray, memoryview))
        or len(integrity_key) != KEY_SIZE_BYTES
    ):
        raise MemoryIntegrityError(f"Integrity key must be exactly {KEY_SIZE_BYTES} bytes.")
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise MemoryIntegrityError("Data for HMAC must be bytes.")
    return hmac.new(bytes(integrity_key), bytes(data), hashlib.sha256).digest()


def verify_hmac(integrity_key: bytes, data: bytes, expected_mac: bytes) -> bool:
    """Verify HMAC-SHA256 in constant time."""
    if not isinstance(expected_mac, (bytes, bytearray, memoryview)):
        return False
    actual = compute_hmac(integrity_key, data)
    return hmac.compare_digest(actual, bytes(expected_mac))


def require_hmac(integrity_key: bytes, data: bytes, expected_mac: bytes) -> None:
    """Verify HMAC-SHA256 or raise `MemoryIntegrityError`."""
    if not verify_hmac(integrity_key, data, expected_mac):
        raise MemoryIntegrityError("HMAC integrity verification failed.")


class DPAPIProtector(Protocol):
    """Protocol for protecting and unprotecting raw DEK bytes via OS storage."""

    def protect(self, secret: bytes) -> bytes:
        ...

    def unprotect(self, protected: bytes) -> bytes:
        ...


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


class WindowsDPAPIProtector:
    """Windows DPAPI wrapper using CryptProtectData / CryptUnprotectData."""

    def __init__(self, *, description: str = "SAM V3 Memory DEK") -> None:
        if sys.platform != "win32":
            raise MemoryDPAPIError("Windows DPAPI is only supported on Windows.")
        self._description = description

    def protect(self, secret: bytes) -> bytes:
        if sys.platform != "win32":
            raise MemoryDPAPIError("Windows DPAPI is only supported on Windows.")
        if not isinstance(secret, (bytes, bytearray, memoryview)) or len(secret) == 0:
            raise MemoryDPAPIError("Cannot DPAPI-protect empty data.")
        raw = bytes(secret)
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            self._description,
            None,
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise MemoryDPAPIError("Windows DPAPI CryptProtectData failed.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            if out_blob.pbData:
                kernel32.LocalFree(out_blob.pbData)

    def unprotect(self, protected: bytes) -> bytes:
        if sys.platform != "win32":
            raise MemoryDPAPIError("Windows DPAPI is only supported on Windows.")
        if not isinstance(protected, (bytes, bytearray, memoryview)) or len(protected) == 0:
            raise MemoryDPAPIError("Cannot DPAPI-unprotect empty data.")
        raw = bytes(protected)
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise MemoryDPAPIError("Windows DPAPI CryptUnprotectData failed.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            if out_blob.pbData:
                kernel32.LocalFree(out_blob.pbData)


def restrict_envelope_permissions(path: Path) -> bool:
    """Restrict key envelope file permissions to the current user (best effort)."""
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o600)
            return True
        except OSError:
            return False

    icacls = shutil.which("icacls")
    if not icacls:
        return False
    username = getpass.getuser()
    if not username:
        return False
    try:
        # Fixed argv, no shell, grants read/write strictly to current Windows user.
        proc = subprocess.run(  # noqa: S603  # nosec B603
            [icacls, str(path), "/inheritance:r", "/grant:r", f"{username}:(R,W)"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def restrict_directory_permissions(path: Path) -> bool:
    """Restrict a directory ACL to the current user with inheritance (best effort)."""
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o700)
            return True
        except OSError:
            return False

    icacls = shutil.which("icacls")
    if not icacls:
        return False
    username = getpass.getuser()
    if not username:
        return False
    try:
        # Fixed argv, no shell, grants inherited full control strictly to current Windows user.
        proc = subprocess.run(  # noqa: S603  # nosec B603
            [icacls, str(path), "/inheritance:r", "/grant:r", f"{username}:(OI)(CI)F"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class KeyManager:
    """Manages DPAPI-wrapped DEK envelope and derived subkeys (never exposes raw DEK)."""

    def __init__(
        self,
        envelope_path: Path,
        *,
        protector: DPAPIProtector | None = None,
        existing_db_paths: tuple[Path, ...] = (),
    ) -> None:
        self.envelope_path = envelope_path
        self._protector = protector
        self._existing_db_paths = existing_db_paths
        self._active_key_version: int | None = None
        self._keys: DerivedKeys | None = None
        self._keys_by_version: dict[int, DerivedKeys] = {}
        self._wrapped_deks_b64: dict[str, str] = {}
        self._created_at: str | None = None

    def _get_protector(self) -> DPAPIProtector:
        if self._protector is None:
            self._protector = WindowsDPAPIProtector()
        return self._protector

    @property
    def is_unlocked(self) -> bool:
        return self._keys is not None

    @property
    def active_key_version(self) -> int:
        if self._active_key_version is None:
            raise MemoryKeyError("KeyManager is locked; call unlock() or initialize_new() first.")
        return self._active_key_version

    @property
    def available_key_versions(self) -> tuple[int, ...]:
        """Return sorted key versions currently loaded in memory (empty when locked)."""
        return tuple(sorted(self._keys_by_version.keys()))

    def _require_keys(self) -> DerivedKeys:
        if self._keys is None:
            raise MemoryKeyError("KeyManager is locked; call unlock() or initialize_new() first.")
        return self._keys

    def _require_keys_for_version(self, key_version: int) -> DerivedKeys:
        if isinstance(key_version, bool) or not isinstance(key_version, int) or key_version < 1:
            raise MemoryKeyError("key_version must be a positive integer.")
        keys = self._keys_by_version.get(key_version)
        if keys is None:
            raise MemoryKeyError(f"Requested key version {key_version} is not available.")
        return keys

    def _persist_envelope(
        self,
        *,
        active_kv: int,
        wrapped_deks_b64: dict[str, str],
        created_at: str,
    ) -> None:
        payload = {
            "format_version": ENVELOPE_FORMAT_VERSION,
            "active_key_version": active_kv,
            "deks": dict(wrapped_deks_b64),
            "created_at": created_at,
        }
        try:
            atomic_write_json(self.envelope_path, payload)
        except OSError as exc:
            raise MemoryKeyError(f"Failed to write key envelope atomically: {exc}") from exc
        restrict_envelope_permissions(self.envelope_path)

    def initialize_new(self) -> int:
        """Create a brand-new DPAPI-protected envelope ONLY if no envelope or DB exists."""
        if self.envelope_path.exists():
            raise MemoryKeyError(
                "Key envelope already exists; refusing to regenerate a replacement key."
            )
        existing_dbs = [p for p in self._existing_db_paths if p.exists()]
        if existing_dbs:
            raise MemoryKeyError(
                "Existing memory database detected without a key envelope; "
                "refusing to silently generate a replacement key."
            )

        dek = generate_dek()
        wrapped = self._get_protector().protect(dek)
        wrapped_map = {"1": base64.b64encode(wrapped).decode("ascii")}
        created_at = datetime.now(tz=UTC).isoformat()
        self._persist_envelope(
            active_kv=1,
            wrapped_deks_b64=wrapped_map,
            created_at=created_at,
        )

        derived = derive_memory_keys(dek)
        self._active_key_version = 1
        self._keys = derived
        self._keys_by_version = {1: derived}
        self._wrapped_deks_b64 = wrapped_map
        self._created_at = created_at
        return 1

    def unlock(self) -> int:
        """Load and unwrap ALL DEKs in the existing DPAPI envelope (fail closed on any error)."""
        if not self.envelope_path.exists():
            raise MemoryKeyError("Key envelope is missing; cannot unlock encrypted memory.")

        try:
            raw_text = self.envelope_path.read_text(encoding="utf-8")
            envelope = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            raise MemoryKeyError("Key envelope is unreadable or corrupted.") from exc

        if not isinstance(envelope, dict):
            raise MemoryKeyError("Key envelope root must be a JSON object.")
        if envelope.get("format_version") != ENVELOPE_FORMAT_VERSION:
            raise MemoryKeyError("Unsupported key envelope format version.")

        active_kv = envelope.get("active_key_version")
        if isinstance(active_kv, bool) or not isinstance(active_kv, int) or active_kv < 1:
            raise MemoryKeyError("Invalid active_key_version in key envelope.")

        deks = envelope.get("deks")
        if not isinstance(deks, dict) or not deks:
            raise MemoryKeyError("Key envelope missing 'deks' mapping.")
        if str(active_kv) not in deks:
            raise MemoryKeyError("Active wrapped DEK entry is missing from key envelope.")

        protector = self._get_protector()
        loaded_keys: dict[int, DerivedKeys] = {}
        validated_wrapped: dict[str, str] = {}

        for raw_kv, wrapped_b64 in deks.items():
            if not isinstance(raw_kv, str) or not raw_kv.isdigit() or int(raw_kv) < 1:
                raise MemoryKeyError("Invalid key version identifier in key envelope.")
            kv = int(raw_kv)
            if str(kv) != raw_kv:
                raise MemoryKeyError("Non-canonical key version identifier in key envelope.")
            if not isinstance(wrapped_b64, str) or not wrapped_b64:
                raise MemoryKeyError(f"Wrapped DEK entry for version {kv} is invalid.")
            try:
                wrapped = base64.b64decode(wrapped_b64.encode("ascii"), validate=True)
            except (ValueError, UnicodeEncodeError) as exc:
                raise MemoryKeyError(f"Wrapped DEK encoding for version {kv} is invalid.") from exc
            dek = protector.unprotect(wrapped)
            if len(dek) != KEY_SIZE_BYTES:
                raise MemoryKeyError(f"Unwrapped DEK for version {kv} has invalid length.")
            loaded_keys[kv] = derive_memory_keys(dek)
            validated_wrapped[raw_kv] = wrapped_b64

        self._active_key_version = active_kv
        self._keys_by_version = loaded_keys
        self._keys = loaded_keys[active_kv]
        self._wrapped_deks_b64 = validated_wrapped
        raw_created = envelope.get("created_at")
        self._created_at = (
            raw_created if isinstance(raw_created, str) else datetime.now(tz=UTC).isoformat()
        )
        return active_kv

    def matches_envelope_on_disk(self) -> bool:
        """Return True if the unlocked keys are still exactly those in the envelope file.

        Another SAM process may have rotated, restored, or wiped the store meanwhile.
        """
        if not self.is_unlocked:
            return False
        try:
            envelope = json.loads(self.envelope_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return (
            isinstance(envelope, dict)
            and envelope.get("active_key_version") == self._active_key_version
            and envelope.get("deks") == self._wrapped_deks_b64
        )

    def stage_next_dek(self) -> int:
        """Generate and persist a staged DEK for `max(versions) + 1` without activating it."""
        self._require_keys()
        active_kv = self.active_key_version
        next_kv = max(self._keys_by_version.keys()) + 1
        dek = generate_dek()
        wrapped = self._get_protector().protect(dek)
        updated_wrapped = dict(self._wrapped_deks_b64)
        updated_wrapped[str(next_kv)] = base64.b64encode(wrapped).decode("ascii")
        created_at = self._created_at or datetime.now(tz=UTC).isoformat()

        self._persist_envelope(
            active_kv=active_kv,
            wrapped_deks_b64=updated_wrapped,
            created_at=created_at,
        )
        self._wrapped_deks_b64 = updated_wrapped
        self._keys_by_version[next_kv] = derive_memory_keys(dek)
        return next_kv

    def promote_key_version(self, target_kv: int) -> None:
        """Promote an already-staged key version to active while retaining retiring DEKs."""
        self._require_keys()
        if target_kv not in self._keys_by_version:
            raise MemoryKeyError(f"Cannot promote unavailable key version {target_kv}.")
        created_at = self._created_at or datetime.now(tz=UTC).isoformat()
        self._persist_envelope(
            active_kv=target_kv,
            wrapped_deks_b64=self._wrapped_deks_b64,
            created_at=created_at,
        )
        self._active_key_version = target_kv
        self._keys = self._keys_by_version[target_kv]

    def finalize_key_version(self, keep_kv: int) -> tuple[int, ...]:
        """Drop all non-active retiring DEKs once both DBs are verified on `keep_kv`."""
        self._require_keys()
        if keep_kv != self._active_key_version or keep_kv not in self._keys_by_version:
            raise MemoryKeyError(
                f"Can only finalize on the active verified key version (got {keep_kv})."
            )
        dropped = tuple(sorted(kv for kv in self._keys_by_version if kv != keep_kv))
        if not dropped:
            return ()

        kept_wrapped = {str(keep_kv): self._wrapped_deks_b64[str(keep_kv)]}
        created_at = self._created_at or datetime.now(tz=UTC).isoformat()
        self._persist_envelope(
            active_kv=keep_kv,
            wrapped_deks_b64=kept_wrapped,
            created_at=created_at,
        )
        self._wrapped_deks_b64 = kept_wrapped
        self._keys_by_version = {keep_kv: self._keys_by_version[keep_kv]}
        self._keys = self._keys_by_version[keep_kv]
        return dropped

    def lock(self) -> None:
        """Drop references to all derived in-memory subkeys."""
        self._keys = None
        self._active_key_version = None
        self._keys_by_version.clear()
        self._wrapped_deks_b64.clear()

    def encrypt_content(self, plaintext: bytes, aad: bytes) -> EncryptedPayload:
        return encrypt_aead(self._require_keys().cek, plaintext, aad)

    def decrypt_content(self, nonce: bytes, ciphertext: bytes, aad: bytes) -> bytes:
        return decrypt_aead(self._require_keys().cek, nonce, ciphertext, aad)

    def encrypt_vector(self, plaintext: bytes, aad: bytes) -> EncryptedPayload:
        return encrypt_aead(self._require_keys().vek, plaintext, aad)

    def decrypt_vector(self, nonce: bytes, ciphertext: bytes, aad: bytes) -> bytes:
        return decrypt_aead(self._require_keys().vek, nonce, ciphertext, aad)

    def compute_integrity_mac(self, data: bytes) -> bytes:
        return compute_hmac(self._require_keys().ik, data)

    def verify_integrity_mac(self, data: bytes, expected_mac: bytes) -> bool:
        return verify_hmac(self._require_keys().ik, data, expected_mac)

    def require_integrity_mac(self, data: bytes, expected_mac: bytes) -> None:
        require_hmac(self._require_keys().ik, data, expected_mac)

    def encrypt_content_with_version(
        self,
        plaintext: bytes,
        aad: bytes,
        key_version: int,
    ) -> EncryptedPayload:
        return encrypt_aead(self._require_keys_for_version(key_version).cek, plaintext, aad)

    def decrypt_content_with_version(
        self,
        nonce: bytes,
        ciphertext: bytes,
        aad: bytes,
        key_version: int,
    ) -> bytes:
        return decrypt_aead(
            self._require_keys_for_version(key_version).cek, nonce, ciphertext, aad
        )

    def encrypt_vector_with_version(
        self,
        plaintext: bytes,
        aad: bytes,
        key_version: int,
    ) -> EncryptedPayload:
        return encrypt_aead(self._require_keys_for_version(key_version).vek, plaintext, aad)

    def decrypt_vector_with_version(
        self,
        nonce: bytes,
        ciphertext: bytes,
        aad: bytes,
        key_version: int,
    ) -> bytes:
        return decrypt_aead(
            self._require_keys_for_version(key_version).vek, nonce, ciphertext, aad
        )

    def compute_integrity_mac_with_version(self, data: bytes, key_version: int) -> bytes:
        return compute_hmac(self._require_keys_for_version(key_version).ik, data)

    def verify_integrity_mac_with_version(
        self,
        data: bytes,
        expected_mac: bytes,
        key_version: int,
    ) -> bool:
        return verify_hmac(self._require_keys_for_version(key_version).ik, data, expected_mac)

    def require_integrity_mac_with_version(
        self,
        data: bytes,
        expected_mac: bytes,
        key_version: int,
    ) -> None:
        require_hmac(self._require_keys_for_version(key_version).ik, data, expected_mac)
