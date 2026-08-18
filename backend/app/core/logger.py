"""
Structured logger for the AI Reader Backend.

All modules should import from here:
    from app.core.logger import get_logger
    log = get_logger(__name__)
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime, timezone

# Configuration
LOG_LEVEL    = os.getenv("LOG_LEVEL", "DEBUG").upper()
LOG_DIR      = Path(os.getenv("LOG_DIR", "logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOG_FILE      = LOG_DIR / "backend.log"
MAX_BYTES     = 10 * 1024 * 1024   # 10 MB
BACKUP_COUNT  = 5


class UTCFormatter(logging.Formatter):
    """Formats timestamps as ISO-8601 UTC."""
    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


FMT = "%(asctime)s [%(levelname)-8s] %(name)s | %(message)s"
formatter = UTCFormatter(fmt=FMT)

_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setFormatter(formatter)
_console_handler.setLevel(LOG_LEVEL)

_file_handler = RotatingFileHandler(
    LOG_FILE, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
)
_file_handler.setFormatter(formatter)
_file_handler.setLevel(LOG_LEVEL)

_root = logging.getLogger("aireader")
_root.setLevel(LOG_LEVEL)

if not _root.handlers:
    _root.addHandler(_console_handler)
    _root.addHandler(_file_handler)

_root.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Returns a child logger under 'aireader'."""
    clean = name.replace("app.", "").replace("app\\", "")
    return _root.getChild(clean)


def get_log_path() -> Path:
    """Returns the absolute path to the current log file."""
    return LOG_FILE.resolve()
