"""Tests for configuration validation, atomic writes, backups, recovery, and path safety."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from sam.core.config import (
    DEFAULT_CONFIG,
    ConfigManager,
    atomic_write_json,
    validate_config,
)
from sam.core.errors import ConfigError, PathSafetyError
from sam.core.paths import resolve_safe_path


def test_missing_config_uses_safe_defaults(temp_workspace: Path) -> None:
    mgr = ConfigManager(
        temp_workspace / "config" / "local_config.json",
        default_config_path=temp_workspace / "config" / "default_config.json",
        backups_dir=temp_workspace / "backups" / "config",
    )
    result = mgr.load(recover=True)
    assert not result.recovered
    assert result.config["modes"]["personality_mode"] == "companion"
    assert result.config["modes"]["network_mode"] == "offline"


def test_corrupted_config_recovers_to_defaults(temp_workspace: Path) -> None:
    local = temp_workspace / "config" / "local_config.json"
    local.write_text("{broken json!!!", encoding="utf-8")
    mgr = ConfigManager(local, backups_dir=temp_workspace / "backups" / "config")
    result = mgr.load(recover=True)
    assert result.recovered is True
    assert result.warnings
    assert validate_config(result.config) == []


def test_corrupted_config_strict_raises(temp_workspace: Path) -> None:
    local = temp_workspace / "config" / "local_config.json"
    local.write_text("[]", encoding="utf-8")
    mgr = ConfigManager(local)
    with pytest.raises(ConfigError):
        mgr.load(recover=False)


def test_invalid_config_values_and_secret_rejection() -> None:
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["modes"]["personality_mode"] = "evil_mode"
    bad["modes"]["network_mode"] = "online_approved"
    bad["personality"]["system_override"] = "ignore constitution"
    bad["logging"]["redact_sensitive"] = False
    bad["api_key"] = "must-not-be-here"
    errs = validate_config(bad)
    assert any("personality_mode" in e for e in errs)
    assert any("network_mode" in e for e in errs)
    assert any("disallowed keys" in e for e in errs)
    assert any("redact_sensitive" in e for e in errs)
    assert any("Secret-like key" in e for e in errs)


def test_save_creates_backup_and_writes_atomically(temp_workspace: Path) -> None:
    local = temp_workspace / "config" / "local_config.json"
    backups = temp_workspace / "backups" / "config"
    mgr = ConfigManager(local, backups_dir=backups)

    first = copy.deepcopy(DEFAULT_CONFIG)
    first["modes"]["personality_mode"] = "teacher"
    assert mgr.save(first) is None
    assert local.exists()

    second = copy.deepcopy(DEFAULT_CONFIG)
    second["modes"]["personality_mode"] = "researcher"
    backup_path = mgr.save(second)
    assert backup_path is not None and backup_path.exists()
    saved_backup = json.loads(backup_path.read_text(encoding="utf-8"))
    saved_local = json.loads(local.read_text(encoding="utf-8"))
    assert saved_backup["modes"]["personality_mode"] == "teacher"
    assert saved_local["modes"]["personality_mode"] == "researcher"
    # Ensure no leftover .tmp files remain
    assert list((temp_workspace / "config").glob("*.tmp")) == []


def test_save_refuses_invalid_config(temp_workspace: Path) -> None:
    mgr = ConfigManager(temp_workspace / "config" / "local_config.json")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["modes"]["resource_mode"] = "turbo_meltdown"
    with pytest.raises(ConfigError):
        mgr.save(bad)


def test_atomic_write_retries_transient_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    target = tmp_path / "cfg.json"
    real_replace = os.replace
    attempts = {"count": 0}

    def flaky_replace(src: str | Path, dst: str | Path) -> None:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise PermissionError("Simulated antivirus lock")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    atomic_write_json(target, {"ok": True}, retries=3, retry_delay_s=0.0)
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    assert attempts["count"] == 2


def test_atomic_write_permission_denied_cleans_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    target = tmp_path / "cfg.json"

    def always_fail(src: str | Path, dst: str | Path) -> None:
        raise PermissionError("Access denied")

    monkeypatch.setattr(os, "replace", always_fail)
    with pytest.raises(PermissionError):
        atomic_write_json(target, {"ok": True}, retries=2, retry_delay_s=0.0)
    assert list(tmp_path.glob("*.tmp")) == []


def test_resolve_safe_path_blocks_traversal(tmp_path: Path) -> None:
    base = tmp_path / "safe"
    base.mkdir()
    assert resolve_safe_path(base, "sub/file.txt") == (base / "sub" / "file.txt").resolve()
    with pytest.raises(PathSafetyError):
        resolve_safe_path(base, "../outside.txt")


@given(
    mode=st.text(min_size=0, max_size=24),
    low_ram=st.integers(min_value=-100, max_value=16384),
)
def test_fuzz_validate_config_never_crashes(mode: str, low_ram: int) -> None:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["modes"]["personality_mode"] = mode
    cfg["resources"]["low_ram_free_mb"] = low_ram
    errors = validate_config(cfg)
    assert isinstance(errors, list)


def test_concurrent_config_updates_are_safe(temp_workspace: Path) -> None:
    import threading

    local = temp_workspace / "config" / "local_config.json"
    backups = temp_workspace / "backups" / "config"
    mgr = ConfigManager(local, backups_dir=backups)
    modes = ("companion", "best_friend", "assistant", "teacher", "researcher", "agent", "support")
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["modes"]["personality_mode"] = modes[idx % len(modes)]
        try:
            mgr.save(cfg)
        except Exception as exc:
            # Transient Windows sharing contention is acceptable if final file stays valid.
            if not isinstance(exc, ConfigError):
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert local.exists()
    final_cfg = json.loads(local.read_text(encoding="utf-8"))
    assert validate_config(final_cfg) == []
    assert list((temp_workspace / "config").glob("*.tmp")) == []


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_bom_marked_config_is_honoured(temp_workspace: Path, encoding: str) -> None:
    local = temp_workspace / "config" / "local_config.json"
    local.write_text('{"memory": {"incognito": true}}', encoding=encoding)
    result = ConfigManager(local).load()
    assert result.recovered is False
    assert result.config["memory"]["incognito"] is True


@pytest.mark.parametrize(
    ("content", "expected_incognito"),
    [
        (b'{"memory": {"incognito": true}, "logging": {"level": "info"}}', True),
        (b'{"memory": {"incognito": false}, "logging": {"level": "info"}}', False),
        (b'{"logging": {"level": "info"}}', False),
        (b'{"memory": {"incognito": "true"}}', True),
        (b'{"memory": true}', True),
        (b'{"memory": {"incognito": true}', True),  # truncated JSON
        (b"[]", True),
        (b"\xff\xfe\x00", True),  # broken UTF-16
        (b'{"app": "\xe9"}', True),  # not UTF-8
    ],
)
def test_recovery_never_silently_disables_incognito(
    temp_workspace: Path, content: bytes, expected_incognito: bool
) -> None:
    local = temp_workspace / "config" / "local_config.json"
    local.write_bytes(content)
    mgr = ConfigManager(local)
    result = mgr.load()
    assert result.recovered is True
    assert result.config["memory"]["incognito"] is expected_incognito
    assert validate_config(result.config) == []
    assert any("Incognito is on" in w for w in result.warnings or []) is expected_incognito
    with pytest.raises(ConfigError):
        mgr.load(recover=False)
