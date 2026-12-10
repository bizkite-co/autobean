"""CLI commands for viewing and filtering ledger transactions and balances."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import rich_click as click
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from src.cli.console import console
from src.ledger.service import DefaultLedgerService, LedgerFilter
from src.models.transaction import Transaction


def _format_transaction_accounts(txn: Transaction) -> str:
    """Format the primary legs of a transaction cleanly."""
    if not txn.postings:
        return ""
    if len(txn.postings) == 2:
        return f"{txn.postings[0].account.to_string()} -> {txn.postings[1].account.to_string()}"
    return ", ".join(p.account.to_string() for p in txn.postings[:2]) + (
        f" (+{len(txn.postings) - 2})" if len(txn.postings) > 2 else ""
    )


def _format_transaction_amount(txn: Transaction) -> Text:
    """Compute and format the representative net amount for the transaction."""
    if not txn.postings:
        return Text("—", style="dim")

    # The bank deposit is the amount the user was paid. A receivable is not cash.
    bank_postings = [p for p in txn.postings if p.account.to_string().startswith("Assets:Bank")]
    asset_postings = [p for p in txn.postings if p.account.root == "Assets"]
    if bank_postings:
        primary = bank_postings[0]
    elif asset_postings:
        primary = asset_postings[0]
    else:
        primary = txn.postings[0]

    num = primary.units.number
    curr = primary.units.currency
    formatted = f"{num:,.2f} {curr}"

    if num > 0:
        return Text(f"+{formatted}", style="bold green")
    elif num < 0:
        return Text(formatted, style="bold red")
    return Text(formatted, style="dim")


@click.group(invoke_without_command=True)
@click.pass_context
@click.option("--limit", "-n", default=50, show_default=True, type=int, help="Maximum transactions to show.")
@click.option("--query", "-q", default=None, help="Filter by keyword (payee, narration, tag, account).")
@click.option("--account", "-a", default=None, help="Filter by account prefix (e.g. Assets:Bank).")
@click.option("--since", default=None, help="Only show transactions on or after YYYY-MM-DD.")
@click.option("--until", default=None, help="Only show transactions on or before YYYY-MM-DD.")
def ledger(
    ctx: click.Context,
    limit: int,
    query: str | None,
    account: str | None,
    since: str | None,
    until: str | None,
) -> None:
    """View and query the general transaction ledger."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(
            ledger_list,
            limit=limit,
            query=query,
            account=account,
            since=since,
            until=until,
        )


@ledger.command("list")
@click.option("--limit", "-n", default=50, show_default=True, type=int, help="Maximum transactions to show.")
@click.option("--query", "-q", default=None, help="Filter by keyword (payee, narration, tag, account).")
@click.option("--account", "-a", default=None, help="Filter by account prefix (e.g. Assets:Bank).")
@click.option("--since", default=None, help="Only show transactions on or after YYYY-MM-DD.")
@click.option("--until", default=None, help="Only show transactions on or before YYYY-MM-DD.")
def ledger_list(
    limit: int,
    query: str | None,
    account: str | None,
    since: str | None,
    until: str | None,
) -> None:
    """List transactions in reverse-chronological order."""
    service = DefaultLedgerService()
    filter_spec = LedgerFilter(
        query=query,
        account_prefix=account,
        start_date=date.fromisoformat(since) if since else None,
        end_date=date.fromisoformat(until) if until else None,
        limit=limit,
    )
    txns = service.get_transactions(filter_spec)

    if not txns:
        console.print("No transactions found matching filter criteria.", style="warning")
        return

    table = Table(
        title=f"General Ledger ({len(txns)} transactions)",
        box=None,
        pad_edge=False,
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Date", style="dim", width=12)
    table.add_column("Payee", style="bold", width=22)
    table.add_column("Narration", width=30)
    table.add_column("Accounts", style="dim")
    table.add_column("Amount", justify="right", width=16)

    for txn in txns:
        table.add_row(
            txn.date.isoformat(),
            txn.payee or "—",
            txn.narration or "—",
            Text(_format_transaction_accounts(txn), style="dim"),
            _format_transaction_amount(txn),
        )

    console.print(table)


@ledger.command("balances")
def ledger_balances() -> None:
    """Show aggregated balances for all accounts across the ledger."""
    service = DefaultLedgerService()
    balances = service.get_account_balances()

    if not balances:
        console.print("No accounts or transactions found.", style="warning")
        return

    table = Table(
        title="Account Balances",
        box=None,
        pad_edge=False,
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Account", style="bold")
    table.add_column("Balance", justify="right")

    for acct, amt in balances.items():
        style = "green" if amt.number > 0 else "red" if amt.number < 0 else "dim"
        table.add_row(Text(acct, style="bold"), Text(f"{amt.number:,.2f} {amt.currency}", style=style))


    console.print(table)
