"""Tests for privacy-safe logging redaction, rotation, and permission fallback."""

from __future__ import annotations

import logging
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from sam.core.logging_setup import REDACTED, close_logging, configure_logging, redact_text


def test_redact_text_masks_secrets_and_private_fields() -> None:
    fake_gh = "ghp_" + "A" * 24
    fake_sk = "sk-" + "b" * 28
    fake_pem = "-----BEGIN PRIVATE KEY-----\nabc123\n-----END PRIVATE KEY-----"
    sample = (
        f"gh={fake_gh} key={fake_sk} "
        "password=supersecretpass api_key='my_secret_key' "
        "conversation='private chat text' memory_content=\"secret memory\" "
        f"Bearer {'Z' * 24} {fake_pem}"
    )
    redacted = redact_text(sample)
    assert fake_gh not in redacted
    assert fake_sk not in redacted
    assert "supersecretpass" not in redacted
    assert "my_secret_key" not in redacted
    assert "private chat text" not in redacted
    assert "secret memory" not in redacted
    assert "Z" * 24 not in redacted
    assert "abc123" not in redacted
    assert REDACTED in redacted


def test_logger_writes_redacted_lines_and_rotates(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "sam.log"
    logger, warning = configure_logging(
        log_file, level="INFO", max_bytes=1024, backup_count=2, logger_name="sam.test.rotate"
    )
    assert warning is None
    try:
        for i in range(40):
            logger.info("entry=%d token=my_hidden_token_%d padding=%s", i, i, "x" * 40)
    finally:
        close_logging(logger)

    log_files = list((tmp_path / "logs").glob("sam.log*"))
    all_logs = "\n".join(p.read_text(encoding="utf-8") for p in log_files)
    assert "my_hidden_token_" not in all_logs
    assert REDACTED in all_logs
    assert len(list((tmp_path / "logs").glob("sam.log*"))) >= 2


def test_logger_permission_error_falls_back_cleanly(tmp_path: Path, monkeypatch) -> None:
    def raise_perm(*args, **kwargs):
        raise PermissionError("Read-only log dir")

    monkeypatch.setattr("sam.core.logging_setup.RotatingFileHandler", raise_perm)
    logger, warning = configure_logging(tmp_path / "sam.log", logger_name="sam.test.perm")
    try:
        assert warning is not None and "Falling back to stderr" in warning
        assert any(isinstance(h, logging.StreamHandler) for h in logger.handlers)
    finally:
        close_logging(logger)


@given(secret=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=20, max_size=40))
def test_fuzz_redact_github_and_sk_tokens(secret: str) -> None:
    out = redact_text(f"leak ghp_{secret} and sk-{secret}")
    assert f"ghp_{secret}" not in out
    assert f"sk-{secret}" not in out
