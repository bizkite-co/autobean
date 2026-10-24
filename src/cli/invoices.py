"""CLI commands for managing invoices and registries."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import rich_click as click
from rich.table import Table

from src.cli.console import console
from src.invoice.service import DefaultInvoiceManager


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
    service = DefaultInvoiceManager()

    try:
        path, entry = service.create_invoice(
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
@click.argument("company_id", required=False)
def invoice_list(company_id: str | None) -> None:
    """List registered invoices for a client (or all clients)."""
    service = DefaultInvoiceManager()
    entries = service.list_invoices(company_id)
    if not entries:
        target = f"for [info]{company_id}[/]" if company_id else "across all clients"
        console.print(f"No invoices registered {target}.")
        return

    title = f"Invoices for {company_id}" if company_id else "All Invoices"
    table = Table(title=title, box=None, pad_edge=False)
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


@invoice.command("mark-sent")
@click.argument("company_id")
@click.argument("invoice_id")
@click.option("--pdf-file", default=None, help="Path to rendered PDF file to archive in sent/.")
def invoice_mark_sent(company_id: str, invoice_id: str, pdf_file: str | None) -> None:
    """Move an invoice from pending/ to sent/ and archive its descriptor and PDF."""
    service = DefaultInvoiceManager()
    pdf_bytes = Path(pdf_file).read_bytes() if pdf_file else None
    try:
        path = service.mark_sent(company_id, invoice_id, pdf_bytes=pdf_bytes)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc

    console.print(f"Marked invoice [bold]#{invoice_id}[/] as [cyan]sent[/] for [info]{company_id}[/]")
    console.print(f"  Moved to: [dim]{path}[/]")


@invoice.command("mark-paid")
@click.argument("company_id")
@click.argument("invoice_id")
def invoice_mark_paid(company_id: str, invoice_id: str) -> None:
    """Move an invoice from sent/ to paid/ and update its status in the registry."""
    service = DefaultInvoiceManager()
    try:
        path = service.mark_paid(company_id, invoice_id)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc

    console.print(f"Marked invoice [bold]#{invoice_id}[/] as [green]paid[/] for [info]{company_id}[/]")
    console.print(f"  Moved to: [dim]{path}[/]")
