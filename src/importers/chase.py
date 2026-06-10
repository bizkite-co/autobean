import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction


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


def parse_chase_csv(filepath: str | Path) -> list[Transaction]:
    transactions: list[Transaction] = []
    with open(filepath, newline="") as f:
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
