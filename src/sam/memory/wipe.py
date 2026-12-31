"""Crash-safe, consent-gated memory wipe engine (SAM V3 M6 Stage F).

Design invariants:
- Live-only wipe requires exact phrase: `"WIPE SAM MEMORY"`.
- Backup-inclusive wipe requires exact phrase: `"WIPE SAM MEMORY AND BACKUPS"`.
- No boolean flag, shortcut, or env var may bypass exact confirmation.
- Live memory (`base_dir`) and SAM-managed backups (`backups_dir`) are treated
  as distinct ownership domains, both guarded by `fs_safety.py`.
- Only explicitly allowlisted SAM-owned artifacts are ever deleted; unrelated
  user files and root directories are always preserved.
- Durable `wipe_journal.json` (atomic write + restricted ACL) records wipe
  intent before destructive actions. Startup fails closed if any wipe journal
  exists and NEVER silently resumes a destructive wipe.
- NEVER claims normal file deletion guarantees physical SSD/NVMe erasure or
  deletes external user-copied backups.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sam.core.config import atomic_write_json
from sam.memory.backup import (
    BACKUP_KEY_ENVELOPE_FILENAME,
    BACKUP_MANIFEST_FILENAME,
    PREV_RESTORE_PREFIX,
    RESTORE_STAGING_DIRNAME,
    STAGING_PREFIX,
)
from sam.memory.crypto import KeyManager, restrict_envelope_permissions
from sam.memory.database import MemoryDatabase
from sam.memory.errors import MemoryBackupError, MemoryConsentError, MemoryWipeError
from sam.memory.fs_safety import (
    assert_no_reparse_point,
    ensure_safe_child_path,
    is_reparse_point_or_symlink,
    safe_rmtree_validated,
)
from sam.memory.rotation import JOURNAL_FILENAME as ROTATION_JOURNAL_FILENAME
from sam.memory.vector_index import VectorIndex

logger = logging.getLogger("sam.memory.wipe")

WIPE_LIVE_CONFIRMATION_PHRASE = "WIPE SAM MEMORY"
WIPE_ALL_CONFIRMATION_PHRASE = "WIPE SAM MEMORY AND BACKUPS"

WIPE_JOURNAL_FILENAME = "wipe_journal.json"
WIPE_JOURNAL_FORMAT_VERSION = 1

STAGE_INTENT_RECORDED = "INTENT_RECORDED"
STAGE_LIVE_WIPED = "LIVE_WIPED"
STAGE_BACKUPS_WIPED = "BACKUPS_WIPED"

WipeMode = Literal["live_only", "live_and_backups"]
CrashHook = Callable[[str], None]

_BACKUP_ID_RE = re.compile(r"^\d{8}T\d{6}(?:\d{6})?Z-[0-9a-f]{8}$")

# Explicit allowlist of SAM-owned live-memory filenames (excludes .write.lock during op).
_LIVE_MEMORY_FILES: frozenset[str] = frozenset(
    {
        "key.envelope",
        "memory.sqlite",
        "memory.sqlite-wal",
        "memory.sqlite-shm",
        "vector_index.sqlite",
        "vector_index.sqlite-wal",
        "vector_index.sqlite-shm",
        "vector_index.rotating.sqlite",
        "vector_index.rotating.sqlite-wal",
        "vector_index.rotating.sqlite-shm",
        "vector_index.prev.sqlite",
        "vector_index.prev.sqlite-wal",
        "vector_index.prev.sqlite-shm",
        ROTATION_JOURNAL_FILENAME,
    }
)


@dataclass(frozen=True, slots=True)
class WipeResult:
    """Truthful result of a completed wipe operation."""

    mode: WipeMode
    removed_live_files: tuple[str, ...]
    removed_backup_dirs: tuple[str, ...]
    backups_preserved: bool
    external_copies_deleted: bool
    physical_ssd_erasure_guaranteed: bool
    notice: str


def _validate_confirmation(confirmation: object, *, include_backups: bool) -> WipeMode:
    expected = WIPE_ALL_CONFIRMATION_PHRASE if include_backups else WIPE_LIVE_CONFIRMATION_PHRASE
    if not isinstance(confirmation, str) or confirmation != expected:
        raise MemoryConsentError(
            f"Memory wipe requires exact confirmation phrase: '{expected}'."
        )
    return "live_and_backups" if include_backups else "live_only"


def _write_wipe_journal(
    path: Path,
    *,
    mode: WipeMode,
    stage: str,
    removed_live_count: int,
    removed_backup_count: int,
) -> None:
    payload = {
        "format_version": WIPE_JOURNAL_FORMAT_VERSION,
        "mode": mode,
        "stage": stage,
        "removed_live_count": removed_live_count,
        "removed_backup_count": removed_backup_count,
        "updated_at": datetime.now(tz=UTC).isoformat(),
    }
    try:
        atomic_write_json(path, payload)
    except OSError as exc:
        raise MemoryWipeError("Failed to write durable wipe journal atomically.") from exc
    restrict_envelope_permissions(path)


def read_wipe_journal(base_dir: Path) -> dict[str, Any] | None:
    """Read wipe journal metadata if present (returns empty dict if corrupt/unreadable)."""
    j_path = base_dir / WIPE_JOURNAL_FILENAME
    if not j_path.exists():
        return None
    try:
        data = json.loads(j_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        return {}
    return {}


def detect_interrupted_wipe(base_dir: Path) -> bool:
    """Return True if a durable `wipe_journal.json` exists in `base_dir`."""
    if not base_dir.exists() or not base_dir.is_dir():
        return False
    assert_no_reparse_point(base_dir)
    return (base_dir / WIPE_JOURNAL_FILENAME).exists()


def assert_no_interrupted_wipe(base_dir: Path) -> None:
    """Fail closed before unlocking keys or opening DBs if a wipe was interrupted."""
    if detect_interrupted_wipe(base_dir):
        raise MemoryWipeError(
            "Interrupted wipe journal detected; refusing to open memory store. "
            "Explicitly confirm wipe recovery to continue."
        )


def _is_sam_live_artifact(name: str) -> bool:
    return (
        name in _LIVE_MEMORY_FILES
        or name == RESTORE_STAGING_DIRNAME
        or name.startswith(PREV_RESTORE_PREFIX)
    )


def _is_sam_backup_entry(entry: Path) -> bool:
    if not entry.is_dir():
        return False
    if entry.name.startswith(STAGING_PREFIX):
        return True
    if _BACKUP_ID_RE.match(entry.name):
        return True
    return (
        (entry / BACKUP_MANIFEST_FILENAME).is_file()
        and (entry / BACKUP_KEY_ENVELOPE_FILENAME).is_file()
    )


def _validate_domains(base_dir: Path, backups_dir: Path | None, *, include_backups: bool) -> None:
    try:
        assert_no_reparse_point(base_dir)
        if include_backups:
            if backups_dir is None:
                raise MemoryWipeError("backups_dir is required for backup-inclusive wipe.")
            assert_no_reparse_point(backups_dir)
            base_real = base_dir.resolve()
            bk_real = backups_dir.resolve()
            if base_real == bk_real:
                raise MemoryWipeError("backups_dir must be distinct from live memory base_dir.")
            if bk_real.is_relative_to(base_real) or base_real.is_relative_to(bk_real):
                raise MemoryWipeError(
                    "Live memory and backup directories must not overlap."
                )
    except MemoryBackupError as exc:
        raise MemoryWipeError(str(exc)) from exc


def _collect_live_targets(base_dir: Path) -> list[Path]:
    if not base_dir.exists() or not base_dir.is_dir():
        return []
    targets: list[Path] = []
    for entry in sorted(base_dir.iterdir(), key=lambda p: p.name):
        if _is_sam_live_artifact(entry.name):
            targets.append(entry)
    return targets


def _collect_backup_targets(backups_dir: Path) -> list[Path]:
    if not backups_dir.exists() or not backups_dir.is_dir():
        return []
    targets: list[Path] = []
    for entry in sorted(backups_dir.iterdir(), key=lambda p: p.name):
        if _is_sam_backup_entry(entry):
            targets.append(entry)
    return targets


def wipe_memory(
    base_dir: Path,
    *,
    confirmation: str,
    include_backups: bool = False,
    backups_dir: Path | None = None,
    key_manager: KeyManager | None = None,
    db: MemoryDatabase | None = None,
    vectors: VectorIndex | None = None,
    crash_hook: CrashHook | None = None,
) -> WipeResult:
    """Execute consent-gated, crash-safe wipe of SAM live memory (and optionally backups).

    Does NOT guarantee physical SSD/NVMe erasure or deletion of external copies.
    """
    mode = _validate_confirmation(confirmation, include_backups=include_backups)
    _validate_domains(base_dir, backups_dir, include_backups=include_backups)

    if vectors is not None:
        vectors.close()
    if db is not None:
        db.close()
    if key_manager is not None:
        key_manager.lock()

    j_path = base_dir / WIPE_JOURNAL_FILENAME
    removed_live: list[str] = []
    removed_backups: list[str] = []

    if base_dir.exists():
        # Validate every target before writing intent journal or deleting anything.
        live_targets = _collect_live_targets(base_dir)
        for target in live_targets:
            try:
                ensure_safe_child_path(base_dir, target, label="live memory target")
            except MemoryBackupError as exc:
                raise MemoryWipeError(str(exc)) from exc

        backup_targets: list[Path] = []
        if include_backups and backups_dir is not None and backups_dir.exists():
            backup_targets = _collect_backup_targets(backups_dir)
            for b_target in backup_targets:
                try:
                    ensure_safe_child_path(backups_dir, b_target, label="backup target")
                except MemoryBackupError as exc:
                    raise MemoryWipeError(str(exc)) from exc

        # 1. Persist durable wipe intent before any destructive removal.
        _write_wipe_journal(
            j_path,
            mode=mode,
            stage=STAGE_INTENT_RECORDED,
            removed_live_count=0,
            removed_backup_count=0,
        )
        if crash_hook is not None:
            crash_hook(STAGE_INTENT_RECORDED)

        # 2. Remove validated SAM-owned live-memory artifacts only.
        for target in live_targets:
            try:
                resolved = ensure_safe_child_path(base_dir, target, label="live memory target")
                if not resolved.exists():
                    continue
                if is_reparse_point_or_symlink(resolved):
                    raise MemoryWipeError("Refusing to delete symlink or reparse point.")
                if resolved.is_dir():
                    safe_rmtree_validated(base_dir, resolved)
                else:
                    resolved.unlink()
                removed_live.append(target.name)
            except (MemoryBackupError, OSError) as exc:
                raise MemoryWipeError(
                    f"Failed removing live memory artifact '{target.name}'; wipe journal retained."
                ) from exc
            if crash_hook is not None:
                crash_hook(f"DELETED_LIVE:{target.name}")

        _write_wipe_journal(
            j_path,
            mode=mode,
            stage=STAGE_LIVE_WIPED,
            removed_live_count=len(removed_live),
            removed_backup_count=0,
        )
        if crash_hook is not None:
            crash_hook(STAGE_LIVE_WIPED)

        # 3. If requested, remove validated SAM-managed backup snapshots & staging dirs.
        if include_backups and backups_dir is not None:
            for b_target in backup_targets:
                try:
                    safe_rmtree_validated(backups_dir, b_target)
                    removed_backups.append(b_target.name)
                except (MemoryBackupError, OSError) as exc:
                    raise MemoryWipeError(
                        "Failed removing a SAM-managed backup folder; wipe journal retained."
                    ) from exc
                if crash_hook is not None:
                    crash_hook(f"DELETED_BACKUP:{b_target.name}")

            _write_wipe_journal(
                j_path,
                mode=mode,
                stage=STAGE_BACKUPS_WIPED,
                removed_live_count=len(removed_live),
                removed_backup_count=len(removed_backups),
            )
            if crash_hook is not None:
                crash_hook(STAGE_BACKUPS_WIPED)

        # 4. Complete: remove durable wipe journal only after every requested target succeeded.
        if j_path.exists():
            try:
                j_path.unlink()
            except OSError as exc:
                raise MemoryWipeError(
                    "Wipe finished removing targets but journal remains."
                ) from exc

    if include_backups:
        notice = (
            "Live memory and SAM-managed backups deleted. Externally copied backups are NOT "
            "deleted, and normal file deletion does NOT guarantee physical SSD/NVMe erasure."
        )
    else:
        notice = (
            "Live memory deleted. Independent encrypted backups are PRESERVED; recovery "
            "requires a valid backup and its passphrase. Normal file deletion does NOT "
            "guarantee physical SSD/NVMe erasure."
        )

    logger.info(
        "Memory wipe completed (mode=%s, live_removed=%d, backups_removed=%d).",
        mode,
        len(removed_live),
        len(removed_backups),
    )
    return WipeResult(
        mode=mode,
        removed_live_files=tuple(removed_live),
        removed_backup_dirs=tuple(removed_backups),
        backups_preserved=not include_backups,
        external_copies_deleted=False,
        physical_ssd_erasure_guaranteed=False,
        notice=notice,
    )


def update_copies(backups_dir: Path) -> list[Path]:
    """The encrypted copies of the memory that SAM made before updates of the program."""
    folder = backups_dir / "before_update"
    if not folder.is_dir():
        return []
    return sorted(copy for copy in folder.glob("*/memory") if copy.is_dir())


def remove_update_copies(backups_dir: Path) -> int:
    """Remove these copies. They hold the notes and their key, so a wipe must not leave them."""
    copies = update_copies(backups_dir)
    for copy in copies:
        safe_rmtree_validated(backups_dir, copy)
    return len(copies)
