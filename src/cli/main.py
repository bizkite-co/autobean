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
from src.cli.clients import register as register_clients
from src.cli.console import console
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

LEDGER_DIR = Path("ledger")
CONFIG_PATH = Path("config/accounts.json")
DATA_DIR = ".autobean"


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
    path = LEDGER_DIR / key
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


def _load_accounts() -> list[dict[str, Any]]:
    if not CONFIG_PATH.exists():
        console.print(f"Config not found: [warning]{CONFIG_PATH}[/]", style="error")
        console.print("Create a JSON file with an 'accounts' array.", style="info")
        sys.exit(1)
    data: dict[str, Any] = json.loads(CONFIG_PATH.read_text())
    return cast("list[dict[str, Any]]", data.get("accounts", []))


def _run_plaid_sync() -> None:
    client_id = os.environ.get("PLAID_CLIENT_ID")
    secret = os.environ.get("PLAID_SECRET")
    environment = os.environ.get("PLAID_ENVIRONMENT", "sandbox")

    if not client_id or not secret:
        console.print(
            "Set [warning]PLAID_CLIENT_ID[/] and [warning]PLAID_SECRET[/] environment variables.",
            style="error",
        )
        sys.exit(1)

    client = PlaidClientFactory.create_client(
        client_id=client_id,
        secret=secret,
        environment=environment,
    )

    cursor_store = LocalCursorStore(data_dir=DATA_DIR)
    dedup_store = LocalDedupStore(data_dir=DATA_DIR)

    orchestrator = PlaidSyncOrchestrator(
        plaid_client=client,
        cursor_store=cursor_store,
        dedup_store=dedup_store,
    )

    accounts = _load_accounts()
    if not accounts:
        console.print("No accounts configured.", style="warning")
        return

    for account in accounts:
        token = account["access_token"]
        console.print(f"Syncing [info]{token}[/]...")

        account_ids = account.get("account_ids", {})
        result = orchestrator.sync_all(
            [
                {
                    "access_token": token,
                    "account_ids": account_ids,
                }
            ]
        )[0]

        if result.new_transactions:
            path = _write_ledger(result)
            console.print(
                f"  [success]+{len(result.new_transactions)} new[/], "
                f"{len(result.modified_transactions)} modified → [dim]{path}[/]"
            )
        elif result.modified_transactions:
            path = _write_ledger(result)
            console.print(f"  {len(result.modified_transactions)} modified → [dim]{path}[/]")
        else:
            console.print("  No new transactions.", style="dim")


@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx: click.Context) -> None:
    if ctx.invoked_subcommand is None:
        print(cli.get_help(ctx), end="")


@cli.command()
def plaid() -> None:
    """Sync transactions from Plaid accounts."""
    _run_plaid_sync()
    console.print("[success]Done.[/]")


def _write_ledger(result: SyncResult) -> str:
    import datetime as dt

    from src.adapters.beancount_target import format_transactions

    entries = result.new_transactions + result.modified_transactions
    if not entries:
        return ""

    journal = format_transactions(entries)
    date_str = dt.datetime.now(dt.UTC).strftime("%Y/%m/%d")
    key = f"{date_str}/{_sanitize_token(result.access_token)}.beancount"
    path = LEDGER_DIR / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(journal)
    return str(path)


def _sanitize_token(token: str) -> str:
    return token.replace("/", "_").replace("\\", "_")


@cli.command(name="import")
@click.argument("source", type=click.Choice(["chase", "amex"]))
@click.argument("file", type=click.Path(exists=True))
def import_cmd(source: str, file: str) -> None:
    """Import a bank CSV file into the ledger."""
    console.print(f"Importing [info]{source}[/] CSV: [dim]{file}[/]")
    transactions = _parse_csv(source, file)
    path = _write_csv_journal(source, transactions)
    console.print(f"  [success]+{len(transactions)} transactions[/] → [dim]{path}[/]")


@cli.command()
def run() -> None:
    """Run all sources (Plaid + CSV imports)."""
    console.print("Plaid sync...", style="info")
    _run_plaid_sync()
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
    ledger_file = LEDGER_DIR / "main.beancount"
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
from src.cli.invoices import invoice
cli.add_command(invoice)
from src.cli.ledger import ledger
cli.add_command(ledger)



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
