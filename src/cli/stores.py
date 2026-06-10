import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class LocalCursorStore:
    def __init__(self, data_dir: str = ".autobean") -> None:
        self._dir = Path(data_dir) / "cursors"
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, access_token: str) -> Path:
        return self._dir / _sanitize(access_token)

    def get_cursor(self, access_token: str) -> str | None:
        path = self._path(access_token)
        if not path.exists():
            return None
        data: dict[str, Any] = json.loads(path.read_text())
        return data.get("cursor")

    def save_cursor(self, access_token: str, cursor: str) -> None:
        path = self._path(access_token)
        data = json.dumps({
            "cursor": cursor,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        path.write_text(data)


class LocalDedupStore:
    def __init__(self, data_dir: str = ".autobean") -> None:
        self._dir = Path(data_dir) / "dedup"
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, access_token: str) -> Path:
        return self._dir / _sanitize(access_token)

    def get_processed_ids(self, access_token: str) -> set[str]:
        path = self._path(access_token)
        if not path.exists():
            return set()
        data: dict[str, Any] = json.loads(path.read_text())
        return set(data.get("processed_ids", []))

    def mark_processed(self, access_token: str, ids: set[str]) -> None:
        existing = self.get_processed_ids(access_token)
        merged = existing | ids
        self._write(access_token, merged)

    def remove_ids(self, access_token: str, ids: set[str]) -> None:
        existing = self.get_processed_ids(access_token)
        remaining = existing - ids
        self._write(access_token, remaining)

    def _write(self, access_token: str, ids: set[str]) -> None:
        path = self._path(access_token)
        data = json.dumps({
            "processed_ids": sorted(ids),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        path.write_text(data)


def _sanitize(token: str) -> str:
    return token.replace("/", "_").replace("\\", "_")
