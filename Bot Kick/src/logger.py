"""
src/logger.py
=============
Centralized logger for Kick Stream Monitor.

Single responsibility: configure and expose the application logger
with colored console output and rotating file handler.
"""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ── Constants ────────────────────────────────────────────────────────────────
LOG_DIR      = Path(__file__).resolve().parent.parent / "logs"
LOG_FILE     = LOG_DIR / "monitor.log"
MAX_BYTES    = 5 * 1024 * 1024   # 5 MB per file before rotation
BACKUP_COUNT = 3
LOG_FMT      = "[%(asctime)s] [%(levelname)-8s] %(message)s"
DATE_FMT     = "%Y-%m-%d %H:%M:%S"

# ── ANSI colors ──────────────────────────────────────────────────────────────
_RESET  = "\033[0m"
_COLORS = {
    "DEBUG":    "\033[94m",   # Blue
    "INFO":     "\033[92m",   # Green
    "WARNING":  "\033[93m",   # Yellow
    "ERROR":    "\033[91m",   # Red
    "CRITICAL": "\033[95m",   # Magenta
}


class ColorFormatter(logging.Formatter):
    """Adds ANSI color codes to console log messages based on level."""

    def format(self, record: logging.LogRecord) -> str:
        color = _COLORS.get(record.levelname, _RESET)
        record.levelname = f"{color}{record.levelname:<8}{_RESET}"
        return super().format(record)


def setup_logger(name: str = "kick_monitor") -> logging.Logger:
    """
    Configures and returns the application logger.

    Handlers:
        - Console (INFO+): colored output via ColorFormatter
        - File (DEBUG+): rotating file in logs/monitor.log

    Args:
        name: Logger name — use the same name to get the same instance.

    Returns:
        Configured logging.Logger instance.
    """
    logger = logging.getLogger(name)
    if logger.handlers:          # Avoid duplicate handlers on reload
        return logger

    logger.setLevel(logging.DEBUG)

    # ── File handler ────────────────────────────────────────────────────────
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            LOG_FILE, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(LOG_FMT, datefmt=DATE_FMT))
        logger.addHandler(file_handler)
    except OSError:
        pass   # Continue without file logging if directory is not writable

    # ── Console handler ─────────────────────────────────────────────────────
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(ColorFormatter(LOG_FMT, datefmt=DATE_FMT))
    logger.addHandler(console)

    return logger


# Global logger instance — import from any module with:
#   from src.logger import log
log: logging.Logger = setup_logger()
