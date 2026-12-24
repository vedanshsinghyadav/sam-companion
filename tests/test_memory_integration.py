"""Integration tests for SAM V3 M7a (SamApp, config, status, export, VectorIndex.is_open)."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG, validate_config
from sam.memory.backup import RESTORE_STAGING_DIRNAME
from sam.memory.crypto import KeyManager
from sam.memory.embeddings import HashedNgramEmbedder
from sam.memory.errors import (
    MemoryConsentError,
    MemoryKeyError,
    MemoryValidationError,
)
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    MemoryManager,
)
from sam.memory.models import MemoryPayload
from sam.memory.vector_index import VectorIndex
from sam.memory.wipe import WIPE_JOURNAL_FILENAME


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"I:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"I:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


def _make_manager(
    base: Path,
    *,
    allow_init: bool = True,
    allow_short_term_persistence: bool = True,
    incognito: bool = False,
    dim: int = 64,
) -> MemoryManager:
    km = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    return MemoryManager(
        base,
        key_manager=km,
        embedder=HashedNgramEmbedder(dim=dim),
        allow_init=allow_init,
        allow_short_term_persistence=allow_short_term_persistence,
        incognito=incognito,
        vector_dim=dim,
    )


def test_vector_index_is_open_lifecycle(tmp_path: Path) -> None:
    km = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    km.initialize_new()
    idx = VectorIndex(tmp_path / "v.sqlite", km, dim=64)
    assert idx.is_open is False
    idx.open()
    assert idx.is_open is True
    idx.close()
    assert idx.is_open is False


def test_export_memories_safeguards_and_filtering(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    base = tmp_path / "live_exp"
    out_file = tmp_path / "exports" / "mem_export.json"
    sentinel = "EXPORT_PLAINTEXT_SENTINEL_555"

    # Incognito blocks export.
    incog = _make_manager(tmp_path / "incog_exp", incognito=True)
    with pytest.raises(MemoryConsentError):
        incog.export_memories(out_file, confirm_plaintext=True)

    with caplog.at_level(logging.INFO, logger="sam.memory.manager"), _make_manager(base) as mgr:
        active = mgr.create(
            MemoryPayload(text=f"active record {sentinel}", tags=("work",)),
            tier="long_term",
            user_approved=True,
        ).record
        pending = mgr.create(MemoryPayload(text="pending delete secret")).record
        mgr._db.mark_pending_delete(pending.memory_id)

        # Requires explicit confirm_plaintext=True.
        with pytest.raises(MemoryConsentError):
            mgr.export_memories(out_file, confirm_plaintext=False)
        assert not out_file.exists()

        # Directory target rejected.
        with pytest.raises(MemoryValidationError, match="directory"):
            mgr.export_memories(tmp_path, confirm_plaintext=True)

        # Valid export succeeds and excludes pending_delete & crypto internals.
        res = mgr.export_memories(out_file, confirm_plaintext=True)
        assert res["ok"] is True
        assert res["record_count"] == 1
        data = json.loads(out_file.read_text(encoding="utf-8"))
        assert data["record_count"] == 1
        exported = data["memories"][0]
        assert exported["memory_id"] == active.memory_id
        assert sentinel in exported["text"]
        assert "payload_hmac" not in exported
        assert "key_version" not in exported
        assert "pending delete secret" not in out_file.read_text(encoding="utf-8")
        assert sentinel not in caplog.text

        # Existing file refused without overwrite=True.
        with pytest.raises(MemoryValidationError, match="already exists"):
            mgr.export_memories(out_file, confirm_plaintext=True, overwrite=False)

        # Allowed with explicit overwrite=True.
        res2 = mgr.export_memories(out_file, confirm_plaintext=True, overwrite=True)
        assert res2["ok"] is True

        # Windows NTFS junction destination refused without touching external target.
        if sys.platform == "win32":
            cmd_exe = shutil.which("cmd")
            outside = tmp_path / "ext_target"
            outside.mkdir()
            junc = tmp_path / "junc_export"
            if cmd_exe:
                p = subprocess.run(  # noqa: S603
                    [cmd_exe, "/c", "mklink", "/J", str(junc), str(outside)],
                    capture_output=True,
                    check=False,
                    shell=False,
                )
                if p.returncode == 0:
                    try:
                        with pytest.raises(MemoryValidationError, match="reparse point"):
                            mgr.export_memories(
                                junc / "out.json",
                                confirm_plaintext=True,
                                overwrite=True,
                            )
                        assert not (outside / "out.json").exists()
                    finally:
                        subprocess.run(  # noqa: S603
                            [cmd_exe, "/c", "rmdir", str(junc)],
                            capture_output=True,
                            check=False,
                            shell=False,
                        )


def test_inspect_status_truthful_separation_and_no_mutation(tmp_path: Path) -> None:
    uninit_dir = tmp_path / "uninit"
    mgr_u = _make_manager(uninit_dir, allow_init=False)
    st_u = mgr_u.inspect_status(verify=False)
    assert not uninit_dir.exists()
    assert st_u["filesystem"]["base_dir_exists"] is False
    assert st_u["key_envelope"]["present"] is False
    assert st_u["verification"]["status"] == "not_checked"
    assert st_u["verification"]["integrity"] == "unknown"
    assert st_u["verification"]["decryption"] == "unknown"

    st_uv = mgr_u.inspect_status(verify=True)
    assert st_uv["verification"]["status"] == "uninitialized_or_incomplete"
    assert not uninit_dir.exists()

    base = tmp_path / "init_status"
    with _make_manager(base) as mgr:
        mgr.create(MemoryPayload(text="status check record"))
        st_no = mgr.inspect_status(verify=False)
        assert st_no["key_envelope"]["present"] is True
        assert st_no["verification"]["status"] == "not_checked"
        assert st_no["verification"]["integrity"] == "unknown"

        st_yes = mgr.inspect_status(verify=True)
        assert st_yes["verification"]["status"] == "verified"
        assert st_yes["verification"]["integrity"] == "ok"
        assert st_yes["verification"]["decryption"] == "ok"
        assert st_yes["verification"]["consistency_ok"] is True
        assert st_yes["verification"]["active_record_count"] == 1

    # Interrupted restore + wipe artifacts reported without modifying them.
    (base / WIPE_JOURNAL_FILENAME).write_text("{}", encoding="utf-8")
    (base / RESTORE_STAGING_DIRNAME).mkdir()
    st_int = _make_manager(base, allow_init=False).inspect_status(verify=True)
    assert st_int["ok"] is False
    assert st_int["recovery_artifacts"]["interrupted_wipe"] is True
    assert RESTORE_STAGING_DIRNAME in st_int["recovery_artifacts"]["interrupted_restore_artifacts"]
    assert st_int["verification"]["status"] == "blocked_recovery_required"
    assert (base / WIPE_JOURNAL_FILENAME).exists()


def test_memory_config_validation_and_v1_v2_compatibility() -> None:
    assert validate_config(DEFAULT_CONFIG) == []
    assert DEFAULT_CONFIG["memory"]["required"] is False
    assert DEFAULT_CONFIG["memory"]["incognito"] is False
    assert DEFAULT_CONFIG["memory"]["allow_short_term_persistence"] is False
    assert DEFAULT_CONFIG["memory"]["vector_dim"] == 256
    assert DEFAULT_CONFIG["memory"]["backup_retention"] == 5

    # Legacy V1/V2 config without `memory` section must remain completely valid.
    legacy = json.loads(json.dumps(DEFAULT_CONFIG))
    legacy.pop("memory")
    legacy["modules"].pop("memory")
    assert validate_config(legacy) == []

    # Invalid memory settings rejected.
    bad = json.loads(json.dumps(DEFAULT_CONFIG))
    bad["memory"]["vector_dim"] = 4
    bad["memory"]["backup_retention"] = 0
    bad["memory"]["incognito"] = "yes"
    errs = validate_config(bad)
    assert len(errs) == 3


def test_sam_app_lazy_memory_integration_fault_isolation_and_threads(tmp_path: Path) -> None:
    threads_before = threading.enumerate()
    app = SamApp(root=tmp_path)
    health = app.start()
    try:
        assert health["ok"] is True
        assert "memory" in health["modules"]
        assert health["modules"]["memory"]["ok"] is True
        assert health["modules"]["memory"]["details"]["initialized"] is False
        assert app.memory_manager is not None
        assert app.memory_manager.is_open is False
        # Zero files created under data/memory/ on lazy startup.
        assert not (tmp_path / "data" / "memory").exists()
        assert threading.enumerate() == threads_before
    finally:
        app.shutdown()

    # Interrupted wipe in data/memory/ degrades memory module ONLY; rest of SAM stays healthy!
    mem_dir = tmp_path / "data" / "memory"
    mem_dir.mkdir(parents=True)
    (mem_dir / WIPE_JOURNAL_FILENAME).write_text("{}", encoding="utf-8")

    app2 = SamApp(root=tmp_path)
    health2 = app2.start()
    try:
        assert health2["modules"]["memory"]["ok"] is False
        assert health2["modules"]["memory"]["details"]["recovery_required"] is True
        assert health2["modules"]["personality"]["ok"] is True
        assert health2["modules"]["resources"]["ok"] is True
        assert health2["modules"]["diagnostics"]["ok"] is True
    finally:
        app2.shutdown()


def test_sam_app_loads_legacy_v2_config_without_memory_section(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    legacy = json.loads(json.dumps(DEFAULT_CONFIG))
    legacy.pop("memory")
    legacy["modules"].pop("memory")
    (cfg_dir / "local_config.json").write_text(json.dumps(legacy), encoding="utf-8")

    app = SamApp(root=tmp_path)
    health = app.start()
    try:
        assert health["ok"] is True
        assert app.memory_manager is not None
        assert app.memory_manager.is_open is False
        assert not (tmp_path / "data" / "memory").exists()
    finally:
        app.shutdown()
