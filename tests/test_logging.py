"""Tests for privacy-safe logging redaction, rotation, and permission fallback."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from sam.core.logging_setup import REDACTED, close_logging, configure_logging, redact_text


def test_redact_text_masks_secrets_and_private_fields() -> None:
    fake_gh = "ghp_" + "A" * 24
    fake_sk = "sk-" + "b" * 28
    # Split so the literal PEM header/footer never appears in source (secret scanners flag it).
    fake_pem = "-----BEGIN " + "PRIVATE KEY-----\nabc123\n-----END " + "PRIVATE KEY-----"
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


@pytest.mark.parametrize(
    "text",
    [
        '{"password": "LEAK"}',
        "{'db_password': 'LEAK'}",
        r'{"password": "a\"LEAK"}',
        r'{\"password\": \"LEAK two\"}',
        "Authorization: Basic LEAK",
        "{'Authorization': 'Basic LEAK'}",
        "passphrase=correct horse LEAK",
        "password='it's LEAK'",
        "password=LEAK",
        "conversation: hello, I told you; LEAK",
        "conversation=line one\nLEAK",
        '{"conversation": ["hi", "LEAK"]}',
        "memory_content: मुझे LEAK पसंद है",
        "access_token: LEAK",
        "token='LEAK LEAK",
        "token=b'LEAK LEAK'",
    ],
)
def test_redaction_hides_whole_value(text: str) -> None:
    once = redact_text(text)
    assert "LEAK" not in once
    assert REDACTED in once
    assert redact_text(once) == once


def test_redaction_keeps_useful_diagnostics() -> None:
    assert redact_text("token=abc retry=3") == f"token={REDACTED} retry=3"
    assert redact_text('{"password": "x y", "user": 7}') == f'{{"password": {REDACTED}, "user": 7}}'
    assert redact_text("password=x y\nnext line") == f"password={REDACTED}\nnext line"
    for harmless in ("rotation complete (from_kv=1, to_kv=2)", "tokenizer loaded in 3 ms"):
        assert redact_text(harmless) == harmless


def test_redaction_stays_fast_on_hostile_input() -> None:
    hostile = "password" * 5000 + 'token="' + "\\" * 50_000 + "'" * 50_000
    started = time.perf_counter()
    redact_text(hostile)
    assert time.perf_counter() - started < 2.0


def test_traceback_survives_private_message_redaction(tmp_path: Path) -> None:
    log_file = tmp_path / "sam.log"
    logger, _ = configure_logging(log_file, logger_name="sam.test.trace")
    try:
        try:
            raise ValueError("boom")
        except ValueError:
            logger.exception("conversation=hello LEAK\nLEAK")
    finally:
        close_logging(logger)
    written = log_file.read_text(encoding="utf-8")
    assert "LEAK" not in written
    assert "ValueError: boom" in written
