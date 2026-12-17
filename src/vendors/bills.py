"""Attach a vendor bill from saved mail to the bank charge that paid it.

The mail is the vendor bill. The ledger row is the charge. Linking them
records the bill on that charge. It does not add a posting and it does not
choose an expense account.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from src.books import inbox_dir
from src.reconcile.journal import parse_transactions
from src.vendors.store import VendorAccount, list_vendors, load_vendor

_MONEY = re.compile(r"\$\s*([0-9][0-9,]*\.\d{2})")
_TOTAL_LABEL = r"bill total|amount past due|balance due|amount due|total amount|initial charge|final cost"
_TOTAL = re.compile(
    rf"(?im)^[ \t|]*(?:{_TOTAL_LABEL})\s*:\s*\$?\s*([0-9][0-9,]*\.\d{{2}})"
)
_TOTAL_NEXT = re.compile(
    rf"(?im)^[ \t|]*(?:{_TOTAL_LABEL})\s*:?\s*\n[ \t|]*\$\s*([0-9][0-9,]*\.\d{{2}})"
)
_INVOICE = re.compile(r"(?im)^[ \t|]*invoice(?:\s+number)?\s*:\s*([A-Za-z0-9-]+)")
_ORDER = re.compile(r"(?im)^[ \t|]*order number\s*:?\s*(?:\n[ \t|]*)?([0-9]{5,})")
_TABLE_ROW = re.compile(
    r"(?m)^[ \t|]*([A-Za-z0-9][A-Za-z0-9-]{4,})\s+\|\s+.+?\|\s+\$\s*([0-9][0-9,]*\.\d{2})"
)
_PRODUCT = re.compile(
    r"(?m)^[ \t|]*(\S.*?)\s*\n[ \t|]*(\d+\s+years?)\s*\n[ \t|]*\$\s*([0-9][0-9,]*\.\d{2})"
)
_ID_TOKEN = re.compile(r"[A-Za-z]*\d{6,}")
_EARLY_DAYS = 5
_LATE_DAYS = 50
_SUMMARY_LABELS = (
    "Renewal Date",
    "Order Number",
    "Transaction ID",
    "User Name",
    "Address",
    "Payment source",
    "Initial Charge",
    "Final Cost",
    "Total Refund",
    "Refund Transaction ID",
    "Refunded to",
)
_SUMMARY_KEYS = {label.casefold(): label for label in _SUMMARY_LABELS}


@dataclass(frozen=True)
class VendorBill:
    """One vendor bill found in a saved message."""

    vendor_id: str
    invoice_id: str
    sent_on: date
    total: Decimal
    lines: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class BillLink:
    """How many saved bills attached to a charge, and how many did not."""

    linked: int
    unmatched: int
    ambiguous: int


def parse_bill_text(text: str) -> tuple[str, Decimal | None, tuple[str, ...]]:
    """Invoice id, total, and item lines from a plain-text vendor bill."""
    invoice_id = ""
    found = _INVOICE.search(text) or _ORDER.search(text)
    if found:
        invoice_id = found.group(1).strip()
    lines = tuple(
        f"{row.group(1)} {_money(row.group(2))}"
        for row in _TABLE_ROW.finditer(text)
        if row.group(1).lower() != "total"
    )
    if not lines:
        lines = tuple(
            f"{row.group(1).strip()} {row.group(2)} {_money(row.group(3))}"
            for row in _PRODUCT.finditer(text)
        )
    labeled = _TOTAL.search(text) or _TOTAL_NEXT.search(text)
    total = _money(labeled.group(1)) if labeled else None
    if total is None and len(lines) == 1:
        total = Decimal(lines[0].rsplit(" ", 1)[-1])
    return invoice_id, total, lines


def parse_bill_summary(text: str) -> tuple[tuple[str, str], ...]:
    """Labeled fields from a vendor bill. The address is left out."""
    rows = [cleaned for line in text.splitlines() if (cleaned := _bill_line(line))]
    fields: list[tuple[str, str]] = []
    index = 0
    while index < len(rows):
        label, inline = _summary_label(rows[index])
        if label is None:
            index += 1
            continue
        if label == "":
            break
        index += 1
        if label.casefold() == "address":
            while index < len(rows) and _summary_label(rows[index])[0] is None:
                index += 1
            continue
        if inline:
            fields.append((label, inline))
            continue
        parts: list[str] = []
        while index < len(rows) and _summary_label(rows[index])[0] is None:
            parts.append(rows[index])
            index += 1
        value = " ".join(parts).strip()
        if value:
            fields.append((label, value))
    return tuple(fields)


def read_bill_body(folder: str) -> str:
    """The saved review body named by ``bill-mail``. Missing mail is empty."""
    name = folder.strip()
    if not name or name in {".", ".."} or Path(name).name != name:
        return ""
    path = inbox_dir() / "mail" / name / "body.txt"
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _bill_line(line: str) -> str:
    return line.strip().lstrip("|").strip()


def _summary_label(line: str) -> tuple[str | None, str]:
    """The canonical label and any same-line value. An empty label stops the summary."""
    folded = line.casefold().rstrip(":")
    if folded.startswith("auto-renew product") or folded == "product":
        return "", ""
    if folded in _SUMMARY_KEYS:
        return _SUMMARY_KEYS[folded], ""
    name, sep, rest = line.partition(":")
    key = name.strip().casefold()
    if sep and key in _SUMMARY_KEYS:
        return _SUMMARY_KEYS[key], rest.strip()
    return None, ""


def link_saved_bills(mail_root: Path, ledger_dir: Path, *, vendors_root: Path | None = None) -> BillLink:
    """Write a vendor-bill link onto the one charge that matches each saved bill."""
    vendors = [load_vendor(vendor_id, vendors_root) for vendor_id in list_vendors(vendors_root)]
    linked = unmatched = ambiguous = 0
    for bill in saved_bills(mail_root, vendors):
        match = _unique_charge(ledger_dir, bill, _vendor(vendors, bill.vendor_id))
        if match is None:
            unmatched += 1
            continue
        if match == "ambiguous":
            ambiguous += 1
            continue
        path, key, value = match
        text = path.read_text(encoding="utf-8")
        updated = _stamp(text, key, value, bill)
        if updated == text:
            unmatched += 1
            continue
        path.write_text(updated, encoding="utf-8")
        linked += 1
    return BillLink(linked=linked, unmatched=unmatched, ambiguous=ambiguous)


def saved_bills(mail_root: Path, vendors: list[VendorAccount]) -> list[VendorBill]:
    """Bills parsed from review copies that belong to a known vendor."""
    if not mail_root.is_dir():
        return []
    bills: list[VendorBill] = []
    for folder in sorted(mail_root.iterdir()):
        meta_path = folder / "message.toml"
        body_path = folder / "body.txt"
        if not meta_path.is_file() or not body_path.is_file():
            continue
        meta = meta_path.read_text(encoding="utf-8")
        vendor = _vendor_for_message(_field(meta, "from"), _field(meta, "subject"), vendors)
        if vendor is None:
            continue
        sent = _field(meta, "date")
        if not sent:
            continue
        invoice_id, total, lines = parse_bill_text(body_path.read_text(encoding="utf-8"))
        if total is None:
            continue
        invoice_id = invoice_id or _field(meta, "invoice_id")
        bills.append(
            VendorBill(
                vendor_id=vendor.id,
                invoice_id=invoice_id,
                sent_on=date.fromisoformat(sent),
                total=total,
                lines=lines or (f"Bill {total}",),
                source=folder.name,
            )
        )
    return bills


def _vendor_for_message(sender: str, subject: str, vendors: list[VendorAccount]) -> VendorAccount | None:
    blob = f"{sender} {subject}".casefold()
    for vendor in vendors:
        if vendor.id == "aws" and "amazon web services" not in blob:
            continue
        if vendor.name.casefold() in blob:
            return vendor
    return None


def _vendor(vendors: list[VendorAccount], vendor_id: str) -> VendorAccount:
    return next(vendor for vendor in vendors if vendor.id == vendor_id)


def _unique_charge(
    ledger_dir: Path,
    bill: VendorBill,
    vendor: VendorAccount,
) -> tuple[Path, str, str] | str | None:
    start = bill.sent_on - timedelta(days=_EARLY_DAYS)
    end = bill.sent_on + timedelta(days=_LATE_DAYS)
    found: list[tuple[Path, str, str]] = []
    if not ledger_dir.is_dir():
        return None
    for path in sorted(ledger_dir.rglob("*.beancount")):
        text = path.read_text(encoding="utf-8")
        for txn in parse_transactions(text):
            if txn.metadata.get("vendor-bill"):
                continue
            if txn.posted < start or txn.posted > end:
                continue
            described = f"{txn.payee} {txn.narration}"
            if not _alias_matches(vendor, described):
                continue
            if _ids_conflict(_bill_ids(bill), _narration_ids(described)):
                continue
            bank = [
                amount
                for account, amount, _currency in txn.postings
                if account.startswith("Assets:Bank")
            ]
            if not any(amount < 0 and abs(amount) == bill.total for amount in bank):
                continue
            identity = _identity(txn.metadata)
            if identity is None:
                continue
            found.append((path, identity[0], identity[1]))
    if not found:
        return None
    if len(found) > 1:
        return "ambiguous"
    return found[0]


def _bill_ids(bill: VendorBill) -> set[str]:
    found = {bill.invoice_id.casefold()} if bill.invoice_id else set()
    for line in bill.lines:
        token = line.split(" ", 1)[0]
        if _ID_TOKEN.fullmatch(token):
            found.add(token.casefold())
    return found


def _narration_ids(text: str) -> set[str]:
    return {match.group(0).casefold() for match in _ID_TOKEN.finditer(text)}


def _ids_conflict(bill_ids: set[str], narration_ids: set[str]) -> bool:
    """A charge that names a different bill id is a different bill."""
    return bool(bill_ids and narration_ids and bill_ids.isdisjoint(narration_ids))


def _bill_label(bill: VendorBill) -> str:
    if bill.invoice_id:
        return bill.invoice_id
    tokens = [line.split(" ", 1)[0] for line in bill.lines if _ID_TOKEN.fullmatch(line.split(" ", 1)[0])]
    if len(tokens) == 1:
        return tokens[0]
    return bill.source


def _alias_matches(vendor: VendorAccount, text: str) -> bool:
    haystack = text.casefold()
    for alias in vendor.bank_aliases:
        needle = alias.casefold().rstrip("*").strip()
        if needle and needle in haystack:
            return True
    return False


def _identity(metadata: dict[str, str]) -> tuple[str, str] | None:
    for key in ("plaid_id", "chase-id", "intuit-id"):
        value = metadata.get(key, "").strip()
        if value:
            return key, value
    return None


def _stamp(text: str, key: str, value: str, bill: VendorBill) -> str:
    lines = text.splitlines(keepends=True)
    for txn in parse_transactions(text):
        if txn.metadata.get(key) != value or txn.metadata.get("vendor-bill"):
            continue
        label = _bill_label(bill)
        block = (
            f'  vendor-bill: "{bill.vendor_id}/{label}"\n'
            f'  bill-mail: "{bill.source}"\n'
            f"{_bill_lines_meta(bill.lines)}"
        )
        lines.insert(txn.start + 1, block)
        return "".join(lines)
    return text


def _bill_lines_meta(items: tuple[str, ...]) -> str:
    """One ``bill-lines`` field. Each product is one entry in the collection."""
    if not items:
        return '  bill-lines: ""\n'
    if len(items) == 1:
        return f'  bill-lines: "{items[0]}"\n'
    body = "\n  ".join(items)
    return f'  bill-lines: "{body}"\n'


def _money(value: str) -> Decimal:
    return Decimal(value.replace(",", ""))


def _field(text: str, name: str) -> str:
    prefix = f"{name} = "
    for line in text.splitlines():
        if line.startswith(prefix):
            raw = line[len(prefix) :].strip()
            if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
                return raw[1:-1]
            return raw
    return ""
