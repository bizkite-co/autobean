import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import rich.box as rich_box_module
import rich_click as click
from rich.box import Box

from src.adapters.plaid_source import PlaidClientFactory
from src.books import ledger_dir
from src.cli.archive import sync_cmd
from src.cli.clients import register as register_clients
from src.cli.console import console
from src.cli.plaid import plaid_group, run_plaid_sync
from src.cli.stores import LocalCursorStore, LocalDedupStore
from src.orchestrator.sync import PlaidSyncOrchestrator, SyncResult

# Register a no-border box for borderless help output
rich_box_module.EMPTY = Box("    \n    \n    \n    \n    \n    \n    \n    \n")  # type: ignore[attr-defined]
click.rich_click.STYLE_OPTIONS_PANEL_BOX = "EMPTY"
click.rich_click.STYLE_COMMANDS_PANEL_BOX = "EMPTY"
click.rich_click.STYLE_ERRORS_PANEL_BOX = "EMPTY"
click.rich_click.STYLE_OPTIONS_PANEL_PADDING = (0, 0)
click.rich_click.STYLE_COMMANDS_PANEL_PADDING = (0, 0)
click.rich_click.MAX_WIDTH = 88




def _parse_csv(source: str, filepath: str) -> list[Any]:
    from src.importers.amex import parse_amex_csv
    from src.importers.chase import parse_chase_csv

    parsers = {"chase": parse_chase_csv, "amex": parse_amex_csv}
    parser = parsers.get(source)
    if parser is None:
        console.print(f"Unknown source: [warning]{source}[/]", style="error")
        sys.exit(1)

    transactions = parser(filepath)
    if not transactions:
        console.print("  No transactions found.", style="warning")
        return []

    return transactions


def _write_csv_journal(source: str, transactions: list[Any]) -> str:
    import datetime as dt

    from src.adapters.beancount_target import format_transactions

    journal = format_transactions(transactions)
    date_str = dt.datetime.now(dt.UTC).strftime("%Y/%m/%d")
    key = f"{date_str}/{source}.beancount"
    path = ledger_dir() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(journal)
    return str(path)


def _detect_csv_source(filepath: Path) -> str | None:
    import csv

    with open(filepath, newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            return None
        headers = {h.strip() for h in reader.fieldnames}

        from src.importers.amex import (
            _DETAILED_HEADERS,
            _NEW2_HEADERS,
            _STANDARD_HEADERS,
        )
        from src.importers.chase import (
            _CHECKING_HEADERS,
            _CHECKING_SHORT_HEADERS,
            _CREDIT_HEADERS,
        )

        if _CREDIT_HEADERS.issubset(headers):
            return "chase"
        if _CHECKING_HEADERS.issubset(headers) or _CHECKING_SHORT_HEADERS.issubset(headers):
            return "chase"
        if _STANDARD_HEADERS.issubset(headers):
            return "amex"
        if _DETAILED_HEADERS.issubset(headers):
            return "amex"
        if _NEW2_HEADERS.issubset(headers):
            return "amex"

    return None


@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx: click.Context) -> None:
    if ctx.invoked_subcommand is None:
        print(cli.get_help(ctx), end="")



@cli.command(name="import")
@click.argument("source", type=click.Choice(["chase", "amex", "intuit"]))
@click.argument("file", type=click.Path(exists=True))
def import_cmd(source: str, file: str) -> None:
    """Import a bank CSV or an Intuit QuickBooks download into the ledger."""
    if source == "intuit":
        from src.importers.intuit import import_intuit

        result = import_intuit(Path(file), ledger_dir())
        console.print(
            f"  [success]{result.written} written[/], "
            f"{result.already_imported} already imported, "
            f"{result.duplicates_in_source} duplicates in the download, "
            f"{result.undated} undated → [dim]{result.path}[/]"
        )
        return
    if source == "chase":
        import re

        from src.importers.chase import import_chase_csv

        mask = ""
        found = re.search(r"Chase(\d{4})", Path(file).name)
        if found:
            mask = found.group(1)
        result = import_chase_csv(Path(file), ledger_dir(), account_mask=mask)
        console.print(
            f"  [success]{result.written} written[/], "
            f"{result.already_imported} already in the ledger, "
            f"{result.read} in the file → [dim]{result.path}[/]"
        )
        return
    console.print(f"Importing [info]{source}[/] CSV: [dim]{file}[/]")
    transactions = _parse_csv(source, file)
    path = _write_csv_journal(source, transactions)
    console.print(f"  [success]+{len(transactions)} transactions[/] → [dim]{path}[/]")


@cli.command()
def run() -> None:
    """Run all sources (Plaid + CSV imports)."""
    console.print("Plaid sync...", style="info")
    run_plaid_sync()
    console.print("\nCSV imports...", style="info")
    inbox = Path("inbox")
    if not inbox.exists():
        console.print("No [warning]inbox/[/] directory found — skipping.", style="dim")
        return
    csv_files = sorted(inbox.glob("*.csv"))
    if not csv_files:
        console.print("No CSV files found in [warning]inbox/[/].", style="dim")
        return
    for csv_file in csv_files:
        source = _detect_csv_source(csv_file)
        if source is None:
            console.print(
                f"  Skipping [warning]{csv_file.name}[/] — unrecognized format.",
                style="dim",
            )
            continue
        console.print(f"  Importing [info]{source}[/]: [dim]{csv_file.name}[/]")
        transactions = _parse_csv(source, str(csv_file))
        path = _write_csv_journal(source, transactions)
        console.print(f"    [success]+{len(transactions)} transactions[/] → [dim]{path}[/]")
        csv_file.unlink()
        console.print(f"    Removed [dim]{csv_file.name}[/] from inbox.")


