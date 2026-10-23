"""CLI commands for managing invoices and registries."""

from __future__ import annotations

from datetime import date

import rich_click as click
from rich.table import Table

from src.cli.console import console
from src.invoice.registry import (
    create_new_invoice,
    get_client_invoices,
)


@click.group()
def invoice() -> None:
    """Manage invoices and registry."""


@invoice.command("new")
@click.argument("company_id")
@click.option("--period", default=None, help="Billing period YYYY-MM (e.g. 2026-11).")
@click.option("--date", "issue_date", default=None, help="Issue date YYYY-MM-DD. Defaults to today.")
@click.option("--due-date", default=None, help="Due date YYYY-MM-DD. Defaults to date + net_days.")
@click.option("--id", "invoice_id", default=None, help="Explicit invoice ID. Defaults to next sequential ID.")
def invoice_new(
    company_id: str,
    period: str | None,
    issue_date: str | None,
    due_date: str | None,
    invoice_id: str | None,
) -> None:
    """Create a new pending invoice with an auto-incremented invoice number."""
    parsed_date = date.fromisoformat(issue_date) if issue_date else None
    parsed_due_date = date.fromisoformat(due_date) if due_date else None

    try:
        path, entry = create_new_invoice(
            company_id=company_id,
            period=period,
            invoice_id=invoice_id,
            issue_date=parsed_date,
            due_date=parsed_due_date,
        )
    except (FileNotFoundError, ValueError, FileExistsError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc

    console.print(
        f"Created pending invoice [bold]#{entry.invoice_id}[/] for [info]{company_id}[/] "
        f"({entry.period}) at [success]{path}[/]"
    )
    console.print(
        f"  Issue Date: {entry.issue_date} | Due Date: {entry.due_date} | Base Amount: ${entry.amount:,.2f}"
    )


@invoice.command("list")
@click.argument("company_id")
def invoice_list(company_id: str) -> None:
    """List registered invoices for a client."""
    entries = get_client_invoices(company_id)
    if not entries:
        console.print(f"No invoices registered for [info]{company_id}[/].")
        return

    table = Table(title=f"Invoices for {company_id}", box=None, pad_edge=False)
    table.add_column("Invoice #", style="bold")
    table.add_column("Period")
    table.add_column("Issue Date")
    table.add_column("Due Date")
    table.add_column("Amount", justify="right")
    table.add_column("Status")
    table.add_column("Path", style="dim")

    for e in entries:
        status_style = "green" if e.status == "paid" else ("cyan" if e.status == "sent" else "yellow")
        table.add_row(
            e.invoice_id,
            e.period,
            str(e.issue_date),
            str(e.due_date),
            f"${e.amount:,.2f}",
            f"[{status_style}]{e.status}[/{status_style}]",
            e.file_path,
        )

    console.print(table)
