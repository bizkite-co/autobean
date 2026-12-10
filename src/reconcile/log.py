"""One JSON file per reconciliation decision. A file is never rewritten."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_SAFE = re.compile(r"[^A-Za-z0-9_-]+")


def record_id(kind: str, plaid_id: str) -> str:
    return f"{kind}-{_SAFE.sub('-', plaid_id).strip('-')}"


def record_path(home: Path, created_at: datetime, record_id_value: str) -> Path:
    return home / "reconciliations" / f"{created_at:%Y}" / f"{created_at:%m}" / f"{record_id_value}.json"


def find_record(home: Path, record_id_value: str) -> Path | None:
    root = home / "reconciliations"
    if not root.is_dir():
        return None
    matches = sorted(root.rglob(f"{record_id_value}.json"))
    return matches[0] if matches else None


def write_record(home: Path, record: dict[str, object]) -> Path:
    """Create the record. An existing file with the same id stays as it was."""
    existing = find_record(home, str(record["id"]))
    if existing is not None:
        return existing
    created = datetime.fromisoformat(str(record["created_at"]))
    path = record_path(home, created, str(record["id"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    return path


def read_records(home: Path) -> list[dict[str, object]]:
    root = home / "reconciliations"
    if not root.is_dir():
        return []
    records: list[dict[str, object]] = []
    for path in sorted(root.rglob("*.json")):
        records.append(json.loads(path.read_text(encoding="utf-8")))
    records.sort(key=lambda item: str(item.get("created_at", "")))
    return records
