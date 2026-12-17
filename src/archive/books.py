"""Upload book data to S3, skipping files that have not changed.

The manifest in ``.autobean/s3-sync.json`` records size and mtime for each
object this command uploaded. A later run uploads only files whose size or
mtime differs. Hidden directories count only inside the directory being
uploaded, so a book under ``~/.local`` is still backed up. ``--delete``
removes only keys this command uploaded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

PREFIXES = ("ledger", "clients", "vendors")
MANIFEST_PATH = Path(".autobean") / "s3-sync.json"
SKIP_NAMES = frozenset({".env", "credentials", "credentials.json"})
SKIP_SUFFIXES = frozenset({".pem", ".key"})
ACCOUNT_FILE = "accounts.json"


class ObjectStore(Protocol):
    """The part of S3 this sync uses."""

    def upload(self, key: str, path: Path) -> None:
        """Upload one local file to ``key``."""

    def delete(self, key: str) -> None:
        """Delete one previously uploaded key."""


@dataclass(frozen=True)
class FileStamp:
    """Size and mtime that decide whether a file is uploaded again."""

    size: int
    mtime_ns: int


@dataclass(frozen=True)
class SyncReport:
    """What one sync did, or would do in a dry run."""

    bucket: str
    uploaded: tuple[str, ...]
    unchanged: tuple[str, ...]
    removed: tuple[str, ...]
    dry_run: bool


def load_manifest(root: Path) -> dict[str, FileStamp]:
    """Read the local upload manifest. A missing file is an empty manifest."""
    path = root / MANIFEST_PATH
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    files = raw.get("files", {})
    return {
        key: FileStamp(size=int(entry["size"]), mtime_ns=int(entry["mtime_ns"]))
        for key, entry in files.items()
    }


def save_manifest(root: Path, files: dict[str, FileStamp]) -> None:
    """Replace the manifest after a successful upload or delete."""
    path = root / MANIFEST_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "files": {
            key: {"size": stamp.size, "mtime_ns": stamp.mtime_ns}
            for key, stamp in sorted(files.items())
        }
    }
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def iter_book_files(root: Path) -> tuple[Path, ...]:
    """Files under ledger/, clients/, and vendors/, excluding token-like names."""
    found: list[Path] = []
    for prefix in PREFIXES:
        base = root / prefix
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if _blocked(path, base):
                continue
            found.append(path)
    return tuple(found)


def sync_books(
    root: Path,
    bucket: str,
    store: ObjectStore | None = None,
    *,
    dry_run: bool = False,
    delete: bool = False,
    sources: tuple[tuple[str, Path], ...] | None = None,
    files: tuple[tuple[str, Path], ...] = (),
) -> SyncReport:
    """Upload changed books and record them in the local manifest.

    ``sources`` is ``(object prefix, directory)``. The default is ``ledger/``,
    ``clients/``, and ``vendors/`` under ``root``. ``files`` is ``(object key, file)`` for
    data that needs a different key than its local path. ``delete`` removes
    manifest keys whose local file is gone. It does not list the bucket, so
    objects written by the data pipeline stay in place.
    """
    name = bucket.strip()
    if not name:
        raise ValueError("Set AUTOBEAN_S3_BUCKET or pass --bucket.")
    if not dry_run and store is None:
        raise ValueError("A store is required when uploading.")

    manifest = load_manifest(root)
    current: dict[str, FileStamp] = {}
    uploaded: list[str] = []
    unchanged: list[str] = []

    chosen = sources if sources is not None else tuple((prefix, root / prefix) for prefix in PREFIXES)
    selected = _source_files(chosen) + _explicit_files(files)
    for key, path in selected:
        stat = path.stat()
        stamp = FileStamp(size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        current[key] = stamp
        previous = manifest.get(key)
        if previous == stamp:
            unchanged.append(key)
            continue
        uploaded.append(key)
        if not dry_run:
            assert store is not None
            store.upload(key, path)

    removed = tuple(sorted(set(manifest) - set(current)))
    deleted: list[str] = []
    if delete:
        for key in removed:
            if not dry_run:
                assert store is not None
                store.delete(key)
            deleted.append(key)

    if not dry_run:
        kept = dict(current)
        if not delete:
            for key in removed:
                kept[key] = manifest[key]
        save_manifest(root, kept)

    return SyncReport(
        bucket=name,
        uploaded=tuple(uploaded),
        unchanged=tuple(unchanged),
        removed=tuple(deleted),
        dry_run=dry_run,
    )


def _source_files(sources: tuple[tuple[str, Path], ...]) -> tuple[tuple[str, Path], ...]:
    found: list[tuple[str, Path]] = []
    for prefix, base in sources:
        if _is_git_worktree(base) or not base.is_dir():
            continue
        keep_account_file = prefix == "config"
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if _blocked(path, base, keep_account_file=keep_account_file):
                continue
            found.append((f"{prefix}/{path.relative_to(base).as_posix()}", path))
    return tuple(found)


def _explicit_files(files: tuple[tuple[str, Path], ...]) -> tuple[tuple[str, Path], ...]:
    found: list[tuple[str, Path]] = []
    for key, path in files:
        if _is_git_worktree(path) or not path.is_file() or path.is_symlink() or _key_blocked(key):
            continue
        found.append((key, path))
    return tuple(found)


def _blocked(path: Path, root: Path, *, keep_account_file: bool = False) -> bool:
    """Skip secrets and hidden directories inside ``root``.

    The book home lives under ``~/.local/share``. That parent is data.
    ``.gwt`` holds other git worktrees and is never a backup source.
    ``accounts.json`` is skipped except as the bank file under ``config``.
    """
    relative = path.relative_to(root)
    if any(part.startswith(".") for part in relative.parts):
        return True
    if path.name == ACCOUNT_FILE and keep_account_file:
        return False
    return path.name in SKIP_NAMES or path.name == ACCOUNT_FILE or path.suffix in SKIP_SUFFIXES


def _is_git_worktree(path: Path) -> bool:
    """``.gwt`` holds the other git worktrees. Those directories stay hidden."""
    return ".gwt" in path.resolve().parts


def _key_blocked(key: str) -> bool:
    parts = [part for part in key.split("/") if part]
    if not parts or any(part in {".", ".."} or part.startswith(".") for part in parts):
        return True
    return parts[-1] in SKIP_NAMES or parts[-1].endswith(tuple(SKIP_SUFFIXES))
