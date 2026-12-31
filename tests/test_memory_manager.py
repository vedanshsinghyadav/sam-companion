"""Comprehensive tests for SAM V3 M5 MemoryManager, locking, and recovery."""

from __future__ import annotations

import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from sam.memory.crypto import KeyManager
from sam.memory.embeddings import HashedNgramEmbedder
from sam.memory.errors import (
    MemoryBusyError,
    MemoryConsentError,
    MemoryDatabaseError,
    MemoryKeyError,
    MemoryNotFoundError,
)
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    LOCK_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    AdvisoryFileLock,
    MemoryManager,
)
from sam.memory.models import MemoryPayload


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"M:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"M:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


def _make_manager(
    base_dir: Path,
    *,
    allow_init: bool = True,
    allow_short_term_persistence: bool = True,
    incognito: bool = False,
    dim: int = 64,
    lock_timeout_s: float = 2.0,
) -> MemoryManager:
    km = KeyManager(
        base_dir / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base_dir / PRIMARY_DB_FILENAME, base_dir / VECTOR_DB_FILENAME),
    )
    return MemoryManager(
        base_dir,
        key_manager=km,
        embedder=HashedNgramEmbedder(dim=dim),
        incognito=incognito,
        allow_init=allow_init,
        allow_short_term_persistence=allow_short_term_persistence,
        lock_timeout_s=lock_timeout_s,
        vector_dim=dim,
    )


def test_lazy_init_and_crud_roundtrip(tmp_path: Path) -> None:
    store_dir = tmp_path / "mem"
    mgr = _make_manager(store_dir)
    # Constructing MemoryManager must not touch disk or create directories.
    assert not store_dir.exists()
    assert mgr.is_open is False

    with mgr:
        assert mgr.is_open is True
        created = mgr.create(
            MemoryPayload(text="Mera naam Aarav hai", category="profile", tags=("hindi",)),
            tier="long_term",
            user_approved=True,
        )
        assert created.index_status == "indexed"
        assert created.recovery_hint is None
        mid = created.record.memory_id

        fetched = mgr.get(mid)
        assert fetched.payload.text == "Mera naam Aarav hai"
        assert len(mgr.list_active(tier="long_term")) == 1

        updated = mgr.update(mid, MemoryPayload(text="Mera naam Aarav Verma hai"))
        assert updated.index_status == "indexed"
        assert mgr.get(mid).payload.text == "Mera naam Aarav Verma hai"

        cons = mgr.verify_consistency()
        assert cons["ok"] is True
        assert cons["orphan_vector_count"] == 0
        assert cons["stale_vector_count"] == 0
        assert cons["missing_vector_count"] == 0
        assert cons["corrupt_vector_count"] == 0

        deleted = mgr.delete(mid)
        assert deleted.status == "deleted"
        assert deleted.vector_deleted is True
        assert deleted.primary_deleted is True
        with pytest.raises(MemoryNotFoundError):
            mgr.get(mid)
        assert mgr.delete(mid).status == "not_found"


def test_consent_defaults_and_incognito_zero_persistence(tmp_path: Path) -> None:
    incog_dir = tmp_path / "incognito_store"
    incog = _make_manager(incog_dir, incognito=True)
    with pytest.raises(MemoryConsentError):
        incog.open()
    with pytest.raises(MemoryConsentError):
        incog.create(MemoryPayload(text="no write"), tier="long_term", user_approved=True)
    with pytest.raises(MemoryConsentError):
        incog.search("no write")
    with pytest.raises(MemoryConsentError):
        incog.reconcile()
    with pytest.raises(MemoryConsentError):
        incog.rebuild_index()
    with pytest.raises(MemoryConsentError):
        incog.verify_consistency()
    incog.close()
    assert not incog_dir.exists()

    # Default allow_short_term_persistence must be False (fail closed).
    consent_dir = tmp_path / "consent_store"
    strict_mgr = _make_manager(consent_dir, allow_short_term_persistence=False)
    with strict_mgr:
        with pytest.raises(MemoryConsentError):
            strict_mgr.create(MemoryPayload(text="silent chat"), tier="short_term")
        with pytest.raises(MemoryConsentError):
            strict_mgr.create(MemoryPayload(text="unapproved"), tier="long_term")
        # Explicit per-call approval works.
        res = strict_mgr.create(
            MemoryPayload(text="approved short note"),
            tier="short_term",
            user_approved=True,
        )
        assert res.index_status == "indexed"
        assert len(strict_mgr.list_active()) == 1


