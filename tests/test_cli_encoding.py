"""Regression tests: Hindi text must survive piped CLI input and output (audit A-06)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Uses real Windows DPAPI")


def _sam(root: Path, *args: str, stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    return subprocess.run(  # noqa: S603 - fixed interpreter and module
        [sys.executable, "-m", "sam", "--root", str(root), "--json", "memory", *args],
        input=stdin,
        capture_output=True,
        env=env,
        check=False,
    )


def _create(root: Path, stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    return _sam(
        root, "create", "--tier", "long_term", "--approve", "--text-stdin", stdin=stdin
    )


def test_piped_hindi_round_trips_and_damaged_text_is_refused(tmp_path: Path) -> None:
    assert _sam(tmp_path, "init").returncode == 0
    for text, encoding in (
        ("मुझे चाय पसंद है", "utf-8"),
        ("कल", "utf-8-sig"),
        ("कल मिलते हैं yaar 😊", "utf-16"),
    ):
        created = _create(tmp_path, text.encode(encoding))
        assert created.returncode == 0, created.stdout
        memory_id = json.loads(created.stdout.decode("utf-8"))["memory_id"]
        shown = _sam(tmp_path, "get", memory_id)
        assert shown.returncode == 0
        assert json.loads(shown.stdout.decode("utf-8"))["text"] == text

    # cp1252 bytes, and Hindi already flattened to '?' by Windows PowerShell 5.1.
    for damaged in ("café".encode("cp1252"), b"???? ??? ???? ??\r\n"):
        refused = _create(tmp_path, damaged)
        assert refused.returncode == 1
        assert json.loads(refused.stdout.decode("utf-8"))["ok"] is False
    listed = json.loads(_sam(tmp_path, "list").stdout.decode("utf-8"))
    assert listed["count"] == 3
