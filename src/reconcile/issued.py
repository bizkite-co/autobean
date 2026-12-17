"""Mark issued invoices paid when Chase deposits already cover them.

The cash is already in the ledger. This pass does not add a bank posting or
an income posting. It moves the invoice folder and writes a new record.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from src.books import autobean_home, ensure_book_environment, ledger_dir
from src.importers.identity import normalize_text
from src.invoice.client_store import TomlClientDirectory, default_clients_dir
from src.invoice.folders import settle_invoice_folder
from src.invoice.registry import (
    InvoiceRegistryEntry,
    get_client_invoices_dir,
    read_registry,
    update_invoice_entry,
)
from src.reconcile.journal import ParsedTxn, parse_transactions
from src.reconcile.log import find_record, record_id, write_record
from src.reconcile.match import EARLY_DAYS

LATE_DAYS = 50
RULE = "chase-cover-v1"


@dataclass(frozen=True)
class IssuedInvoice:
    client_id: str
    invoice_id: str
    issue_date: date
    amount: Decimal


@dataclass(frozen=True)
class BankCredit:
    """One positive Chase deposit that the ledger already recorded."""

    source_id: str
    posted: date
    amount: Decimal
    client_hint: str = ""


@dataclass(frozen=True)
class IssuedSettlement:
    invoice: IssuedInvoice
    record_path: Path
    file_path: str


def coverable_invoices(
    invoices: list[IssuedInvoice],
    credits: list[BankCredit],
    *,
    early_days: int = EARLY_DAYS,
    late_days: int = LATE_DAYS,
) -> list[IssuedInvoice]:
    """Invoices that every maximum matching pays.

    Identical amounts can be paired more than one way. An invoice is covered
    only when dropping it leaves a smaller matching, so a spare deposit cannot
    decide which invoice was paid.
    """
    edges = _edges(invoices, credits, early_days=early_days, late_days=late_days)
    full = _matching_size(len(invoices), edges)
    if full == 0:
        return []
    covered: list[IssuedInvoice] = []
    for index, invoice in enumerate(invoices):
        reduced = [row for offset, row in enumerate(edges) if offset != index]
        if _matching_size(len(invoices) - 1, reduced) < full:
            covered.append(invoice)
    return covered


def settle_issued_invoices(
    *,
    home: Path | None = None,
    clients_root: Path | None = None,
    dry_run: bool = False,
    early_days: int = EARLY_DAYS,
    late_days: int = LATE_DAYS,
) -> list[IssuedSettlement]:
    """Move covered issued invoices to paid. The ledger text stays as it is."""
    book = ensure_book_environment() if home is None else home
    root = clients_root or default_clients_dir()
    ledger = ledger_dir() if home is None else Path(home) / "ledger"
    invoices = _issued(root)
    protected = _protected(root)
    credits = [
        credit
        for credit in _chase_credits(ledger, _aliases(root))
        if not _reserved(credit, protected, early_days, late_days)
    ]
    covered = coverable_invoices(invoices, credits, early_days=early_days, late_days=late_days)
    if dry_run:
        return [IssuedSettlement(invoice, Path(), "") for invoice in covered]

    settled: list[IssuedSettlement] = []
    created_at = datetime.now(UTC)
    for invoice in covered:
        identity = record_id("issued", invoice.invoice_id)
        file_path = _move_to_paid(root, invoice)
        update_invoice_entry(
            invoice.client_id,
            invoice.invoice_id,
            status="paid",
            file_path=file_path,
            clients_root=root,
        )
        prior = find_record(book, identity)
        path = write_record(
            book,
            {
                "id": identity,
                "schema_version": 1,
                "created_at": created_at.isoformat(),
                "rule": RULE,
                "action": "paid",
                "outcome": "applied",
                "invoice_id": invoice.invoice_id,
                "client_id": invoice.client_id,
                "amount": format(invoice.amount, ".2f"),
                "currency": "USD",
                "invoice_date": invoice.issue_date.isoformat(),
                "book": str(book),
                "file_path": file_path,
                "reason": "Chase deposits already in the ledger cover this invoice. No cash was posted.",
            },
        )
        if prior is None:
            settled.append(IssuedSettlement(invoice, path, file_path))
    return settled


def _edges(
    invoices: list[IssuedInvoice],
    credits: list[BankCredit],
    *,
    early_days: int,
    late_days: int,
) -> list[list[int]]:
    edges: list[list[int]] = []
    for invoice in invoices:
        row: list[int] = []
        for index, credit in enumerate(credits):
            if credit.client_hint and credit.client_hint != invoice.client_id:
                continue
            if _cents(credit.amount) != _cents(invoice.amount):
                continue
            earliest = invoice.issue_date - timedelta(days=early_days)
            latest = invoice.issue_date + timedelta(days=late_days)
            if earliest <= credit.posted <= latest:
                row.append(index)
        edges.append(row)
    return edges


def _matching_size(invoice_count: int, edges: list[list[int]]) -> int:
    match_credit: dict[int, int] = {}

    def visit(invoice_index: int, seen: set[int]) -> bool:
        for credit_index in edges[invoice_index]:
            if credit_index in seen:
                continue
            seen.add(credit_index)
            prior = match_credit.get(credit_index)
            if prior is None or visit(prior, seen):
                match_credit[credit_index] = invoice_index
                return True
        return False

    for invoice_index in range(invoice_count):
        visit(invoice_index, set())
    return len(match_credit)


def _cents(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"))


def _issued(root: Path) -> list[IssuedInvoice]:
    return [
        _invoice(client_id, entry)
        for client_id, entry in _rows(root)
        if entry.status == "issued"
    ]


def _protected(root: Path) -> list[IssuedInvoice]:
    return [
        _invoice(client_id, entry)
        for client_id, entry in _rows(root)
        if entry.status in {"paid", "sent"}
    ]


def _invoice(client_id: str, entry: InvoiceRegistryEntry) -> IssuedInvoice:
    return IssuedInvoice(client_id, entry.invoice_id, entry.issue_date, entry.amount)


def _rows(root: Path) -> list[tuple[str, InvoiceRegistryEntry]]:
    rows: list[tuple[str, InvoiceRegistryEntry]] = []
    if not root.is_dir():
        return rows
    for usv in sorted(root.glob("*/invoices/invoices.usv")):
        client_id = usv.parent.parent.name
        for entry in read_registry(usv):
            rows.append((client_id, entry))
    return rows


def _aliases(root: Path) -> dict[str, tuple[str, ...]]:
    directory = TomlClientDirectory(root)
    found: dict[str, tuple[str, ...]] = {}
    for client_id in directory.list_ids():
        company = directory.load(client_id).company
        names = tuple(company.bank_aliases) or (company.name,)
        found[client_id] = names
    return found


def _reserved(
    credit: BankCredit,
    protected: list[IssuedInvoice],
    early_days: int,
    late_days: int,
) -> bool:
    rows = _edges(protected, [credit], early_days=early_days, late_days=late_days)
    return any(rows)


def _chase_credits(ledger: Path, aliases: dict[str, tuple[str, ...]]) -> list[BankCredit]:
    if not ledger.is_dir():
        return []
    credits: list[BankCredit] = []
    for path in sorted(ledger.rglob("*.beancount")):
        for txn in parse_transactions(path.read_text(encoding="utf-8")):
            if txn.metadata.get("invoice_id"):
                continue
            bank = next(
                (
                    posting
                    for posting in txn.postings
                    if posting[1] > 0 and _is_chase(posting[0], txn.metadata)
                ),
                None,
            )
            if bank is None or not _customer_receipt(txn):
                continue
            source_id = (
                txn.metadata.get("plaid_id")
                or txn.metadata.get("intuit-id")
                or txn.metadata.get("chase-id")
                or ""
            )
            if not source_id:
                continue
            credits.append(
                BankCredit(
                    source_id=source_id,
                    posted=txn.posted,
                    amount=bank[1],
                    client_hint=_hint(txn.payee, txn.narration, aliases),
                )
            )
    return credits


_CHASE_RECEIPTS = {"ach_credit", "misc_credit", "atm_deposit", "deposit"}


def _customer_receipt(txn: ParsedTxn) -> bool:
    if txn.metadata.get("plaid_id"):
        return True
    if txn.metadata.get("qb-category") == "Income":
        return True
    return txn.metadata.get("source") == "chase" and txn.metadata.get("type") in _CHASE_RECEIPTS


def _is_chase(account: str, metadata: dict[str, str]) -> bool:
    if account.startswith("Assets:Bank:Chase"):
        return True
    if metadata.get("source") == "chase" and account.startswith("Assets:Bank"):
        return True
    return bool(metadata.get("plaid_id")) and account.startswith("Assets:Bank")


def _hint(payee: str, narration: str, aliases: dict[str, tuple[str, ...]]) -> str:
    text = normalize_text(f"{payee} {narration}")
    found = ""
    for client_id, names in aliases.items():
        for name in names:
            token = normalize_text(name)
            if len(token) >= 3 and token in text:
                if found and found != client_id:
                    return ""
                found = client_id
    return found


def _move_to_paid(root: Path, invoice: IssuedInvoice) -> str:
    invoices_dir = get_client_invoices_dir(invoice.client_id, root)
    source = _issued_folder(invoices_dir, invoice.invoice_id)
    year = source.parent.name
    dest = invoices_dir / "paid" / year / invoice.invoice_id
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    source.rename(dest)
    parent = source.parent
    if parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        year_root = parent.parent
        if year_root.is_dir() and not any(year_root.iterdir()):
            year_root.rmdir()
    settle_invoice_folder(dest, invoice.invoice_id, root)
    return f"paid/{year}/{invoice.invoice_id}/{invoice.invoice_id}.toml"


def _issued_folder(invoices_dir: Path, invoice_id: str) -> Path:
    matches = [
        path
        for path in invoices_dir.glob(f"issued/*/{invoice_id}")
        if path.is_dir()
    ]
    if len(matches) != 1:
        raise FileNotFoundError(f"No issued folder for invoice {invoice_id}")
    return matches[0]
