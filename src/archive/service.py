"""Upload the current book. The CLI and the TUI both call this."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from src.activity import record
from src.archive.books import SyncReport, sync_books
from src.books import autobean_home, book_bucket_name, ensure_book_environment
from src.invoice.client_store import default_clients_dir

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
    """Upload this book's ledger, reconciliations, and logs, plus the client files.

    The Plaid account file stays on this machine. The manifest is stored in
    the book home.
    """
    home = ensure_book_environment()
    name = (bucket or os.environ.get("AUTOBEAN_S3_BUCKET", "")).strip() or book_bucket_name()
    clients = clients_root or default_clients_dir()
    sources = (
        ("ledger", home / "ledger"),
        ("reconciliations", home / "reconciliations"),
        ("logs", home / "logs"),
        ("clients", clients),
    )
    if store is None and not dry_run:
        import boto3

        from src.archive.s3 import S3ObjectStore

        store = S3ObjectStore(name, boto3.client("s3"))
    report = sync_books(home, name, store, dry_run=dry_run, delete=delete, sources=sources)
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
