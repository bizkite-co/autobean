"""Upload the current book. The CLI and the TUI both call this.

The backup is the ledger, reconciliations, activity log, bank connection,
Plaid sync state, and client files. The program stays in git. Cursor and
dedup files are stored under the Plaid item id because their local names
are the bank access token.
"""

from __future__ import annotations

import json
import os
import re
from typing import TYPE_CHECKING

from src.activity import record
from src.archive.books import SyncReport, sync_books
from src.books import autobean_home, book_bucket_name, ensure_book_environment
from src.invoice.client_store import default_clients_dir

_ITEM_ID = re.compile(r"[A-Za-z0-9]{8,64}")

if TYPE_CHECKING:
    from pathlib import Path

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

    The manifest is stored in the book home and is not uploaded. Source
    downloads and the program are not uploaded.
    """
    home = ensure_book_environment()
    name = (bucket or os.environ.get("AUTOBEAN_S3_BUCKET", "")).strip() or book_bucket_name()
    clients = clients_root or default_clients_dir()
    sources = (
        ("ledger", home / "ledger"),
        ("reconciliations", home / "reconciliations"),
        ("logs", home / "logs"),
        ("config", home / "config"),
        ("clients", clients),
    )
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
        files=bank_state_files(home),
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
