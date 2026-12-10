"""Apply exact deposit matches and record each decision."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from src.books import autobean_home, ensure_book_environment, ledger_dir
from src.invoice.client_store import TomlClientDirectory, default_clients_dir
from src.invoice.journal import _beancount_account_slug, cash_credits
from src.invoice.registry import draft_invoice_document, get_client_invoices, get_client_invoices_dir
from src.invoice.service import DefaultInvoiceManager
from src.reconcile.journal import complete_deposit, parse_transactions, stamp_source
from src.reconcile.log import find_record, read_records, record_id, write_record
from src.reconcile.match import EARLY_DAYS, RULE, Decision, Deposit, OpenInvoice, match_deposits


@dataclass(frozen=True)
class Applied:
    decision: Decision
    record_path: Path
    paid: bool


def reconcile(
    *,
    home: Path | None = None,
    clients_root: Path | None = None,
    dry_run: bool = False,
    early_days: int = EARLY_DAYS,
) -> list[Applied]:
    """Link cleared deposits to open invoices and write one record per decision."""
    book = ensure_book_environment() if home is None else home
    root = clients_root or default_clients_dir()
    ledger = ledger_dir() if home is None else Path(home) / "ledger"
    if not dry_run:
        _stamp_existing_sources(ledger)
    deposits = _deposits(ledger)
    invoices = _open_invoices(root, deposits)
    decisions = match_deposits(deposits, invoices, early_days=early_days)
    if dry_run:
        return [Applied(decision, Path(), False) for decision in decisions]

    manager = DefaultInvoiceManager(clients_root=root)
    applied: list[Applied] = []
    for decision in decisions:
        kind = "link" if decision.invoice is not None else "review"
        identity = record_id(kind, decision.deposit.plaid_id)
        paid = False
        before = ""
        after = ""
        ledger_file = ""
        if decision.invoice is not None:
            edited = _apply_link(ledger, decision, identity)
            if edited is None:
                continue
            ledger_file, before, after = edited
        created_at = datetime.now(UTC)
        prior = find_record(book, identity)
        path = write_record(
            book,
            _record(decision, identity, created_at, book, ledger_file, before, after, early_days),
        )
        if prior is not None:
            continue
        if decision.invoice is not None and _invoice_is_sent(
            root, decision.invoice.client_id, decision.invoice.invoice_id
        ):
            manager.mark_paid(
                decision.invoice.client_id,
                decision.invoice.invoice_id,
                emit_journal=False,
                paid_date=decision.deposit.posted,
            )
            paid = True
        applied.append(Applied(decision, path, paid))
    _finish_paid_status(book, root, manager, deposits)
    return applied


def _finish_paid_status(book: Path, root: Path, manager: DefaultInvoiceManager, deposits: list[Deposit]) -> None:
    """A linked deposit whose invoice is still sent gets marked paid, once."""
    for deposit in deposits:
        if not deposit.invoice_id:
            continue
        sent = _sent_index(root)
        key = next(((client, invoice) for (client, invoice) in sent if invoice.invoice_id == deposit.invoice_id), None)
        if key is None:
            continue
        client_id, invoice = key
        manager.mark_paid(client_id, invoice.invoice_id, emit_journal=False, paid_date=deposit.posted)
        identity = record_id("link", deposit.plaid_id)
        write_record(
            book,
            {
                "id": identity,
                "schema_version": 1,
                "created_at": datetime.now(UTC).isoformat(),
                "rule": RULE,
                "action": "link",
                "outcome": "already_linked",
                "plaid_id": deposit.plaid_id,
                "invoice_id": deposit.invoice_id,
                "client_id": client_id,
                "amount": format(deposit.amount, ".2f"),
                "currency": deposit.currency,
                "deposit_date": deposit.posted.isoformat(),
                "book": str(book),
                "reason": "The Plaid transaction was already linked. The invoice was still sent.",
            },
        )


def list_records(home: Path | None = None) -> list[dict[str, object]]:
    return read_records(home or autobean_home())


def _record(
    decision: Decision,
    identity: str,
    created_at: datetime,
    book: Path,
    ledger_file: str,
    before: str,
    after: str,
    early_days: int,
) -> dict[str, object]:
    invoice = decision.invoice
    return {
        "id": identity,
        "schema_version": 1,
        "created_at": created_at.isoformat(),
        "rule": RULE,
        "early_days": early_days,
        "action": "link" if invoice is not None else "review",
        "outcome": "applied" if invoice is not None else "unmatched",
        "plaid_id": decision.deposit.plaid_id,
        "invoice_id": invoice.invoice_id if invoice else "",
        "client_id": invoice.client_id if invoice else "",
        "amount": format(decision.deposit.amount, ".2f"),
        "currency": decision.deposit.currency,
        "deposit_date": decision.deposit.posted.isoformat(),
        "invoice_date": invoice.issue_date.isoformat() if invoice else "",
        "payee": decision.deposit.payee,
        "alias": decision.alias,
        "reason": decision.reason,
        "book": str(book),
        "ledger_file": ledger_file,
        "before_sha256": before,
        "after_sha256": after,
    }


def _stamp_existing_sources(ledger: Path) -> None:
    if not ledger.is_dir():
        return
    for path in sorted(ledger.rglob("*.beancount")):
        text = path.read_text(encoding="utf-8")
        if "plaid_id:" in text:
            updated = stamp_source(text, "plaid", when="plaid_id")
        elif "invoice_id:" in text and 'source: "invoice"' not in text and 'source: "intuit"' not in text:
            updated = stamp_source(text, "invoice", when="invoice_id")
        else:
            continue
        if updated != text:
            path.write_text(updated, encoding="utf-8")


def _deposits(ledger: Path) -> list[Deposit]:
    found: list[Deposit] = []
    if not ledger.is_dir():
        return found
    for path in sorted(ledger.rglob("*.beancount")):
        text = path.read_text(encoding="utf-8")
        for txn in parse_transactions(text):
            plaid_id = txn.metadata.get("plaid_id", "")
            if not plaid_id:
                continue
            bank = next((posting for posting in txn.postings if posting[0].startswith("Assets:Bank")), None)
            if bank is None:
                continue
            found.append(
                Deposit(
                    plaid_id=plaid_id,
                    posted=txn.posted,
                    amount=bank[1],
                    currency=bank[2],
                    payee=txn.payee,
                    narration=txn.narration,
                    pending=txn.metadata.get("plaid_pending", "False") != "False",
                    invoice_id=txn.metadata.get("invoice_id", ""),
                )
            )
    return found


def _open_invoices(root: Path, deposits: list[Deposit]) -> list[OpenInvoice]:
    linked = {deposit.invoice_id for deposit in deposits if deposit.invoice_id}
    directory = TomlClientDirectory(root)
    invoices: list[OpenInvoice] = []
    for client_id in directory.list_ids():
        company = directory.load(client_id).company
        aliases = tuple(company.bank_aliases) or (company.name,)
        for entry in get_client_invoices(client_id, root):
            if entry.status != "sent" or entry.invoice_id in linked:
                continue
            invoices.append(
                OpenInvoice(
                    client_id=client_id,
                    invoice_id=entry.invoice_id,
                    issue_date=entry.issue_date,
                    amount=entry.amount,
                    currency="USD",
                    aliases=aliases,
                    credits=_invoice_credits(root, client_id, entry.file_path, entry.amount),
                )
            )
    return invoices


def _sent_index(root: Path) -> list[tuple[str, object]]:
    directory = TomlClientDirectory(root)
    rows: list[tuple[str, object]] = []
    for client_id in directory.list_ids():
        for entry in get_client_invoices(client_id, root):
            if entry.status == "sent":
                rows.append((client_id, entry))
    return rows


def _invoice_is_sent(root: Path, client_id: str, invoice_id: str) -> bool:
    return any(
        client == client_id and entry.invoice_id == invoice_id  # type: ignore[attr-defined]
        for client, entry in _sent_index(root)
    )


def _invoice_credits(
    root: Path,
    client_id: str,
    file_path: str,
    amount: Decimal,
) -> tuple[tuple[str, Decimal], ...]:
    document = get_client_invoices_dir(client_id, root) / file_path
    try:
        drafted = draft_invoice_document(client_id, document, root)
    except (OSError, ValueError):
        return ((f"Income:Consulting:{_beancount_account_slug(client_id)}", amount),)
    credits = cash_credits(drafted, client_id)
    return credits or ((f"Income:Consulting:{_beancount_account_slug(client_id)}", amount),)


def _apply_link(ledger: Path, decision: Decision, identity: str) -> tuple[str, str, str] | None:
    invoice = decision.invoice
    if invoice is None:
        return None
    for path in sorted(ledger.rglob("*.beancount")):
        text = path.read_text(encoding="utf-8")
        if f'plaid_id: "{decision.deposit.plaid_id}"' not in text:
            continue
        result = complete_deposit(
            text,
            decision.deposit.plaid_id,
            invoice_id=invoice.invoice_id,
            reconciliation_id=identity,
            credits=invoice.credits,
        )
        if result is None:
            return None
        updated, before, after = result
        path.write_text(updated, encoding="utf-8")
        return str(path), before, after
    return None
