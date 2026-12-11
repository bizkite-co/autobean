"""Structured activity log for the book.

One JSON object per line, in ``logs/YYYY/MM/YYYY-MM-DD.jsonl`` under the
book home. The folder is the local calendar day. Records are kept. Nothing
here deletes a file or sets a date after which a file expires.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

from src.books import autobean_home
from src.logger import JsonFormatter

LOGGER_NAME = "autobean.activity"


def _local_today() -> date:
    return datetime.now().astimezone().date()


def activity_path(day: date | None = None, *, home: Path | None = None) -> Path:
    """Path of the JSONL file for ``day`` (local today when omitted)."""
    when = day or _local_today()
    root = home if home is not None else autobean_home()
    return root / "logs" / f"{when:%Y}" / f"{when:%m}" / f"{when:%Y-%m-%d}.jsonl"


class DailyFolderHandler(logging.Handler):
    """Append JSON lines to the day's file. Older files stay where they are."""

    def __init__(self, home: Path | None = None) -> None:
        super().__init__()
        self._home = home

    def emit(self, record: logging.LogRecord) -> None:
        try:
            path = activity_path(home=self._home)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(self.format(record) + "\n")
        except Exception:
            self.handleError(record)


def get_activity_logger() -> logging.Logger:
    """Logger that writes the book activity log and nothing else."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    if not any(isinstance(handler, DailyFolderHandler) for handler in logger.handlers):
        handler = DailyFolderHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    return logger


def record(message: str, *, level: str = "info", **fields: Any) -> None:
    """Append one structured event. ``fields`` are stored beside ``message``."""
    logger = get_activity_logger()
    emit = getattr(logger, level, None)
    if not callable(emit):
        emit = logger.info
    emit(message, extra=fields)


def read_activity(day: date | None = None, *, home: Path | None = None) -> list[dict[str, Any]]:
    """Events recorded on ``day``, oldest first. A missing file is an empty day."""
    path = activity_path(day, home=home)
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows
