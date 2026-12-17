"""CLI commands for managing invoices, registries, and reports."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import rich_click as click
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.cli.console import console
from src.invoice.client_store import _unique_slug
from src.invoice.clients import (
    CLASSIFY_CHOICES,
    HOURLY_DISPOSITIONS,
    AddedWorkItem,
    WorkDisposition,
    add_added_work,
)
from src.invoice.journal import format_invoice_paid_beancount
from src.invoice.registry import get_client_invoices_dir
from src.invoice.reports import generate_invoice_summary
from src.invoice.service import DefaultInvoiceManager


@click.group()
def invoice() -> None:
    """Manage invoices, registry, and reports."""


@invoice.command("import-quickbooks")
@click.argument("source", type=click.Path(exists=True, path_type=Path))
def import_quickbooks_cmd(source: Path) -> None:
    """Copy QuickBooks customer invoice PDFs into the book as invoice files."""
    from src.books import clients_dir
    from src.invoice.client_store import install_client_schemas
    from src.invoice.quickbooks_documents import import_quickbooks_invoices

    root = clients_dir()
    install_client_schemas(root)
    result = import_quickbooks_invoices(source, root)
    console.print(
        f"{len(result.written)} written, {len(result.skipped)} already in the book."
    )
    if result.mismatched:
        console.print("Line totals differ from the PDF total: " + ", ".join(result.mismatched))


@invoice.command("adopt-quickbooks")
def adopt_quickbooks_cmd() -> None:
    """Register QuickBooks invoice copies as issued. Do not post cash."""
    from src.books import clients_dir
    from src.invoice.quickbooks_documents import adopt_quickbooks_invoices

    result = adopt_quickbooks_invoices(clients_dir())
    console.print(
        f"{len(result.written)} issued, {len(result.skipped)} already in the registry."
    )
    if result.mismatched:
        console.print("Line totals differ from the PDF total: " + ", ".join(result.mismatched))


@invoice.command("new")
@click.argument("company_id")
@click.option("--period", default=None, help="Billing period YYYY-MM (e.g. 2026-11). Defaults to next unbilled month.")
@click.option("--service-period", "--coverage", default=None, help="Coverage / service period (e.g. 'November 2026').")
@click.option("--date", "issue_date", default=None, help="Issue date YYYY-MM-DD. Defaults to today.")
@click.option("--due-date", default=None, help="Due date YYYY-MM-DD. Defaults to date + net_days.")
@click.option("--id", "invoice_id", default=None, help="Explicit invoice ID. Defaults to next sequential ID.")
def invoice_new(
    company_id: str,
    period: str | None,
    service_period: str | None,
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
            service_period=service_period,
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


def handle_add_work(
    company_id: str,
    title: str | None,
    opt_title: str | None,
    disposition: str,
    hours: str | None,
    item_id: str | None,
) -> None:
    resolved_title = (opt_title or title or "").strip()
    if not resolved_title:
        resolved_title = str(click.prompt("Work product description")).strip()
        if not resolved_title:
            console.print("Work product title cannot be empty.", style="error")
            raise SystemExit(1)

    named = {choice: WorkDisposition(choice) for choice in CLASSIFY_CHOICES if choice != "unclassified"}
    disp = named.get(disposition.lower())

    parsed_hours: Decimal | None = None
    if hours:
        try:
            parsed_hours = Decimal(hours)
        except Exception:
            console.print(f"Invalid hours: {hours}", style="error")
            raise SystemExit(1)

    if disp in HOURLY_DISPOSITIONS and parsed_hours is None:
        console.print(f"{disp.value} work requires --hours.", style="error")
        raise SystemExit(1)

    manager = DefaultInvoiceManager()
    directory = manager.client_dir
    try:
        record = directory.load(company_id)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1)

    # Check if a pending invoice exists. If not, auto-create one
    invoices_dir = get_client_invoices_dir(company_id)
    pending_dir = invoices_dir / "pending"
    if not pending_dir.is_dir() or not any(pending_dir.glob("*.toml")):
        console.print(
            f"No pending invoice found for [info]{company_id}[/]. Creating next cycle invoice...",
            style="dim",
        )
        _, entry = manager.create_invoice(company_id)
        console.print(
            f"Created pending invoice [bold]#{entry.invoice_id}[/] for [info]{company_id}[/] ({entry.period})"
        )
        record = directory.load(company_id)

    slug = item_id.strip() if item_id else _unique_slug(resolved_title, [w.id for w in record.added])
    work_item = AddedWorkItem(
        id=slug,
        title=resolved_title,
        disposition=disp,
        hours=parsed_hours,
    )

    try:
        updated = add_added_work(record, work_item)
    except ValueError as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1)

    path = directory.save(updated)
    disp_label = disp.value if disp else "unclassified"
    hours_label = f" ({parsed_hours} hrs)" if parsed_hours is not None else ""
    console.print(
        f"Added work product [bold]{work_item.id}[/] to [info]{company_id}[/] "
        f"([[success]{disp_label}[/]]{hours_label}): [dim]{work_item.title}[/]"
    )
    console.print(f"Saved to [dim]{path}[/]")


@invoice.command("add-work")
@click.argument("company_id")
@click.argument("title", required=False)
@click.option("--title", "-t", "opt_title", default=None, help="Description/title of the work performed.")
@click.option(
    "--disposition",
    "-d",
    type=click.Choice(list(CLASSIFY_CHOICES), case_sensitive=False),
    default="retainer",
    show_default=True,
    help="Inside the retainer, billed at the additional rate, billed at half that rate, or unclassified.",
)
@click.option("--hours", default=None, type=str, help="Hours worked. Required for additional and discount.")
@click.option("--id", "item_id", default=None, help="Slug identifier for the work item.")
def invoice_add_work(
    company_id: str,
    title: str | None,
    opt_title: str | None,
    disposition: str,
    hours: str | None,
    item_id: str | None,
) -> None:
    """Add a work product or extra task to a client's pending invoice."""
    handle_add_work(company_id, title, opt_title, disposition, hours, item_id)


