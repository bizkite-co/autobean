"""Append TUI failures to ``.logs/tui.log`` in the repository."""

from __future__ import annotations

import traceback
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def log_tui_error(repo: Path, message: str, exc: BaseException | None = None) -> None:
    """Record ``message`` and, when given, the exception traceback."""
    dest = repo / ".logs" / "tui.log"
    dest.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    lines = [f"{stamp} {message}"]
    if exc is not None:
        lines.append("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    with dest.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
        if not lines[-1].endswith("\n"):
            handle.write("\n")
