"""Shared canonical path and Windows reparse-point safety guards (SAM V3).

Used by backup, restore, retention pruning, and future Stage F wipe routines.
Prevents symlink attacks, Windows NTFS junctions, reparse points, path aliases,
and directory traversal before any sensitive read, replace, or deletion.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from sam.memory.errors import MemoryBackupError


def is_reparse_point_or_symlink(path: Path) -> bool:
    """Return True if `path` is a symlink, Windows junction, or reparse point."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise MemoryBackupError("Unable to inspect filesystem path attributes safely.") from exc

    if stat.S_ISLNK(st.st_mode):
        return True

    if sys.platform == "win32":
        attrs = int(getattr(st, "st_file_attributes", 0))
        reparse_flag = int(getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
        if attrs & reparse_flag:
            return True

    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            return True

    return False


def assert_no_reparse_point(path: Path, *, check_parents_up_to: Path | None = None) -> None:
    """Fail closed if `path` (or any ancestor up to `check_parents_up_to`) is a link/reparse."""
    current = path
    stop_resolved: Path | None = None
    if check_parents_up_to is not None:
        stop_resolved = Path(os.path.realpath(check_parents_up_to))

    while True:
        if is_reparse_point_or_symlink(current):
            raise MemoryBackupError(
                "Unsafe symlink, junction, or reparse point detected; operation refused."
            )
        if stop_resolved is None:
            return
        try:
            if Path(os.path.realpath(current)) == stop_resolved:
                return
        except OSError:
            return
        parent = current.parent
        if parent == current:
            return
        current = parent


def ensure_safe_child_path(root: Path, target: Path, *, label: str = "target") -> Path:
    """Validate that `target` is strictly inside `root` with zero symlinks/reparse points."""
    assert_no_reparse_point(root)
    assert_no_reparse_point(target, check_parents_up_to=root)

    try:
        resolved_root = Path(os.path.realpath(root))
        resolved_target = Path(os.path.realpath(target))
    except OSError as exc:
        raise MemoryBackupError(f"Unable to resolve canonical {label} path.") from exc

    if resolved_target == resolved_root:
        raise MemoryBackupError(f"Refusing to operate directly on root directory for {label}.")
    if not resolved_target.is_relative_to(resolved_root):
        raise MemoryBackupError(f"Path traversal detected: {label} escapes allowed root.")
    return resolved_target


def safe_rmtree_validated(root: Path, target: Path) -> None:
    """Recursively remove `target` strictly inside `root`, re-checking every entry."""
    resolved_target = ensure_safe_child_path(root, target, label="deletion target")
    if not resolved_target.exists():
        return
    if not resolved_target.is_dir():
        raise MemoryBackupError("Expected directory for validated recursive removal.")

    for dirpath, dirnames, filenames in os.walk(resolved_target, topdown=False, followlinks=False):
        dp = Path(dirpath)
        assert_no_reparse_point(dp, check_parents_up_to=root)
        for fname in filenames:
            fp = dp / fname
            if is_reparse_point_or_symlink(fp):
                raise MemoryBackupError("Refusing to delete symlink or reparse point file.")
            fp.unlink()
        for dname in dirnames:
            sub = dp / dname
            if is_reparse_point_or_symlink(sub):
                raise MemoryBackupError("Refusing to delete symlink or reparse point directory.")
            sub.rmdir()

    # Final TOCTOU re-check immediately before removing target root itself.
    if is_reparse_point_or_symlink(resolved_target):
        raise MemoryBackupError("Refusing to remove symlink or reparse point directory.")
    resolved_target.rmdir()