@invoice.command("workproduct")
@click.argument("company_id")
@click.argument("title", required=False)
@click.option("--title", "-t", "opt_title", default=None, help="Description/title of the work performed.")
@click.option(
    "--disposition",
    "-d",
    type=click.Choice(list(CLASSIFY_CHOICES), case_sensitive=False),
    default="retainer",
    show_default=True,
    help="Inside the retainer, billed at the additional rate, billed at half that rate, or unclassified.",
)
@click.option("--hours", default=None, type=str, help="Hours worked. Required for additional and discount.")
@click.option("--id", "item_id", default=None, help="Slug identifier for the work item.")
def invoice_workproduct(
    company_id: str,
    title: str | None,
    opt_title: str | None,
    disposition: str,
    hours: str | None,
    item_id: str | None,
) -> None:
    """Alias for add-work: record a work product on a client's pending invoice."""
    handle_add_work(company_id, title, opt_title, disposition, hours, item_id)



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


@invoice.command("report")
@click.option("--company", default=None, help="Filter by company ID.")
def invoice_report(company: str | None) -> None:
    """Print financial reporting summary: outstanding AR, pending unbilled, and revenue totals."""
    summary = generate_invoice_summary(company_id=company)
    title = f"Invoice Financial Summary — {company}" if company else "Invoice Financial Summary — All Clients"

    console.print(f"\n[bold]{title}[/bold] (As of {summary.as_of})")

    # Overview Cards
    grid = Table.grid(expand=True, padding=(0, 2))
    grid.add_column()
    grid.add_column()
    grid.add_column()

    pending_text = Text.assemble(
        ("Pending (Unbilled)\n", "dim"),
        (f"${summary.total_pending:,.2f}", "bold yellow"),
        (f"  ({summary.pending_count} invoices)", "dim"),
    )
    if summary.overdue_send_count > 0:
        pending_text.append(f"\n🚨 {summary.overdue_send_count} overdue to send!", style="bold red")

    ar_text = Text.assemble(
        ("Outstanding (Awaiting Payment)\n", "dim"),
        (f"${summary.total_outstanding:,.2f}", "bold cyan"),
        (f"  ({summary.outstanding_count} invoices)", "dim"),
    )
    if summary.overdue_payment_count > 0:
        ar_text.append(f"\n⚠️ {summary.overdue_payment_count} past due (${summary.total_overdue_payment:,.2f})", style="bold red")

    paid_text = Text.assemble(
        (f"Paid YTD ({summary.as_of.year})\n", "dim"),
        (f"${summary.total_paid_ytd:,.2f}", "bold green"),
        (f"\nTrailing 12mo: ${summary.total_paid_trailing_12m:,.2f}", "dim green"),
    )

    grid.add_row(
        Panel(pending_text, border_style="yellow"),
        Panel(ar_text, border_style="cyan"),
        Panel(paid_text, border_style="green"),
    )
    console.print(grid)

    # Detailed Outstanding Table
    if summary.outstanding_invoices:
        console.print("\n[bold cyan]Outstanding Invoices (Accounts Receivable):[/bold cyan]")
        ar_table = Table(box=None, pad_edge=False)
        ar_table.add_column("Invoice #", style="bold")
        ar_table.add_column("Period")
        ar_table.add_column("Issue Date")
        ar_table.add_column("Due Date")
        ar_table.add_column("Amount", justify="right")
        ar_table.add_column("Status")
        for inv in summary.outstanding_invoices:
            is_overdue = inv.due_date < summary.as_of
            status_style = "bold red" if is_overdue else "cyan"
            status_str = f"[{status_style}]OVERDUE[/{status_style}]" if is_overdue else "[cyan]sent[/cyan]"
            ar_table.add_row(inv.invoice_id, inv.period, str(inv.issue_date), str(inv.due_date), f"${inv.amount:,.2f}", status_str)
        console.print(ar_table)

    # Detailed Pending Table
    if summary.pending_invoices:
        console.print("\n[bold yellow]Pending Invoices (Queued to Send):[/bold yellow]")
        pen_table = Table(box=None, pad_edge=False)
        pen_table.add_column("Invoice #", style="bold")
        pen_table.add_column("Period")
        pen_table.add_column("Send Date")
        pen_table.add_column("Due Date")
        pen_table.add_column("Amount", justify="right")
        pen_table.add_column("Status")
        for inv in summary.pending_invoices:
            is_ready = inv.issue_date <= summary.as_of
            status_str = "[bold red]READY TO SEND[/bold red]" if is_ready else "[yellow]pending[/yellow]"
            pen_table.add_row(inv.invoice_id, inv.period, str(inv.issue_date), str(inv.due_date), f"${inv.amount:,.2f}", status_str)
        console.print(pen_table)

    # Detailed Paid Table (Last 12 Months)
    if summary.paid_invoices:
        console.print("\n[bold green]Paid Invoices (Last 12 Months):[/bold green]")
        paid_table = Table(box=None, pad_edge=False)
        paid_table.add_column("Invoice #", style="bold")
        paid_table.add_column("Period")
        paid_table.add_column("Issue Date")
        paid_table.add_column("Amount", justify="right")
        paid_table.add_column("Path", style="dim")
        for inv in summary.paid_invoices[:12]:
            paid_table.add_row(inv.invoice_id, inv.period, str(inv.issue_date), f"${inv.amount:,.2f}", inv.file_path)
        console.print(paid_table)


