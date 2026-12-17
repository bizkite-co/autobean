"""Upload the books to S3."""

from __future__ import annotations

import sys

import rich_click as click

from src.archive.service import sync_current_books, sync_summary
from src.cli.console import console


@click.command("sync")
@click.option(
    "--bucket",
    default=None,
    envvar="AUTOBEAN_S3_BUCKET",
    help="S3 bucket. Defaults to {AUTOBEAN_ACCOUNT}-abean-books-prod or -uat.",
)
@click.option("--dry-run", is_flag=True, help="Show what would upload. Do not call S3.")
@click.option(
    "--delete",
    is_flag=True,
    help="Delete objects this command uploaded whose local file is gone.",
)
def sync_cmd(bucket: str | None, dry_run: bool, delete: bool) -> None:
    """Back up the account data in this book's home directory."""
    try:
        report = sync_current_books(bucket=bucket, dry_run=dry_run, delete=delete)
    except (ValueError, RuntimeError) as exc:
        console.print(str(exc), style="error")
        sys.exit(1)

    verb = "would upload" if report.dry_run else "uploaded"
    for key in report.uploaded:
        console.print(f"  {verb} [info]{key}[/]")
    for key in report.removed:
        console.print(f"  removed [warning]{key}[/]")
    console.print(sync_summary(report))