def test_partial_create_and_update_return_degraded_and_reconcile_repairs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_dir = tmp_path / "degraded"
    with _make_manager(store_dir) as mgr:
        def _fail_upsert(*args: object, **kwargs: object) -> None:
            raise MemoryDatabaseError("simulated index write failure")

        monkeypatch.setattr(mgr._vectors, "upsert", _fail_upsert)
        res = mgr.create(
            MemoryPayload(text="important note saved during index outage"),
            tier="long_term",
            user_approved=True,
        )
        assert res.index_status == "degraded"
        assert res.recovery_hint is not None
        mid = res.record.memory_id

        # Authoritative primary DB still has the record.
        assert mgr.get(mid).payload.text == "important note saved during index outage"
        assert mgr.verify_consistency()["missing_vector_count"] == 1

        # Restore vector upsert and reconcile.
        monkeypatch.undo()
        report = mgr.reconcile()
        assert report.missing_reindexed == 1
        assert mgr.verify_consistency()["ok"] is True

        # Partial update failure: old vector becomes stale (HMAC mismatch), never trusted.
        monkeypatch.setattr(mgr._vectors, "upsert", _fail_upsert)
        upd = mgr.update(mid, MemoryPayload(text="fresh updated content"))
        assert upd.index_status == "degraded"
        assert mgr.verify_consistency()["stale_vector_count"] == 1

        monkeypatch.undo()
        report2 = mgr.reconcile()
        assert report2.stale_reindexed == 1
        assert mgr.verify_consistency()["ok"] is True


def test_two_phase_delete_partial_failure_and_restart_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_dir = tmp_path / "restart_del"
    with _make_manager(store_dir) as mgr:
        created = mgr.create(
            MemoryPayload(text="delete me reliably"),
            tier="long_term",
            user_approved=True,
        )
        mid = created.record.memory_id

        # Fail vector deletion: row must remain pending_delete (hidden immediately).
        def _fail_vec_del(_mid: str) -> bool:
            raise MemoryDatabaseError("simulated vector lock error")

        monkeypatch.setattr(mgr._vectors, "delete", _fail_vec_del)
        del_res = mgr.delete(mid)
        assert del_res.status == "partial"
        assert del_res.vector_deleted is False
        assert del_res.primary_deleted is False

        with pytest.raises(MemoryNotFoundError):
            mgr.get(mid)
        assert mgr.list_active() == []
        assert mgr.search("delete me reliably") == []

    # Simulate process restart with fresh MemoryManager instance.
    with _make_manager(store_dir, allow_init=False) as mgr2:
        assert mgr2.verify_consistency()["pending_delete_count"] == 1
        report = mgr2.reconcile()
        assert report.pending_deletes_finished == 1
        assert report.pending_deletes_failed == 0
        assert mgr2.verify_consistency()["ok"] is True

        # Also test failure during primary hard_delete after vector deletion succeeds.
        c2 = mgr2.create(MemoryPayload(text="second phase fail"), tier="short_term")
        mid2 = c2.record.memory_id

        def _fail_hard_del(_mid: str) -> bool:
            raise MemoryDatabaseError("simulated primary delete error")

        monkeypatch.setattr(mgr2._db, "hard_delete", _fail_hard_del)
        res2 = mgr2.delete(mid2)
        assert res2.status == "partial"
        assert res2.vector_deleted is True
        assert res2.primary_deleted is False

    with _make_manager(store_dir, allow_init=False) as mgr3:
        rep3 = mgr3.reconcile()
        assert rep3.pending_deletes_finished == 1
        assert mgr3.verify_consistency()["ok"] is True


def test_orphan_corrupt_expired_and_rebuild_index(tmp_path: Path) -> None:
    store_dir = tmp_path / "repair"
    past = (datetime.now(tz=UTC) - timedelta(hours=3)).isoformat()

    with _make_manager(store_dir) as mgr:
        kept = mgr.create(
            MemoryPayload(text="keep coding project"),
            tier="long_term",
            user_approved=True,
        ).record
        mgr.create(
            MemoryPayload(text="expired short note"),
            tier="short_term",
            expires_at=past,
        )
        # Insert an orphaned vector directly into vector index.
        emb = HashedNgramEmbedder(dim=64)
        mgr._vectors.insert("orphan-99", emb.embed("ghost data"), payload_hmac=b"\x11" * 32)

        # Corrupt ciphertext for the kept vector row.
        conn = sqlite3.connect(str(store_dir / VECTOR_DB_FILENAME))
        conn.execute(
            "UPDATE vectors SET ciphertext_blob = ? WHERE memory_id = ?",
            (b"\x00" * 40, kept.memory_id),
        )
        conn.commit()
        conn.close()

        chk = mgr.verify_consistency()
        assert chk["ok"] is False
        assert chk["orphan_vector_count"] == 1
        assert chk["corrupt_vector_count"] == 1

        report = mgr.reconcile()
        assert report.expired_purged == 1
        assert report.orphans_removed == 1
        assert report.corrupt_vectors_reindexed == 1
        assert mgr.verify_consistency()["ok"] is True

        # Rebuild index restores all active entries cleanly.
        assert mgr.rebuild_index() == 1
        assert mgr.verify_consistency()["ok"] is True


