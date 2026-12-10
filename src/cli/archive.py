"""Upload the books to S3."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import rich_click as click

from src.archive.books import sync_books
from src.archive.s3 import S3ObjectStore
from src.cli.console import console


@click.command("sync")
@click.option("--bucket", default=None, envvar="AUTOBEAN_S3_BUCKET", help="S3 bucket. Defaults to AUTOBEAN_S3_BUCKET.")
@click.option("--dry-run", is_flag=True, help="Show what would upload. Do not call S3.")
@click.option(
    "--delete",
    is_flag=True,
    help="Delete objects this command uploaded whose local file is gone.",
)
def sync_cmd(bucket: str | None, dry_run: bool, delete: bool) -> None:
    """Upload ledger/ and clients/ to S3. Unchanged files stay put."""
    name = (bucket or "").strip() or os.environ.get("AUTOBEAN_S3_BUCKET", "").strip()
    if not name:
        console.print("Set AUTOBEAN_S3_BUCKET or pass --bucket.", style="error")
        sys.exit(1)

    store = None
    if not dry_run:
        import boto3

        store = S3ObjectStore(name, boto3.client("s3"))

    try:
        report = sync_books(Path.cwd(), name, store, dry_run=dry_run, delete=delete)
    except ValueError as exc:
        console.print(str(exc), style="error")
        sys.exit(1)

    verb = "would upload" if report.dry_run else "uploaded"
    for key in report.uploaded:
        console.print(f"  {verb} [info]{key}[/]")
    for key in report.removed:
        console.print(f"  removed [warning]{key}[/]")
    console.print(
        f"[success]{len(report.uploaded)} {verb}[/], "
        f"{len(report.unchanged)} unchanged, "
        f"{len(report.removed)} removed → [dim]s3://{report.bucket}/[/]"
    )


