"""Match one cleared deposit to one open invoice.

The rule is exact. A fuzzy match does not settle an invoice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.importers.identity import normalize_text

EARLY_DAYS = 5
RULE = "exact-unique-v1"


@dataclass(frozen=True)
class OpenInvoice:
    client_id: str
    invoice_id: str
    issue_date: date
    amount: Decimal
    currency: str
    aliases: tuple[str, ...]
    credits: tuple[tuple[str, Decimal], ...] = ()


@dataclass(frozen=True)
class Deposit:
    plaid_id: str
    posted: date
    amount: Decimal
    currency: str
    payee: str
    narration: str
    pending: bool
    invoice_id: str


@dataclass(frozen=True)
class Decision:
    """One deposit. ``invoice`` is set only when the rule has a single answer."""

    deposit: Deposit
    invoice: OpenInvoice | None
    reason: str
    alias: str = ""


def match_deposits(
    deposits: list[Deposit],
    invoices: list[OpenInvoice],
    *,
    early_days: int = EARLY_DAYS,
) -> list[Decision]:
    """Return a decision for every cleared deposit that names a client."""
    decisions: list[Decision] = []
    for deposit in deposits:
        if deposit.pending or deposit.amount <= 0 or not deposit.plaid_id:
            continue
        if deposit.invoice_id:
            continue
        touched = [invoice for invoice in invoices if _alias(deposit, invoice)]
        if not touched:
            continue
        amount_hits = [invoice for invoice in touched if _cents(invoice.amount) == _cents(deposit.amount)]
        dated = [invoice for invoice in amount_hits if _within_window(deposit, invoice, early_days)]
        if len(dated) == 1:
            alias = _alias(deposit, dated[0])
            decisions.append(Decision(deposit, dated[0], "unique exact match", alias))
            continue
        if len(dated) > 1:
            decisions.append(Decision(deposit, None, "more than one open invoice has this amount"))
            continue
        if amount_hits:
            decisions.append(
                Decision(deposit, None, f"deposit is more than {early_days} days before every matching invoice")
            )
            continue
        decisions.append(Decision(deposit, None, "no open invoice has this amount"))
    return decisions


def _cents(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"))


def _within_window(deposit: Deposit, invoice: OpenInvoice, early_days: int) -> bool:
    earliest = invoice.issue_date - timedelta(days=early_days)
    return deposit.posted >= earliest


def _alias(deposit: Deposit, invoice: OpenInvoice) -> str:
    text = normalize_text(f"{deposit.payee} {deposit.narration}")
    for alias in invoice.aliases:
        token = normalize_text(alias)
        if len(token) >= 3 and token in text:
            return alias
    return ""
