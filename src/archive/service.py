"""Upload the current book. The CLI and the TUI both call this.

Every directory in the book home is account data and is backed up. The
ledger is one of those directories. Vendor accounts, and any later account
collection, are sibling directories such as ``vendors/``. Client files are
read from the visible checkout. ``.gwt`` is the main code checkout and stays
hidden. ``sources/`` stays on this machine. Cursor and dedup files are stored
under the Plaid item id because their local names are the bank access token.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from src.activity import record
from src.archive.books import ACCOUNT_FILE, SKIP_NAMES, SKIP_SUFFIXES, SyncReport, sync_books
from src.books import autobean_home, book_bucket_name, ensure_book_environment
from src.invoice.client_store import default_clients_dir

_ITEM_ID = re.compile(r"[A-Za-z0-9]{8,64}")
# Client files have their own checkout directory. Source downloads can hold
# credentials, so that directory is not a backup.
_SKIPPED_BOOK_DIRECTORIES = frozenset({"clients", "sources"})

if TYPE_CHECKING:
    from src.archive.books import ObjectStore


def sync_summary(report: SyncReport) -> str:
    verb = "would upload" if report.dry_run else "uploaded"
    return (
        f"{len(report.uploaded)} {verb}, "
        f"{len(report.unchanged)} unchanged, "
        f"{len(report.removed)} removed → s3://{report.bucket}/"
    )


def sync_current_books(
    *,
    bucket: str | None = None,
    dry_run: bool = False,
    delete: bool = False,
    clients_root: Path | None = None,
    store: ObjectStore | None = None,
) -> SyncReport:
    """Upload this book's data and the client files.

    A new directory in the book home is included on the next sync. The
    manifest is stored in the book home and is not uploaded.
    """
    home = ensure_book_environment()
    name = (bucket or os.environ.get("AUTOBEAN_S3_BUCKET", "")).strip() or book_bucket_name()
    clients = visible_clients_dir(clients_root or default_clients_dir())
    sources = (*book_data_sources(home), ("clients", clients))
    if store is None and not dry_run:
        import boto3

        from src.archive.s3 import S3ObjectStore

        store = S3ObjectStore(name, boto3.client("s3"))
    report = sync_books(
        home,
        name,
        store,
        dry_run=dry_run,
        delete=delete,
        sources=sources,
        files=(*bank_state_files(home), *book_root_files(home)),
    )
    record(
        sync_summary(report),
        event="books.sync",
        bucket=report.bucket,
        uploaded=len(report.uploaded),
        unchanged=len(report.unchanged),
        removed=len(report.removed),
        dry_run=report.dry_run,
        home=str(autobean_home()),
    )
    return report


def visible_clients_dir(path: Path) -> Path:
    """Client directory outside ``.gwt``.

    Running the main checkout uses code under ``.gwt``. The client files
    backed up are the visible checkout's ``clients/`` directory.
    """
    resolved = path.resolve()
    parts = resolved.parts
    if ".gwt" not in parts:
        return resolved
    repo = Path(*parts[: parts.index(".gwt")])
    return repo / "clients"


def book_data_sources(home: Path) -> tuple[tuple[str, Path], ...]:
    """Account-data directories in the book, including ones added later.

    ``vendors/`` is the directory for vendor accounts. Another account
    collection is another directory beside ``ledger/``. ``sources/`` and
    hidden directories are left on this machine. Client files are not read
    from the book home.
    """
    if not home.is_dir():
        return ()
    found: list[tuple[str, Path]] = []
    for path in sorted(home.iterdir()):
        if path.is_symlink() or not path.is_dir():
            continue
        if path.name.startswith(".") or path.name in _SKIPPED_BOOK_DIRECTORIES:
            continue
        found.append((path.name, path))
    return tuple(found)


def book_root_files(home: Path) -> tuple[tuple[str, Path], ...]:
    """Files stored directly in the book home, such as the environment marker."""
    if not home.is_dir():
        return ()
    found: list[tuple[str, Path]] = []
    for path in sorted(home.iterdir()):
        if not path.is_file() or path.is_symlink():
            continue
        if path.name.startswith(".") or path.name in SKIP_NAMES or path.name == ACCOUNT_FILE:
            continue
        if path.suffix in SKIP_SUFFIXES:
            continue
        found.append((path.name, path))
    return tuple(found)


def bank_state_files(home: Path) -> tuple[tuple[str, Path], ...]:
    """Cursor and dedup files keyed by Plaid item id.

    A file whose name is not one of this book's access tokens stays local.
    """
    accounts = _account_items(home / "config" / "accounts.json")
    if not accounts:
        return ()
    found: list[tuple[str, Path]] = []
    for kind in ("cursors", "dedup"):
        directory = home / ".autobean" / kind
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            item_id = accounts.get(path.name)
            if item_id is None or not path.is_file() or path.is_symlink():
                continue
            found.append((f"state/{kind}/{item_id}.json", path))
    return tuple(found)


def _account_items(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    items: dict[str, str] = {}
    for account in payload.get("accounts", []):
        if not isinstance(account, dict):
            continue
        token = str(account.get("access_token", "")).replace("/", "_").replace("\\", "_")
        item_id = str(account.get("item_id", ""))
        if token and _ITEM_ID.fullmatch(item_id):
            items[token] = item_id
    return items
