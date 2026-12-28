"""Small logging helpers: one consistent `cloudai:` prefix, secret redaction."""
from __future__ import annotations

import logging
import sys

from .credentials import redact

_LOGGER_NAME = "cloudai"


def get_logger() -> logging.Logger:
    logger = logging.getLogger(_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def log(message: str, secrets: list[str] | None = None) -> None:
    get_logger().info(redact(message, secrets or []))