@invoice.command("process-due")
@click.option("--date", "target_date", default=None, help="Target date YYYY-MM-DD. Defaults to today.")
@click.option("--dry-run", is_flag=True, help="Scan and preview due invoices without sending.")
@click.option("--no-stripe", is_flag=True, help="Do not create Stripe Checkout session.")
def invoice_process_due(target_date: str | None, dry_run: bool, no_stripe: bool) -> None:
    """Scan and dispatch pending invoices whose issue_date <= today."""
    service = DefaultInvoiceManager()
    parsed_date = date.fromisoformat(target_date) if target_date else None
    console.print(f"Scanning for due invoices as of [info]{parsed_date or date.today()}[/]...")

    results = service.process_due_invoices(
        target_date=parsed_date,
        dry_run=dry_run,
        with_stripe=not no_stripe,
    )
    if not results:
        console.print("[success]No pending invoices are due for dispatch.[/success]")
        return

    action_label = "Would dispatch" if dry_run else "Dispatched"
    for entry, msg in results:
        console.print(
            f"  {action_label} [bold]#{entry.invoice_id}[/] ({entry.period}) for [bold green]${entry.amount:,.2f}[/] [dim]({msg})[/]"
        )
    console.print(f"[success]Processed {len(results)} invoice(s).[/success]")


@invoice.command("journal")
@click.argument("company_id")
@click.argument("invoice_id")
@click.option("--paid", is_flag=True, help="Show payment transaction instead of issuance transaction.")
@click.option("--amount", default=None, help="Payment amount (if different from invoice total).")
def invoice_journal(company_id: str, invoice_id: str, paid: bool, amount: str | None) -> None:
    """Display the Beancount double-entry format for an invoice."""
    from src.invoice.mail import client_test_invoice

    invoice_obj = client_test_invoice(company_id, invoice_id=invoice_id)
    console.print("Nothing is posted when the invoice is emailed. This entry is recorded when it is paid.")
    if paid and amount:
        output = format_invoice_paid_beancount(invoice_id, company_id, Decimal(amount), date.today())
    else:
        output = format_invoice_paid_beancount(
            invoice_id,
            company_id,
            invoice_obj.subtotal,
            date.today(),
            invoice=invoice_obj,
        )
    console.print(output, markup=False, emoji=False)


