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


_STANDARD_HEADERS = {"Date", "Description", "Card Member", "Account #", "Amount"}
_DETAILED_HEADERS = {"Date", "Description", "Amount", "Extended Details", "Category"}
_NEW2_HEADERS = {"Date", "Description", "Category", "type", "Amount"}


def parse_amex_csv(filepath: str | Path) -> list[Transaction]:
    transactions: list[Transaction] = []
    with open(filepath, newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("empty CSV file")
        headers = {h.strip() for h in reader.fieldnames}

        if _STANDARD_HEADERS.issubset(headers):
            transactions = _parse_amex_standard(reader)
        elif _DETAILED_HEADERS.issubset(headers):
            transactions = _parse_amex_detailed(reader)
        elif _NEW2_HEADERS.issubset(headers):
            transactions = _parse_amex_new2(reader)
        else:
            raise ValueError(f"unrecognized Amex CSV format — headers: {sorted(headers)}")

    return transactions


def _parse_amex_standard(reader: csv.DictReader) -> list[Transaction]:
    transactions: list[Transaction] = []
    for row in reader:
        date_str = row.get("Date", "").strip()
        if not date_str:
            continue

        amount = _parse_amount(row.get("Amount", "0"))
        # Amex: positive = charge (debit), negative = payment/credit
        # We want: outflow = negative, inflow = positive
        signed_amount = -amount  # flip so charges become negative

        transactions.append(Transaction(
            date=_parse_date(date_str),
            payee=row.get("Description", "").strip(),
            narration=row.get("Description", "").strip(),
            postings=[
                Posting(
                    account=AccountName(root="Assets", parts=("CreditCards", "Amex")),
                    units=Amount(number=signed_amount, currency="USD"),
                ),
            ],
            metadata={
                "source": "amex",
            },
        ))
    return transactions


def _parse_amex_detailed(reader: csv.DictReader) -> list[Transaction]:
    transactions: list[Transaction] = []
    for row in reader:
        date_str = row.get("Date", "").strip()
        if not date_str:
            continue

        amount = _parse_amount(row.get("Amount", "0"))
        signed_amount = -amount

        transactions.append(Transaction(
            date=_parse_date(date_str),
            payee=row.get("Description", "").strip(),
            narration=row.get("Description", "").strip(),
            postings=[
                Posting(
                    account=AccountName(root="Assets", parts=("CreditCards", "Amex")),
                    units=Amount(number=signed_amount, currency="USD"),
                ),
            ],
            metadata={
                "source": "amex_detailed",
                "category": row.get("Category", "").strip(),
            },
        ))
    return transactions


def _parse_amex_new2(reader: csv.DictReader) -> list[Transaction]:
    transactions: list[Transaction] = []
    for row in reader:
        date_str = row.get("Date", "").strip()
        if not date_str:
            continue

        amount = _parse_amount(row.get("Amount", "0"))
        signed_amount = -amount

        transactions.append(Transaction(
            date=_parse_date(date_str),
            payee=row.get("Description", "").strip(),
            narration=row.get("Description", "").strip(),
            postings=[
                Posting(
                    account=AccountName(root="Assets", parts=("CreditCards", "Amex")),
                    units=Amount(number=signed_amount, currency="USD"),
                ),
            ],
            metadata={
                "source": "amex",
                "category": row.get("Category", "").strip(),
                "type": row.get("type", "").strip(),
            },
        ))
    return transactions