@cli.command()
def check() -> None:
    """Validate the ledger with bean-check."""
    ledger_file = ledger_dir() / "main.beancount"
    if not ledger_file.exists():
        console.print(f"Ledger not found: [warning]{ledger_file}[/]", style="error")
        sys.exit(1)
    result = subprocess.run(["bean-check", str(ledger_file)], capture_output=True, text=True)
    if result.returncode == 0:
        console.print("Ledger is valid.", style="success")
    else:
        console.print(result.stdout)
        console.print(result.stderr, style="error")
        sys.exit(result.returncode)


@cli.command("send-test")
@click.argument("client_id", required=False)
@click.option("--to", "to_email", default=None, help="Recipient email. Defaults to test@bizkite.net.")
@click.option("--pdf", is_flag=True, help="Render PDF only without sending email.")
@click.option("--output", "output_file", default=None, help="Save the PDF to this path.")
@click.option("--stripe", is_flag=True, help="Create and attach a hosted Stripe Checkout link.")
@click.option("--mark-sent", is_flag=True, help="Archive invoice descriptor and PDF into invoices/sent/.")
def send_test(
    client_id: str | None,
    to_email: str | None,
    pdf: bool,
    output_file: str | None,
    stripe: bool,
    mark_sent: bool = False,
) -> None:
    """Email a sample invoice (or specific client invoice) to the configured test recipient."""
    from pathlib import Path

    from src.invoice.generator import generate_invoice_pdf
    from src.invoice.mail import client_test_invoice, send_invoice_email, test_invoice
    from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_TEST_TO_EMAIL

    target_email = to_email or INVOICE_TEST_TO_EMAIL

    if client_id:
        invoice = client_test_invoice(client_id, to_email=target_email)
    else:
        invoice = test_invoice().model_copy(update={"client_email": target_email})

    if stripe:
        from src.invoice.stripe_checkout import attach_checkout_session
        invoice = attach_checkout_session(invoice)
        console.print(f"Created Stripe Checkout Session: [info]{invoice.pay_url}[/]")

    if pdf or output_file:
        pdf_bytes = generate_invoice_pdf(invoice)
        out_path = Path(output_file or f"{client_id or 'test'}-invoice.pdf")
        out_path.write_bytes(pdf_bytes)
        console.print(f"Rendered invoice PDF for [info]{invoice.client_name}[/] to [success]{out_path}[/]")
        if pdf and not to_email:
            return

    message_id = send_invoice_email(invoice, to_email=target_email, from_email=INVOICE_FROM_EMAIL)
    console.print(f"Sent {invoice.client_name} test invoice to [info]{target_email}[/] [dim]{message_id}[/]")

    if mark_sent and client_id:
        from src.invoice.service import DefaultInvoiceManager

        service = DefaultInvoiceManager()
        sent_pdf_bytes = generate_invoice_pdf(invoice)
        sent_path = service.mark_sent(client_id, invoice.invoice_id, pdf_bytes=sent_pdf_bytes)
        console.print(f"Archived sent invoice descriptor & PDF to [info]{sent_path.parent}[/]")


@cli.command("mail-audit")
@click.option("--sender", default=None, help="From address. Defaults to the invoice From address.")
@click.option("--recipient", default=None, help="Recipient. Defaults to the test recipient.")
@click.option("--days", default=3, show_default=True, type=click.IntRange(1, 10))
@click.option("--subject", default=None, help="Only trace messages with this subject.")
def mail_audit(sender: str | None, recipient: str | None, days: int, subject: str | None) -> None:
    """Trace a sent invoice in Exchange Online."""
    from src.invoice.mail_audit import audit_mail
    from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_TEST_TO_EMAIL

    report = audit_mail(
        sender=sender or INVOICE_FROM_EMAIL,
        recipient=recipient or INVOICE_TEST_TO_EMAIL,
        days=days,
        subject=subject,
    )
    console.print(report)


register_clients(cli)
cli.add_command(plaid_group)
from src.cli.invoices import invoice
cli.add_command(invoice)
from src.cli.ledger import ledger
cli.add_command(ledger)
from src.cli.reconcile import reconcile_group
cli.add_command(reconcile_group)
cli.add_command(sync_cmd)
from src.cli.mail import mail
cli.add_command(mail)



@cli.command("log")
@click.option("--date", "day", default=None, help="Local day YYYY-MM-DD. Defaults to today.")
def activity_log(day: str | None) -> None:
    """Show one day of the structured activity log."""
    from datetime import date

    from src.activity import read_activity

    when = date.fromisoformat(day) if day else None
    rows = read_activity(when)
    if not rows:
        console.print("No activity recorded for that day.", style="dim")
        return
    for row in rows:
        console.print(f"{row.get('timestamp', '')}  {row.get('message', '')}", markup=False, emoji=False)


@cli.command()
def tui() -> None:
    """Open the Autobean terminal UI."""
    from src.cli.tui import AutobeanApp

    AutobeanApp().run()


def main() -> None:
    """Console script for `ab` and `abean`."""
    prog = Path(sys.argv[0]).name
    if prog not in {"ab", "abean"}:
        prog = "ab"
    cli(prog_name=prog)


if __name__ == "__main__":
    main()
