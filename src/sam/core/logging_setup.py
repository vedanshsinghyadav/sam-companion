"""Privacy-safe, rotating local diagnostic logging for SAM."""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

REDACTED = "[REDACTED]"

_REDACTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Common provider tokens / keys
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})\b"),
    re.compile(r"\bsk-[A-Za-z0-9\-_]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{24,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9\-_.=]{16,}", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"),
    # Key/value sensitive fields (passwords, secrets, tokens, private messages, memory)
    re.compile(
        r"(?i)\b(password|passwd|pwd|api[_-]?key|secret|token|authorization|cookie|"
        r"private[_-]?message|conversation|transcript|voice[_-]?recording|memory[_-]?content)"
        r"(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
    ),
)

_KEY_VALUE_INDEX = len(_REDACTION_PATTERNS) - 1


def redact_text(text: str) -> str:
    """Mask secrets, tokens, credentials, and private data fields in log text."""
    result = text
    for idx, pattern in enumerate(_REDACTION_PATTERNS):
        if idx == _KEY_VALUE_INDEX:
            result = pattern.sub(rf"\1\2{REDACTED}", result)
        else:
            result = pattern.sub(REDACTED, result)
    return result


class PrivacyRedactionFilter(logging.Filter):
    """Logging filter that redacts sensitive text from log records before output."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = redact_text(rendered)
            record.args = ()
        except Exception:
            record.msg = "[LOG_MESSAGE_REDACTION_ERROR]"
            record.args = ()
        return True


class SafeFormatter(logging.Formatter):
    """Formatter that also redacts tracebacks/exception text."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def configure_logging(
    log_file: Path | None,
    *,
    level: str = "INFO",
    max_bytes: int = 1_048_576,
    backup_count: int = 3,
    logger_name: str = "sam",
) -> tuple[logging.Logger, str | None]:
    """Configure a rotating privacy-safe logger.

    Returns `(logger, warning_message)` where `warning_message` is populated if the
    log file could not be opened (for example, due to a permission error).
    """
    logger = logging.getLogger(logger_name)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    formatter = SafeFormatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    redactor = PrivacyRedactionFilter()
    warning: str | None = None

    if log_file is not None:
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                filename=log_file,
                maxBytes=max(1024, int(max_bytes)),
                backupCount=max(1, int(backup_count)),
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redactor)
            logger.addHandler(file_handler)
        except OSError as exc:
            warning = f"Could not open log file '{log_file}': {exc}. Falling back to stderr."

    if not logger.handlers:
        stream_handler = logging.StreamHandler(stream=sys.stderr)
        stream_handler.setFormatter(formatter)
        stream_handler.addFilter(redactor)
        logger.addHandler(stream_handler)

    return logger, warning


def close_logging(logger: logging.Logger) -> None:
    """Flush and close all handlers attached to a SAM logger."""
    for handler in list(logger.handlers):
        try:
            handler.flush()
            handler.close()
        finally:
            logger.removeHandler(handler)