def test_hybrid_search_fallback_and_privacy_hygiene(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    store_dir = tmp_path / "search_priv"
    sentinel = "ULTRA_PRIVATE_SENTINEL_TOKEN_98765"
    with caplog.at_level(logging.DEBUG), _make_manager(store_dir) as mgr:
        mgr.create(
            MemoryPayload(text=f"Python async guide {sentinel}"),
            tier="long_term",
            user_approved=True,
        )
        mgr.create(
            MemoryPayload(text="Weekend coffee plan with friends"),
            tier="short_term",
        )
        res = mgr.search("Python async", top_k=5)
        assert len(res) >= 1
        assert sentinel in res[0].record.payload.text
        assert res[0].source == "hybrid"

        # Simulate vector DB outage -> safe lexical fallback.
        def _boom(*args: object, **kwargs: object) -> list[object]:
            raise MemoryDatabaseError("simulated vector outage")

        monkeypatch.setattr(mgr._vectors, "search", _boom)
        fb = mgr.search("coffee plan", allow_lexical_fallback=True)
        assert len(fb) == 1
        assert fb[0].source == "lexical_fallback"

        with pytest.raises(MemoryDatabaseError):
            mgr.search("coffee plan", allow_lexical_fallback=False)

        assert sentinel not in caplog.text
        assert sentinel not in str(mgr._db.audit_events())


def test_a_lock_file_that_is_still_empty_can_be_waited_for(tmp_path: Path) -> None:
    """Two begin at the same moment: the slower one waits, as with an older file."""
    lock_path = tmp_path / "new.lock"
    first = AdvisoryFileLock(lock_path, timeout_s=1)
    first.acquire()
    assert first._fd is not None
    os.ftruncate(first._fd, 0)
    with pytest.raises(MemoryBusyError):
        AdvisoryFileLock(lock_path, timeout_s=0.1).acquire()
    first.release()
    with AdvisoryFileLock(lock_path, timeout_s=0.5):
        pass


def test_cross_process_advisory_lock_timeout_and_release(tmp_path: Path) -> None:
    lock_path = tmp_path / LOCK_FILENAME
    holder_code = (
        "import sys, time; from pathlib import Path; "
        "from sam.memory.manager import AdvisoryFileLock; "
        "lk = AdvisoryFileLock(Path(sys.argv[1]), timeout_s=2.0); "
        "lk.acquire(); print('LOCKED', flush=True); "
        "time.sleep(1.2); lk.release(); print('RELEASED', flush=True)"
    )
    # Fixed Python executable and static inline lock-holder script for subprocess test.
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", holder_code, str(lock_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready = proc.stdout.readline().strip()
        assert ready == "LOCKED"

        # Second process/caller must fail safely with MemoryBusyError within bounded timeout.
        contender = AdvisoryFileLock(lock_path, timeout_s=0.2)
        t0 = time.monotonic()
        with pytest.raises(MemoryBusyError):
            contender.acquire()
        elapsed = time.monotonic() - t0
        assert 0.15 <= elapsed <= 1.0

        # Lock file must never hold secrets (just a single NUL placeholder byte).
        assert lock_path.stat().st_size == 1
    finally:
        proc.wait(timeout=5)
        assert proc.returncode == 0

    # Once released, lock acquisition succeeds cleanly.
    with AdvisoryFileLock(lock_path, timeout_s=0.5):
        pass


def test_concurrent_manager_operations_stay_consistent(tmp_path: Path) -> None:
    store_dir = tmp_path / "concurrent"
    errors: list[Exception] = []

    with _make_manager(store_dir) as mgr:
        def worker(idx: int) -> None:
            try:
                created = mgr.create(MemoryPayload(text=f"topic note {idx} python"))
                mid = created.record.memory_id
                mgr.update(mid, MemoryPayload(text=f"updated topic {idx} python"))
                _ = mgr.search("python", top_k=5)
                if idx % 2 == 0:
                    del_res = mgr.delete(mid)
                    assert del_res.status == "deleted"
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        assert len(mgr.list_active()) == 4
        assert mgr.verify_consistency()["ok"] is True
