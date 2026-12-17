import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from src.importers.identity import normalize_text
from src.importers.intuit import append_transactions
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction
from src.reconcile.journal import parse_transactions


def _parse_date(value: str) -> date:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unrecognized date format: {value!r}")


def _parse_amount(value: str) -> Decimal:
    cleaned = value.strip().replace("$", "").replace(",", "").replace('"', "")
    if not cleaned:
        return Decimal("0")
    return Decimal(cleaned)


_CHECKING_HEADERS = {"Details", "Posting Date", "Description", "Amount", "Type", "Balance", "Check or Slip #"}
_CREDIT_HEADERS = {"Transaction Date", "Post Date", "Description", "Category", "Type", "Amount"}
_CHECKING_SHORT_HEADERS = {"Type", "Post Date", "Description", "Amount"}


@dataclass(frozen=True)
class ChaseImportResult:
    read: int
    already_imported: int
    written: int
    path: str


def import_chase_csv(source: Path, ledger_dir: Path, *, account_mask: str = "") -> ChaseImportResult:
    """Import a Chase checking CSV. Rows already in the book are skipped.

    A date and amount that already appear once on this checking account are the
    same bank line when the download words it differently from QuickBooks or
    Plaid. A second import of the same file writes nothing.
    """
    parsed = parse_chase_csv(source)
    fresh = unseen_checking_rows(parsed, _existing_checking(ledger_dir, account_mask))
    for txn in fresh:
        if account_mask:
            txn.metadata["account-mask"] = account_mask
    path = ledger_dir / "chase" / "checking.beancount"
    if fresh:
        append_transactions(path, fresh)
    return ChaseImportResult(
        read=len(parsed),
        already_imported=len(parsed) - len(fresh),
        written=len(fresh),
        path=str(path),
    )


def unseen_checking_rows(
    incoming: list[Transaction],
    existing: list[tuple[date, int, str]],
) -> list[Transaction]:
    """Drop checking rows the ledger already has, then stamp a stable id."""
    pools: dict[tuple[date, int], list[str]] = defaultdict(list)
    for posted, cents, text in existing:
        pools[(posted, cents)].append(text)
    counts = Counter(_cents_key(txn) for txn in incoming)
    kept: list[Transaction] = []
    seen_ids: Counter[str] = Counter()
    for txn in incoming:
        key = _cents_key(txn)
        pool = pools.get(key, [])
        description = normalize_text(txn.payee)
        match_at = next((index for index, text in enumerate(pool) if _same_description(description, text)), None)
        if match_at is None and len(pool) == 1 and counts[key] == 1:
            match_at = 0
        if match_at is not None:
            pool.pop(match_at)
            continue
        occurrence = seen_ids[description + key[0].isoformat() + str(key[1])]
        seen_ids[description + key[0].isoformat() + str(key[1])] += 1
        txn.metadata["chase-id"] = _chase_id(txn, occurrence)
        txn.metadata["dedup-fingerprint"] = txn.metadata["chase-id"]
        kept.append(txn)
    return kept


def _cents_key(txn: Transaction) -> tuple[date, int]:
    amount = txn.postings[0].units.number if txn.postings else Decimal("0")
    cents = int((amount.quantize(Decimal("0.01")) * 100).to_integral_value())
    return txn.date, cents


def _same_description(left: str, right: str) -> bool:
    if len(left) < 8 or len(right) < 8:
        return left == right and bool(left)
    return left[:12] in right or right[:12] in left


def _chase_id(txn: Transaction, occurrence: int) -> str:
    amount = txn.postings[0].units.number if txn.postings else Decimal("0")
    raw = f"{txn.date.isoformat()}|{amount}|{normalize_text(txn.payee)}|{occurrence}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _existing_checking(ledger_dir: Path, account_mask: str) -> list[tuple[date, int, str]]:
    if not ledger_dir.is_dir():
        return []
    found: list[tuple[date, int, str]] = []
    for path in sorted(ledger_dir.rglob("*.beancount")):
        for txn in parse_transactions(path.read_text(encoding="utf-8")):
            for account, amount, _currency in txn.postings:
                if not _is_this_checking(account, txn.metadata, account_mask):
                    continue
                cents = int((amount.quantize(Decimal("0.01")) * 100).to_integral_value())
                found.append((txn.posted, cents, normalize_text(txn.payee or txn.narration)))
    return found


def _is_this_checking(account: str, metadata: dict[str, str], account_mask: str) -> bool:
    if account == "Assets:Bank:Checking":
        return True
    if account_mask and (metadata.get("account-mask") == account_mask or account_mask in account):
        return True
    return False


def parse_chase_csv(filepath: str | Path) -> list[Transaction]:
    transactions: list[Transaction] = []
    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("empty CSV file")
        headers = {h.strip() for h in reader.fieldnames}

        if _CREDIT_HEADERS.issubset(headers):
            transactions = _parse_chase_credit(reader)
        elif _CHECKING_HEADERS.issubset(headers) or _CHECKING_SHORT_HEADERS.issubset(headers):
            transactions = _parse_chase_checking(reader)
        else:
            raise ValueError(f"unrecognized Chase CSV format — headers: {sorted(headers)}")

    return transactions


def _parse_chase_checking(reader: csv.DictReader) -> list[Transaction]:
    transactions: list[Transaction] = []
    for row in reader:
        amount = _parse_amount(row.get("Amount", "0"))
        txn_type = row.get("Type", "").strip().lower()

        # If amount is signed, use directly. Otherwise use Type column.
        if amount < 0:
            signed_amount = amount
        elif txn_type in ("debit", "check", "misc_debit", "fee"):
            signed_amount = -amount
        else:
            signed_amount = amount

        post_date = row.get("Posting Date") or row.get("Post Date") or ""
        post_date = post_date.strip()
        if not post_date:
            continue

        transactions.append(Transaction(
            date=_parse_date(post_date),
            payee=row.get("Description", "").strip(),
            narration=row.get("Description", "").strip(),
            postings=[
                Posting(
                    account=AccountName(root="Assets", parts=("Bank", "Checking")),
                    units=Amount(number=signed_amount, currency="USD"),
                ),
            ],
            metadata={
                "source": "chase",
                "type": txn_type,
            },
        ))
    return transactions


def _parse_chase_credit(reader: csv.DictReader) -> list[Transaction]:
    transactions: list[Transaction] = []
    for row in reader:
        amount = _parse_amount(row.get("Amount", "0"))
        txn_type = row.get("Type", "").strip().lower()

        if amount < 0:
            signed_amount = amount
        elif txn_type == "sale":
            signed_amount = -amount
        else:
            signed_amount = amount

        trans_date = row.get("Transaction Date", "").strip()
        if not trans_date:
            continue

        transactions.append(Transaction(
            date=_parse_date(trans_date),
            payee=row.get("Description", "").strip(),
            narration=row.get("Description", "").strip(),
            postings=[
                Posting(
                    account=AccountName(root="Assets", parts=("CreditCards", "Chase")),
                    units=Amount(number=signed_amount, currency="USD"),
                ),
            ],
            metadata={
                "source": "chase",
                "category": row.get("Category", "").strip(),
                "type": txn_type,
            },
        ))
    return transactions