@invoice.command("send")
@click.argument("company_id")
@click.option("--dry-run", is_flag=True, help="Preview without sending email or archiving.")
@click.option("--invoice-id", default=None, help="Explicit invoice ID to send. Defaults to pending invoice.")
def invoice_send(company_id: str, dry_run: bool, invoice_id: str | None) -> None:
    """Send a pending invoice to the client's configured recipients (with CC and automatic BCC)."""
    from src.invoice.generator import generate_invoice_pdf
    from src.invoice.mail import client_live_invoice, send_invoice_email
    from src.invoice.settings import INVOICE_FROM_EMAIL

    issued_on = date.today()
    if dry_run:
        invoice_obj, to_emails, cc_emails, bcc_emails = client_live_invoice(company_id, invoice_id=invoice_id)
        scheduled = invoice_obj.issue_date
        invoice_obj = invoice_obj.model_copy(update={"issue_date": issued_on})
    else:
        from src.invoice.client_store import TomlClientDirectory

        scheduled = TomlClientDirectory().set_issue_date(company_id, issued_on)
        invoice_obj, to_emails, cc_emails, bcc_emails = client_live_invoice(company_id, invoice_id=invoice_id)
    target_to = to_emails[0] if to_emails else invoice_obj.client_email

    console.print(f"\n[bold]Dispatching Invoice #{invoice_obj.invoice_id} for {invoice_obj.client_name}[/bold]")
    if scheduled and scheduled != issued_on:
        verb = "Would set" if dry_run else "Set"
        console.print(f"  Issue Date:  {issued_on} ({verb} from {scheduled})")
    else:
        console.print(f"  Issue Date:  {invoice_obj.issue_date}")
    console.print(f"  Due Date:    {invoice_obj.due_date}")
    if invoice_obj.service_period:
        console.print(f"  Coverage:    {invoice_obj.service_period}")
    console.print(f"  Terms:       {invoice_obj.payment_terms}")
    console.print(f"  Total Due:   [bold green]${invoice_obj.subtotal:,.2f}[/bold green]")
    console.print(f"  To:          [info]{target_to}[/info]")
    if cc_emails:
        console.print(f"  Cc:          [info]{', '.join(cc_emails)}[/info]")
    if bcc_emails:
        console.print(f"  Bcc:         [info]{', '.join(bcc_emails)}[/info]")
    if invoice_obj.payment_methods:
        console.print(f"  Payment:     {', '.join(invoice_obj.payment_methods)}")

    if dry_run:
        console.print("\n[yellow]DRY RUN complete — no email sent and no files archived.[/yellow]\n")
        return

    pdf_bytes = generate_invoice_pdf(invoice_obj)
    message_id = send_invoice_email(
        invoice_obj,
        to_email=target_to,
        from_email=INVOICE_FROM_EMAIL,
        cc_emails=cc_emails,
        bcc_emails=bcc_emails,
    )
    console.print(f"\n[success]Invoice #{invoice_obj.invoice_id} sent successfully![/success] [dim]Message-ID: {message_id}[/dim]")

    service = DefaultInvoiceManager()
    sent_path = service.mark_sent(company_id, invoice_obj.invoice_id, pdf_bytes=pdf_bytes, invoice_obj=invoice_obj)
    console.print(f"  Archived to: [dim]{sent_path}[/dim]\n")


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
@click.option("--date", "paid_date", default=None, help="Payment receipt date YYYY-MM-DD. Defaults to today.")
def invoice_mark_paid(company_id: str, invoice_id: str, paid_date: str | None) -> None:
    """Move an invoice from sent/ to paid/ and update its status in the registry."""
    parsed_date = date.fromisoformat(paid_date) if paid_date else None
    service = DefaultInvoiceManager()
    try:
        path = service.mark_paid(company_id, invoice_id, paid_date=parsed_date)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc

    p_str = f" on {parsed_date}" if parsed_date else ""
    console.print(f"Marked invoice [bold]#{invoice_id}[/] as [green]paid[/]{p_str} for [info]{company_id}[/]")
    console.print(f"  Moved to: [dim]{path}[/]")
