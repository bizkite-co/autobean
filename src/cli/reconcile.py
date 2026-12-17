"""Show and apply deposit-to-invoice matches. The books live in the core service."""

from __future__ import annotations

import rich_click as click

from src.cli.console import console
from src.reconcile.issued import IssuedSettlement, settle_issued_invoices
from src.reconcile.service import Applied, list_records, reconcile


@click.group(name="reconcile", invoke_without_command=True)
@click.option("--dry-run", is_flag=True, help="Show matches without writing the books or the invoice status.")
@click.pass_context
def reconcile_group(ctx: click.Context, dry_run: bool) -> None:
    """Link a cleared bank deposit to one open invoice and record the decision."""
    if ctx.invoked_subcommand is None:
        _print(reconcile(dry_run=dry_run), dry_run=dry_run)


@reconcile_group.command("issued")
@click.option("--dry-run", is_flag=True, help="Show covered invoices without moving them.")
def reconcile_issued(dry_run: bool) -> None:
    """Mark issued invoices paid when Chase deposits already cover them."""
    _print_issued(settle_issued_invoices(dry_run=dry_run), dry_run=dry_run)


@reconcile_group.command("log")
def reconcile_log() -> None:
    """List the reconciliation records for this book."""
    records = list_records()
    if not records:
        console.print("No reconciliation records.")
        return
    for record in records:
        console.print(
            f"{record.get('created_at')}  {record.get('outcome')}  "
            f"{record.get('amount')} {record.get('currency')}  "
            f"invoice {record.get('invoice_id') or '—'}  "
            f"{record.get('reason')}"
        )


def _print_issued(results: list[IssuedSettlement], *, dry_run: bool) -> None:
    if not results:
        console.print("No issued invoice was covered by a Chase deposit.")
        return
    prefix = "Would mark paid" if dry_run else "Marked paid"
    for item in results:
        console.print(
            f"{prefix} {item.invoice.client_id} {item.invoice.invoice_id}  "
            f"{item.invoice.amount} USD  issued {item.invoice.issue_date.isoformat()}"
        )


def _print(results: list[Applied], *, dry_run: bool) -> None:
    if not results:
        console.print("No client deposits needed a decision.")
        return
    prefix = "Would record" if dry_run else "Recorded"
    for item in results:
        decision = item.decision
        invoice = decision.invoice.invoice_id if decision.invoice is not None else "—"
        console.print(
            f"{prefix} {decision.deposit.posted.isoformat()}  "
            f"{decision.deposit.amount} {decision.deposit.currency}  "
            f"invoice {invoice}  {decision.reason}"
        )
