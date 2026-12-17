"""Commands that read the mailbox. They file a review copy and post nothing."""

from __future__ import annotations

from datetime import date

import click
from rich.console import Console

from src.books import inbox_dir, prepare_account_dirs

console = Console()


@click.group()
def mail() -> None:
    """Review invoices that arrived by email."""


@mail.command("review")
def review_cmd() -> None:
    """List incoming invoices saved for review."""
    from src.mail.review import list_reviews

    rows = list_reviews(inbox_dir() / "mail")
    if not rows:
        console.print("No incoming invoices saved. Run [info]ab mail fetch[/].")
        return
    for sent_on, who, invoice_id, subject in rows:
        number = f"  {invoice_id}" if invoice_id else ""
        console.print(f"{sent_on}  {who}{number}  {subject}")


@mail.command("bills")
def bills_cmd() -> None:
    """Attach saved vendor bills to the bank charges that paid them."""
    from src.books import ledger_dir
    from src.vendors.bills import link_saved_bills

    prepare_account_dirs()
    result = link_saved_bills(inbox_dir() / "mail", ledger_dir())
    console.print(
        f"{result.linked} linked, {result.unmatched} unmatched, {result.ambiguous} ambiguous."
    )


@mail.command("fetch")
@click.option("--since", default=None, help="Include mail on or after YYYY-MM-DD. Default is 2022-01-01.")
@click.option("--limit", default=200, show_default=True, type=click.IntRange(1, 500))
def fetch_cmd(since: str | None, limit: int) -> None:
    """Connect to the mailbox and save new invoice mail for review."""
    from src.mail.service import fetch_mailbox

    start = date.fromisoformat(since) if since else None
    console.print("Signing in. Approve Windows Hello if it appears.")
    address, result = fetch_mailbox(since=start, limit=limit)
    console.print(
        f"{len(result.saved)} new, {result.already_saved} already saved, "
        f"{result.skipped} skipped. Mailbox {address}."
    )
    for slug in result.saved:
        console.print(f"  {slug}")
