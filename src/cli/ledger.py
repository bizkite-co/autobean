"""CLI commands for viewing and filtering ledger transactions and balances."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import rich_click as click
from rich.console import RenderableType
from rich.markup import escape
from rich.table import Table
from rich.text import Text
from verkit.theme import DEFAULT as theme

from src.cli.console import console
from src.vendors.bills import parse_bill_summary
from src.ledger.service import DefaultLedgerService, LedgerFilter
from src.models.transaction import Posting, Transaction


# "-10,000.00". A wider amount keeps its extra digits and its decimal shifts.
_AMOUNT_WIDTH = 10


def format_amount(number: Decimal, currency: str = "USD") -> str:
    """Format a money amount. USD omits the code. Decimals line up through 10,000.00."""
    text = f"{number:,.2f}".rjust(_AMOUNT_WIDTH)
    if currency != "USD":
        return f"{text} {currency}"
    return text


def account_masks(records: list[dict[str, object]]) -> dict[str, str]:
    """Map a Plaid account id to the bank account number stored for it."""
    masks: dict[str, str] = {}
    for record in records:
        details = record.get("account_details")
        if not isinstance(details, list):
            continue
        for detail in details:
            if not isinstance(detail, dict):
                continue
            account_id = str(detail.get("account_id") or "").strip()
            mask = str(detail.get("mask") or "").strip()
            if account_id and mask:
                masks[account_id] = mask
    return masks


def account_number(txn: Transaction, masks: dict[str, str] | None = None) -> str:
    """The bank account number for this row, when one is known."""
    mask = txn.metadata.get("account-mask", "").strip()
    if mask:
        return mask
    account_id = txn.metadata.get("plaid_account_id", "").strip()
    if account_id and masks:
        return masks.get(account_id, "")
    return ""


def posting_label(txn: Transaction, posting: Posting, masks: dict[str, str] | None = None) -> str:
    """Beancount account plus the account number. The number is not replaced by an alias."""
    name = posting.account.to_string()
    number = account_number(txn, masks)
    if not number or number in name or posting is not _numbered_posting(txn):
        return name
    return f"{name} {number}"


def transaction_facts(txn: Transaction) -> list[tuple[str, str]]:
    """Ids and other stored fields. Secrets are not transaction fields."""
    return sorted(
        (key, value)
        for key, value in txn.metadata.items()
        if value and not any(word in key.lower() for word in ("token", "secret", "password"))
    )


_BILL_SHOWN = {"vendor-bill", "bill-lines", "bill-line", "bill-mail"}
_BILL_TERM = re.compile(r"^(?P<item>.+?) (?P<term>\d+ years?) (?P<amount>[0-9][0-9,]*\.\d{2})$")
_BILL_AMOUNT = re.compile(r"^(?P<item>.+?) (?P<amount>[0-9][0-9,]*\.\d{2})$")


def bill_items(value: str) -> tuple[str, ...]:
    """The ``bill-lines`` collection. A legacy ``bill-line`` value is separated by `` | ``."""
    text = value.replace(" | ", "\n")
    return tuple(part.strip() for part in text.splitlines() if part.strip())


def bill_rows(value: str) -> tuple[tuple[str, str, str], ...]:
    """One ``(item, term, amount)`` row for each product in the bill-lines collection."""
    rows: list[tuple[str, str, str]] = []
    for part in bill_items(value):
        termed = _BILL_TERM.match(part)
        if termed:
            rows.append((termed.group("item"), termed.group("term"), termed.group("amount")))
            continue
        priced = _BILL_AMOUNT.match(part)
        if priced:
            item = priced.group("item")
            if item.casefold() == "bill":
                item = "Total"
            rows.append((item, "", priced.group("amount")))
            continue
        rows.append((part, "", ""))
    return tuple(rows)


_MONEY_VALUE = re.compile(r"^\$?\s*([0-9][0-9,]*\.\d{2})$")
_LABEL = "grey70"
_HEADING = "bold cyan"
_DETAIL_INLINE = 48


@dataclass(frozen=True)
class _PreviewRow:
    """One preview line. An amount sits in the shared money column."""

    label: str
    detail: str = ""
    amount: str = ""
    amount_style: str = ""
    label_style: str = _LABEL
    heading: bool = False


def transaction_preview_text(
    txn: Transaction,
    masks: dict[str, str] | None = None,
    bill_text: str = "",
) -> str:
    """Plain transaction detail. Money shares one decimal column."""
    return _rows_to_text(_preview_rows(txn, masks, bill_text))


def transaction_preview(
    txn: Transaction,
    masks: dict[str, str] | None = None,
    bill_text: str = "",
) -> RenderableType:
    """The Plaid charge in one section, and the bill email in another."""
    return _preview_table(_preview_rows(txn, masks, bill_text))


def _preview_rows(
    txn: Transaction,
    masks: dict[str, str] | None,
    bill_text: str,
) -> tuple[_PreviewRow, ...]:
    plaid = any(key.startswith("plaid_") for key in txn.metadata)
    rows = [_PreviewRow("Plaid transaction" if plaid else "Transaction", label_style=_HEADING, heading=True)]
    rows.append(_PreviewRow("Date", txn.date.isoformat()))
    if txn.payee:
        rows.append(_PreviewRow("Payee", txn.payee))
    if txn.narration and txn.narration != txn.payee:
        rows.append(_PreviewRow("Narration", txn.narration))
    for posting in txn.postings:
        number = posting.units.number
        rows.append(
            _PreviewRow(
                "Account",
                posting_label(txn, posting, masks),
                _amount_text(number, posting.units.currency),
                _amount_style(number),
            )
        )
        if posting.flag:
            rows.append(_PreviewRow("Flag", posting.flag))
        for key, value in sorted(posting.metadata.items()):
            if value:
                rows.append(_PreviewRow(key, value))
    for key, value in transaction_facts(txn):
        if key not in _BILL_SHOWN:
            rows.append(_PreviewRow(key, value))
    bill = _bill_section_rows(txn, bill_text)
    if bill:
        rows.append(_PreviewRow("Bill Email", label_style=_HEADING, heading=True))
        rows.extend(bill)
    return tuple(rows)


def _bill_section_rows(txn: Transaction, bill_text: str) -> list[_PreviewRow]:
    """Every field and product that came from the vendor bill."""
    fields = parse_bill_summary(bill_text) if bill_text else ()
    products = bill_rows(txn.metadata.get("bill-lines") or txn.metadata.get("bill-line", ""))
    bill_id = txn.metadata.get("vendor-bill", "").strip()
    mail = txn.metadata.get("bill-mail", "").strip()
    if not fields and not products and not bill_id and not mail:
        return []
    emailed = _emailed_total(fields)
    bank = _bank_number(txn)
    differs = emailed is not None and bank is not None and abs(bank) != emailed
    rows: list[_PreviewRow] = []
    if bill_id:
        rows.append(_PreviewRow("Bill", bill_id))
    if mail:
        rows.append(_PreviewRow("Mail", mail))
    for label, value in fields:
        money = _MONEY_VALUE.match(value.strip())
        if money:
            number = Decimal(money.group(1).replace(",", ""))
            style = "bold yellow" if differs and label in {"Final Cost", "Initial Charge"} else _amount_style(number)
            rows.append(_PreviewRow(label, "", _amount_text(number), style))
            continue
        if value.strip().casefold() in {"n/a", "na"}:
            rows.append(_PreviewRow(label, "", "N/A", "dim"))
            continue
        rows.append(_PreviewRow(label, value.strip()))
    for item, term, amount in products:
        if not amount:
            rows.append(_PreviewRow(item, term, label_style=""))
            continue
        number = Decimal(amount.replace(",", ""))
        rows.append(_PreviewRow(item, term, _amount_text(number), _amount_style(number), label_style=""))
    return rows


def _amount_text(number: Decimal, currency: str = "USD") -> str:
    text = f"{number:,.2f}"
    if currency != "USD":
        return f"{text} {currency}"
    return text


def _amount_style(number: Decimal) -> str:
    if number > 0:
        return "bold green"
    if number < 0:
        return "bold red"
    return "dim"


def _rows_to_text(rows: tuple[_PreviewRow, ...]) -> str:
    body = [row for row in rows if not row.heading]
    label_width = max((len(row.label) for row in body), default=0)
    detail_width = max((len(row.detail) for row in body if len(row.detail) <= _DETAIL_INLINE), default=0)
    lines: list[str] = []
    for row in rows:
        if row.heading:
            if lines:
                lines.append("")
            lines.append(row.label)
            continue
        if len(row.detail) > _DETAIL_INLINE:
            lines.append(f"{row.label:<{label_width}}  {row.detail}")
            continue
        amount = row.amount.rjust(_AMOUNT_WIDTH) if row.amount else ""
        piece = f"{row.label:<{label_width}}  {row.detail:<{detail_width}}"
        if amount:
            piece = f"{piece}  {amount}"
        lines.append(piece.rstrip())
    return "\n".join(lines)


def _preview_table(rows: tuple[_PreviewRow, ...]) -> Table:
    table = Table(
        box=theme.table_box,
        padding=theme.table_padding,
        pad_edge=False,
        show_header=False,
    )
    table.add_column(no_wrap=True)
    table.add_column(overflow="fold")
    table.add_column(justify="right", no_wrap=True, min_width=_AMOUNT_WIDTH)
    for row in rows:
        label = Text(row.label, style=row.label_style or None)
        detail = Text(row.detail) if row.detail else ""
        amount = Text(row.amount, style=row.amount_style) if row.amount else ""
        table.add_row(label, detail, amount)
    return table


def _bank_number(txn: Transaction) -> Decimal | None:
    """The bank amount on this charge. A receivable is not the payment."""
    if not txn.postings:
        return None
    bank = [posting for posting in txn.postings if posting.account.to_string().startswith("Assets:Bank")]
    posting = bank[0] if bank else txn.postings[0]
    return posting.units.number


def _emailed_total(fields: tuple[tuple[str, str], ...]) -> Decimal | None:
    found: Decimal | None = None
    for label, value in fields:
        if label not in {"Final Cost", "Initial Charge"}:
            continue
        money = _MONEY_VALUE.match(value.strip())
        if money is None:
            continue
        amount = Decimal(money.group(1).replace(",", ""))
        if label == "Final Cost":
            return amount
        found = amount
    return found


def _numbered_posting(txn: Transaction) -> Posting | None:
    bank = [
        posting
        for posting in txn.postings
        if posting.account.to_string().startswith(("Assets:Bank", "Assets:Credit"))
    ]
    if len(bank) == 1:
        return bank[0]
    if len(txn.postings) == 1:
        return txn.postings[0]
    return None


def _format_transaction_accounts(txn: Transaction, masks: dict[str, str] | None = None) -> str:
    """Format the primary legs of a transaction cleanly."""
    if not txn.postings:
        return ""
    labels = [posting_label(txn, posting, masks) for posting in txn.postings]
    if len(labels) == 2:
        return f"{labels[0]} -> {labels[1]}"
    shown = ", ".join(labels[:2])
    if len(labels) > 2:
        return f"{shown} (+{len(labels) - 2})"
    return shown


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
    formatted = format_amount(num, primary.units.currency)

    if num > 0:
        return Text(formatted, style="bold green")
    if num < 0:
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
    from src.bank.store import AccountsStore

    masks = account_masks(AccountsStore().load_accounts())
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
    table.add_column("Amount")

    for txn in txns:
        table.add_row(
            txn.date.isoformat(),
            txn.payee or "—",
            txn.narration or "—",
            Text(_format_transaction_accounts(txn, masks), style="dim"),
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
    table.add_column("Balance")

    for acct, amt in balances.items():
        style = "green" if amt.number > 0 else "red" if amt.number < 0 else "dim"
        table.add_row(Text(acct, style="bold"), Text(format_amount(amt.number, amt.currency), style=style))


    console.print(table)
