"""Rotating runtime application logger for Jarvis."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from core.paths import writable_path


def get_app_logger(name: str = "jarvis") -> logging.Logger:
    """Return a UTF-8 rotating file logger storing logs in data/logs/jarvis.log."""
    logger = logging.getLogger(name)
    if getattr(logger, "_jarvis_configured", False):
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        log_dir = Path(writable_path("logs"))
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_dir / "jarvis.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    except Exception:
        logger.addHandler(logging.NullHandler())

    logger._jarvis_configured = True  # type: ignore[attr-defined]
    return logger
