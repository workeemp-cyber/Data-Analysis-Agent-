"""
Structured application logging with automatic secret redaction.
"""

from __future__ import annotations

import logging
import re


_SECRET_PATTERNS = [
    re.compile(r"(gsk_[A-Za-z0-9_-]{10,})"),
    re.compile(r"(sk-[A-Za-z0-9_-]{10,})"),
    re.compile(r"(pk-lf-[A-Za-z0-9_-]{6,})"),
    re.compile(r"(sk-lf-[A-Za-z0-9_-]{6,})"),
    re.compile(r"://([^:/\s]+):([^@/\s]+)@"),
]


class SecretRedactingFilter(logging.Filter):
    """Mask API keys and DB passwords in log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = message
        for pat in _SECRET_PATTERNS:
            if "://" in pat.pattern:
                redacted = pat.sub(r"://\1:***@", redacted)
            else:
                redacted = pat.sub("***REDACTED***", redacted)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def get_logger(name: str) -> logging.Logger:
    """Create or retrieve a configured logger with secret redaction."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SecretRedactingFilter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger
