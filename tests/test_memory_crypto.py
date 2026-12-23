"""Adversarial & integration tests for SAM V3 M2 cryptographic foundation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from sam.core.logging_setup import close_logging, configure_logging
from sam.memory.crypto import (
    INFO_BIK,
    INFO_CEK,
    INFO_IK,
    INFO_VEK,
    KEY_SIZE_BYTES,
    NONCE_SIZE_BYTES,
    KeyManager,
    WindowsDPAPIProtector,
    compute_hmac,
    decrypt_aead,
    derive_backup_manifest_key,
    derive_memory_keys,
    derive_subkey,
    encrypt_aead,
    generate_dek,
    generate_nonce,
    require_hmac,
    verify_hmac,
)
from sam.memory.errors import (
    MemoryDecryptionError,
    MemoryDPAPIError,
    MemoryEncryptionError,
    MemoryError,
    MemoryIntegrityError,
    MemoryKeyError,
)


class _FakeDPAPIProtector:
    """Deterministic reversible mock protector for unit/failure tests."""

    def __init__(self, *, fail_protect: bool = False, fail_unprotect: bool = False) -> None:
        self.fail_protect = fail_protect
        self.fail_unprotect = fail_unprotect

    def protect(self, secret: bytes) -> bytes:
        if self.fail_protect:
            raise MemoryDPAPIError("Simulated DPAPI protect failure")
        return b"WRAP:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if self.fail_unprotect:
            raise MemoryDPAPIError("Simulated DPAPI unprotect failure")
        if not protected.startswith(b"WRAP:"):
            raise MemoryDPAPIError("Corrupted mock DPAPI blob")
        return protected[5:][::-1]


def test_aes_gcm_roundtrip_and_aad_binding() -> None:
    key = generate_dek()
    aad = b"mem|v1|kv1|uuid-1|long_term|private"
    plaintext = "Namaste SAM — secret test note".encode()

    enc = encrypt_aead(key, plaintext, aad)
    assert len(enc.nonce) == NONCE_SIZE_BYTES
    assert enc.ciphertext != plaintext
    assert decrypt_aead(key, enc.nonce, enc.ciphertext, aad) == plaintext


def test_aes_gcm_rejects_wrong_key_tamper_nonce_aad_truncation() -> None:
    key = generate_dek()
    wrong_key = generate_dek()
    aad = b"mem|v1|kv1|id-1|short_term|private"
    enc = encrypt_aead(key, b"sensitive memory payload", aad)

    with pytest.raises(MemoryDecryptionError):
        decrypt_aead(wrong_key, enc.nonce, enc.ciphertext, aad)

    tampered_ct = bytes([enc.ciphertext[0] ^ 0x01]) + enc.ciphertext[1:]
    with pytest.raises(MemoryDecryptionError):
        decrypt_aead(key, enc.nonce, tampered_ct, aad)

    tampered_nonce = bytes([enc.nonce[0] ^ 0x01]) + enc.nonce[1:]
    with pytest.raises(MemoryDecryptionError):
        decrypt_aead(key, tampered_nonce, enc.ciphertext, aad)

    with pytest.raises(MemoryDecryptionError):
        decrypt_aead(key, enc.nonce, enc.ciphertext, b"mem|v1|kv1|id-2|short_term|private")

    with pytest.raises(MemoryDecryptionError):
        decrypt_aead(key, enc.nonce, enc.ciphertext[:8], aad)

    with pytest.raises(MemoryDecryptionError):
        decrypt_aead(key, b"short", enc.ciphertext, aad)

    with pytest.raises(MemoryEncryptionError):
        encrypt_aead(b"short-key", b"data", aad)

    with pytest.raises(MemoryEncryptionError):
        encrypt_aead(key, b"data", b"")


def test_hkdf_domain_separation_and_determinism() -> None:
    dek = generate_dek()
    k1 = derive_memory_keys(dek)
    k2 = derive_memory_keys(dek)

    assert k1.cek == k2.cek
    assert k1.vek == k2.vek
    assert k1.ik == k2.ik
    assert len({k1.cek, k1.vek, k1.ik}) == 3
    assert k1.cek == derive_subkey(dek, INFO_CEK)
    assert k1.vek == derive_subkey(dek, INFO_VEK)
    assert k1.ik == derive_subkey(dek, INFO_IK)
    # Keys must never appear in repr
    assert dek.hex() not in repr(k1)

    with pytest.raises(MemoryKeyError):
        derive_subkey(b"too-short", INFO_CEK)
    with pytest.raises(MemoryKeyError):
        derive_subkey(dek, b"")


def test_hmac_verification_and_tampering() -> None:
    ik = derive_subkey(generate_dek(), INFO_IK)
    data = b'{"text":"hello"}'
    mac = compute_hmac(ik, data)
    assert verify_hmac(ik, data, mac) is True
    require_hmac(ik, data, mac)

    assert verify_hmac(ik, b'{"text":"tampered"}', mac) is False
    assert verify_hmac(generate_dek(), data, mac) is False
    assert verify_hmac(ik, data, bytes([mac[0] ^ 0xFF]) + mac[1:]) is False
    with pytest.raises(MemoryIntegrityError):
        require_hmac(ik, b"tampered", mac)


def test_nonce_uniqueness_10000_generations() -> None:
    nonces = {generate_nonce() for _ in range(10_000)}
    assert len(nonces) == 10_000
    assert all(len(n) == NONCE_SIZE_BYTES for n in nonces)


def test_key_manager_initialize_unlock_and_no_raw_dek_exposed(tmp_path: Path) -> None:
    env_path = tmp_path / "key.envelope"
    mgr = KeyManager(env_path, protector=_FakeDPAPIProtector())
    assert not mgr.is_unlocked
    with pytest.raises(MemoryKeyError):
        _ = mgr.active_key_version

    assert mgr.initialize_new() == 1
    assert mgr.is_unlocked
    assert env_path.exists()
    # Public API must not expose raw DEK
    assert not hasattr(mgr, "dek")
    assert not hasattr(mgr, "get_dek")

    aad_c = b"mem|v1|kv1|m1|long_term|private"
    aad_v = b"vec|v1|kv1|m1|hashed_ngram_v1|256"
    ct_c = mgr.encrypt_content(b"secret note", aad_c)
    ct_v = mgr.encrypt_vector(b"vec-bytes", aad_v)
    mac = mgr.compute_integrity_mac(b"secret note")

    # Cross-domain subkey separation: content ciphertext must NOT decrypt with vector key
    with pytest.raises(MemoryDecryptionError):
        mgr.decrypt_vector(ct_c.nonce, ct_c.ciphertext, aad_c)

    mgr.lock()
    assert not mgr.is_unlocked

    mgr2 = KeyManager(env_path, protector=_FakeDPAPIProtector())
    assert mgr2.unlock() == 1
    assert mgr2.decrypt_content(ct_c.nonce, ct_c.ciphertext, aad_c) == b"secret note"
    assert mgr2.decrypt_vector(ct_v.nonce, ct_v.ciphertext, aad_v) == b"vec-bytes"
    assert mgr2.verify_integrity_mac(b"secret note", mac) is True


def test_key_manager_never_silently_regenerates_over_existing_state(tmp_path: Path) -> None:
    env_path = tmp_path / "key.envelope"
    db_path = tmp_path / "memory.sqlite"
    db_path.write_bytes(b"existing-sqlite-bytes")

    # Existing DB without envelope must fail closed
    mgr_db = KeyManager(
        env_path,
        protector=_FakeDPAPIProtector(),
        existing_db_paths=(db_path,),
    )
    with pytest.raises(MemoryKeyError, match="Existing memory database"):
        mgr_db.initialize_new()
    assert not env_path.exists()

    # Existing envelope must never be overwritten by initialize_new
    env_path.write_text('{"corrupt": true}', encoding="utf-8")
    mgr_corrupt = KeyManager(env_path, protector=_FakeDPAPIProtector())
    with pytest.raises(MemoryKeyError, match="already exists"):
        mgr_corrupt.initialize_new()
    with pytest.raises(MemoryKeyError):
        mgr_corrupt.unlock()


def test_key_manager_corrupt_missing_and_dpapi_failures(tmp_path: Path) -> None:
    env_path = tmp_path / "key.envelope"
    mgr_missing = KeyManager(env_path, protector=_FakeDPAPIProtector())
    with pytest.raises(MemoryKeyError, match="missing"):
        mgr_missing.unlock()

    env_path.write_text("{not-json", encoding="utf-8")
    with pytest.raises(MemoryKeyError, match="corrupted"):
        mgr_missing.unlock()

    env_path.write_text(json.dumps({"format_version": 99}), encoding="utf-8")
    with pytest.raises(MemoryKeyError, match="format"):
        mgr_missing.unlock()

    # DPAPI protect failure must not leave envelope on disk
    clean_env = tmp_path / "clean.envelope"
    mgr_fail = KeyManager(clean_env, protector=_FakeDPAPIProtector(fail_protect=True))
    with pytest.raises(MemoryDPAPIError):
        mgr_fail.initialize_new()
    assert not clean_env.exists()

    # DPAPI unprotect failure must fail closed
    mgr_ok = KeyManager(clean_env, protector=_FakeDPAPIProtector())
    mgr_ok.initialize_new()
    mgr_bad_unwrap = KeyManager(clean_env, protector=_FakeDPAPIProtector(fail_unprotect=True))
    with pytest.raises(MemoryDPAPIError):
        mgr_bad_unwrap.unlock()


def test_key_manager_atomic_write_failure_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args, **kwargs) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("sam.memory.crypto.atomic_write_json", boom)
    env_path = tmp_path / "fail.envelope"
    mgr = KeyManager(env_path, protector=_FakeDPAPIProtector())
    with pytest.raises(MemoryKeyError, match="atomically"):
        mgr.initialize_new()
    assert not env_path.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI integration test")
def test_windows_dpapi_real_integration(tmp_path: Path) -> None:
    protector = WindowsDPAPIProtector()
    dek = generate_dek()
    wrapped = protector.protect(dek)
    assert wrapped != dek
    assert protector.unprotect(wrapped) == dek

    with pytest.raises(MemoryDPAPIError):
        protector.unprotect(b"not-a-valid-dpapi-blob")

    env_path = tmp_path / "real_dpapi.envelope"
    mgr = KeyManager(env_path)
    assert mgr.initialize_new() == 1
    assert env_path.exists()
    mgr.lock()
    mgr2 = KeyManager(env_path)
    assert mgr2.unlock() == 1


def test_dpapi_non_windows_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sam.memory.crypto.sys.platform", "linux")
    with pytest.raises(MemoryDPAPIError, match="only supported on Windows"):
        WindowsDPAPIProtector()


def test_no_sensitive_material_in_logs_and_errors(tmp_path: Path) -> None:
    env_path = tmp_path / "logtest.envelope"
    mgr = KeyManager(env_path, protector=_FakeDPAPIProtector())
    mgr.initialize_new()
    secret_text = b"TOP_SECRET_MEMORY_PHRASE_XYZ987"
    aad = b"mem|v1|kv1|log1|long_term|private"
    enc = mgr.encrypt_content(secret_text, aad)

    log_file = tmp_path / "sam.log"
    logger, _ = configure_logging(log_file, logger_name="sam.test.crypto_log")
    try:
        try:
            mgr.decrypt_content(enc.nonce, enc.ciphertext, b"wrong-aad")
        except MemoryError as exc:
            logger.error("Crypto failure: %s", exc)
    finally:
        close_logging(logger)

    content = log_file.read_text(encoding="utf-8")
    assert "TOP_SECRET_MEMORY_PHRASE_XYZ987" not in content
    assert len(generate_dek()) == KEY_SIZE_BYTES


def test_backup_manifest_key_domain_separation() -> None:
    dek = generate_dek()
    keys = derive_memory_keys(dek)
    bik = derive_backup_manifest_key(dek)
    assert len(bik) == KEY_SIZE_BYTES
    assert bik == derive_subkey(dek, INFO_BIK)
    assert bik not in {keys.cek, keys.vek, keys.ik}


def test_key_manager_multiversion_stage_promote_finalize_lifecycle(tmp_path: Path) -> None:
    env_path = tmp_path / "key.envelope"
    mgr = KeyManager(env_path, protector=_FakeDPAPIProtector())
    assert mgr.initialize_new() == 1
    assert mgr.available_key_versions == (1,)

    aad_v1 = b"mem|v1|kv1|m1|long_term|private"
    enc_v1 = mgr.encrypt_content_with_version(b"payload-v1", aad_v1, 1)
    vec_v1 = mgr.encrypt_vector_with_version(b"vec-v1", b"vec|v1|kv1|m1|m|64", 1)
    mac_v1 = mgr.compute_integrity_mac_with_version(b"payload-v1", 1)

    # Stage v2 without activating it.
    assert mgr.stage_next_dek() == 2
    assert mgr.active_key_version == 1
    assert mgr.available_key_versions == (1, 2)

    aad_v2 = b"mem|v1|kv2|m1|long_term|private"
    enc_v2 = mgr.encrypt_content_with_version(b"payload-v2", aad_v2, 2)
    vec_v2 = mgr.encrypt_vector_with_version(b"vec-v2", b"vec|v1|kv2|m1|m|64", 2)
    mac_v2 = mgr.compute_integrity_mac_with_version(b"payload-v2", 2)

    # Simulated restart must reload BOTH v1 and v2 while keeping active=1.
    mgr.lock()
    assert mgr.available_key_versions == ()
    reloaded = KeyManager(env_path, protector=_FakeDPAPIProtector())
    assert reloaded.unlock() == 1
    assert reloaded.available_key_versions == (1, 2)
    assert reloaded.decrypt_content_with_version(enc_v1.nonce, enc_v1.ciphertext, aad_v1, 1) == (
        b"payload-v1"
    )
    assert reloaded.decrypt_content_with_version(enc_v2.nonce, enc_v2.ciphertext, aad_v2, 2) == (
        b"payload-v2"
    )
    assert reloaded.decrypt_vector_with_version(
        vec_v1.nonce, vec_v1.ciphertext, b"vec|v1|kv1|m1|m|64", 1
    ) == b"vec-v1"
    assert reloaded.decrypt_vector_with_version(
        vec_v2.nonce, vec_v2.ciphertext, b"vec|v1|kv2|m1|m|64", 2
    ) == b"vec-v2"
    assert reloaded.verify_integrity_mac_with_version(b"payload-v1", mac_v1, 1) is True
    assert reloaded.verify_integrity_mac_with_version(b"payload-v2", mac_v2, 2) is True
    assert reloaded.verify_integrity_mac_with_version(b"payload-v1", mac_v1, 2) is False

    # Promote v2: retiring v1 must STILL remain available until finalized!
    with pytest.raises(MemoryKeyError):
        reloaded.promote_key_version(99)
    reloaded.promote_key_version(2)
    assert reloaded.active_key_version == 2
    assert reloaded.available_key_versions == (1, 2)
    assert reloaded.decrypt_content_with_version(enc_v1.nonce, enc_v1.ciphertext, aad_v1, 1) == (
        b"payload-v1"
    )

    # Cannot finalize on non-active key version.
    with pytest.raises(MemoryKeyError):
        reloaded.finalize_key_version(1)

    # Finalize on active v2 drops v1 cleanly and idempotently.
    dropped = reloaded.finalize_key_version(2)
    assert dropped == (1,)
    assert reloaded.available_key_versions == (2,)
    assert reloaded.finalize_key_version(2) == ()

    # After restart, only v2 remains and v1 is gone.
    reloaded2 = KeyManager(env_path, protector=_FakeDPAPIProtector())
    assert reloaded2.unlock() == 2
    assert reloaded2.available_key_versions == (2,)
    with pytest.raises(MemoryKeyError):
        reloaded2.decrypt_content_with_version(enc_v1.nonce, enc_v1.ciphertext, aad_v1, 1)


def test_multiversion_unlock_fails_closed_on_corrupt_staged_or_noncanonical_dek(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "mv.envelope"
    mgr = KeyManager(env_path, protector=_FakeDPAPIProtector())
    mgr.initialize_new()
    mgr.stage_next_dek()

    # Corrupt staged (non-active) DEK entry -> unlock must fail closed!
    data = json.loads(env_path.read_text(encoding="utf-8"))
    data["deks"]["2"] = "!!!not-base64!!!"
    env_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(MemoryKeyError, match="encoding"):
        KeyManager(env_path, protector=_FakeDPAPIProtector()).unlock()

    # Non-canonical version key ("02") must fail closed.
    data["deks"] = {"1": data["deks"]["1"], "02": data["deks"]["1"]}
    env_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(MemoryKeyError, match="Non-canonical"):
        KeyManager(env_path, protector=_FakeDPAPIProtector()).unlock()


def test_multiversion_atomic_write_failure_preserves_memory_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = tmp_path / "atomic_mv.envelope"
    mgr = KeyManager(env_path, protector=_FakeDPAPIProtector())
    mgr.initialize_new()

    def _boom(*args: object, **kwargs: object) -> None:
        raise OSError("simulated disk full")

    monkeypatch.setattr("sam.memory.crypto.atomic_write_json", _boom)
    with pytest.raises(MemoryKeyError, match="atomically"):
        mgr.stage_next_dek()
    assert mgr.available_key_versions == (1,)
    assert mgr.active_key_version == 1

    monkeypatch.undo()
    assert mgr.stage_next_dek() == 2

    monkeypatch.setattr("sam.memory.crypto.atomic_write_json", _boom)
    with pytest.raises(MemoryKeyError, match="atomically"):
        mgr.promote_key_version(2)
    assert mgr.active_key_version == 1

    monkeypatch.undo()
    mgr.promote_key_version(2)

    monkeypatch.setattr("sam.memory.crypto.atomic_write_json", _boom)
    with pytest.raises(MemoryKeyError, match="atomically"):
        mgr.finalize_key_version(2)
    assert mgr.available_key_versions == (1, 2)
