"""Record income on the deposit date. An emailed invoice is not a ledger entry."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from src.importers.identity import normalize_text
from src.reconcile.journal import (
    ParsedTxn,
    block_hash,
    complete_deposit,
    drop_invoice_entries,
    parse_transactions,
    replace_receivable,
)
from src.reconcile.log import record_id, write_record

RULE = "cash-basis-v1"


@dataclass(frozen=True)
class CashChange:
    action: str
    invoice_id: str
    plaid_id: str
    amount: Decimal
    ledger_file: str
    before_sha256: str
    after_sha256: str
    reason: str


def correct_texts(
    invoice_text: str,
    plaid_texts: dict[str, str],
) -> tuple[str, dict[str, str], list[CashChange]]:
    """Move income onto the bank deposit and drop the receivable entries.

    A second call on the result returns the same text and no changes.
    """
    invoice_lines = invoice_text.splitlines(keepends=True)
    issuances: dict[str, tuple[ParsedTxn, tuple[tuple[str, Decimal], ...]]] = {}
    payments: dict[str, tuple[ParsedTxn, Decimal]] = {}
    for txn in parse_transactions(invoice_text):
        invoice_id = txn.metadata.get("invoice_id", "")
        if not invoice_id or "plaid_id" in txn.metadata:
            continue
        bank = _bank_amount(txn.postings)
        receivable = any(
            account.startswith("Assets:AccountsReceivable") for account, _amount, _currency in txn.postings
        )
        if bank is None and receivable:
            issuances[invoice_id] = (txn, _credits(txn.postings))
        elif bank is not None:
            payments[invoice_id] = (txn, bank)

    deposits: list[tuple[str, ParsedTxn]] = []
    for name, text in plaid_texts.items():
        for txn in parse_transactions(text):
            if txn.metadata.get("plaid_id") and _bank_amount(txn.postings) is not None:
                deposits.append((name, txn))

    updated = dict(plaid_texts)
    changes: list[CashChange] = []
    drop_issuance: set[str] = set()
    drop_payment: set[str] = set()
    linked = {txn.metadata["invoice_id"]: (name, txn) for name, txn in deposits if txn.metadata.get("invoice_id")}

    for invoice_id, (issued, credits) in issuances.items():
        if invoice_id in linked:
            name, deposit = linked[invoice_id]
            plaid_id = deposit.metadata["plaid_id"]
            result = replace_receivable(updated[name], plaid_id, credits)
            if result is not None:
                updated[name], before, after = result
                changes.append(
                    CashChange(
                        "restate",
                        invoice_id,
                        plaid_id,
                        _bank_amount(deposit.postings) or Decimal("0"),
                        name,
                        before,
                        after,
                        "Income is recorded on the deposit. The receivable was removed.",
                    )
                )
            drop_issuance.add(invoice_id)
            if invoice_id in payments:
                drop_payment.add(invoice_id)
            continue
        if invoice_id in payments:
            paid, amount = payments[invoice_id]
            if sum((credit for _account, credit in credits), Decimal("0")) != amount:
                continue
            candidates = _unlinked_deposits(deposits, amount, normalize_text(paid.payee))
            if len(candidates) != 1:
                continue
            name, deposit = candidates[0]
            plaid_id = deposit.metadata["plaid_id"]
            result = complete_deposit(
                updated[name],
                plaid_id,
                invoice_id=invoice_id,
                reconciliation_id=record_id("cash", plaid_id),
                credits=credits,
            )
            if result is None:
                continue
            updated[name], before, after = result
            changes.append(
                CashChange(
                    "attach",
                    invoice_id,
                    plaid_id,
                    amount,
                    name,
                    before,
                    after,
                    "The invoice file repeated the bank deposit. Income is now on the Plaid row.",
                )
            )
            drop_issuance.add(invoice_id)
            drop_payment.add(invoice_id)
            continue
        drop_issuance.add(invoice_id)
        changes.append(
            CashChange(
                "drop",
                invoice_id,
                "",
                sum((credit for _account, credit in credits), Decimal("0")),
                "",
                block_hash(issued.block(invoice_lines)),
                "",
                "The invoice was emailed and has not been paid. No ledger amount is recorded.",
            )
        )

    return drop_invoice_entries(invoice_text, drop_issuance, payment_ids=drop_payment), updated, changes


def apply_cash_basis(ledger: Path, home: Path) -> list[CashChange]:
    """Rewrite the book once and append a new reconciliation file per change."""
    invoice_path = ledger / "invoices.beancount"
    invoice_text = invoice_path.read_text(encoding="utf-8") if invoice_path.is_file() else ""
    plaid_texts: dict[str, str] = {}
    for path in sorted(ledger.rglob("*.beancount")):
        if path.resolve() == invoice_path.resolve():
            continue
        body = path.read_text(encoding="utf-8")
        if "plaid_id:" in body:
            plaid_texts[str(path)] = body
    new_invoice, new_plaid, changes = correct_texts(invoice_text, plaid_texts)
    if not new_invoice.strip():
        new_invoice = (
            ";; Cash basis. Sending an invoice does not post here.\n"
            ";; Income is recorded on the bank deposit when the invoice is paid.\n"
        )
    if new_invoice != invoice_text and invoice_path.parent.is_dir():
        invoice_path.write_text(new_invoice, encoding="utf-8")
    for name, body in new_plaid.items():
        if body != plaid_texts.get(name):
            Path(name).write_text(body, encoding="utf-8")
    created_at = datetime.now(UTC).isoformat()
    for change in changes:
        identity = record_id("cash", change.plaid_id) if change.plaid_id else record_id("drop", change.invoice_id)
        write_record(
            home,
            {
                "id": identity,
                "schema_version": 1,
                "created_at": created_at,
                "rule": RULE,
                "action": change.action,
                "outcome": "applied",
                "plaid_id": change.plaid_id,
                "invoice_id": change.invoice_id,
                "amount": format(change.amount, ".2f"),
                "currency": "USD",
                "reason": change.reason,
                "book": str(home),
                "ledger_file": change.ledger_file,
                "before_sha256": change.before_sha256,
                "after_sha256": change.after_sha256,
            },
        )
    return changes


def _credits(postings: tuple[tuple[str, Decimal, str], ...]) -> tuple[tuple[str, Decimal], ...]:
    return tuple((account, -amount) for account, amount, _currency in postings if amount < 0)


def _bank_amount(postings: tuple[tuple[str, Decimal, str], ...]) -> Decimal | None:
    for account, amount, _currency in postings:
        if account.startswith("Assets:Bank") and amount > 0:
            return amount
    return None


def _unlinked_deposits(
    deposits: list[tuple[str, ParsedTxn]],
    amount: Decimal,
    payee: str,
) -> list[tuple[str, ParsedTxn]]:
    found: list[tuple[str, object]] = []
    if len(payee) < 3:
        return found
    for name, txn in deposits:
        if txn.metadata.get("invoice_id") or txn.metadata.get("plaid_pending", "False") != "False":
            continue
        bank = _bank_amount(txn.postings)
        blob = normalize_text(f"{txn.payee} {txn.narration}")
        if bank == amount and payee in blob:
            found.append((name, txn))
    return found
