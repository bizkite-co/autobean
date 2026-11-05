from datetime import date
from decimal import Decimal

from beancount.core import data as beancount_data
from beancount.core.data import filter_txns
from beancount.loader import load_string

from src.adapters.beancount_target import (
    beancount_to_transaction,
    format_transactions,
    transaction_to_beancount,
)
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction


def test_simple_transaction() -> None:
    txn = Transaction(
        date=date(2025, 1, 15),
        flag="*",
        payee="Amazon",
        narration="Purchase of books",
        postings=[
            Posting(
                account=AccountName.from_string("Expenses:Shopping"),
                units=Amount(number=Decimal("42.50")),
            ),
            Posting(
                account=AccountName.from_string("Assets:CreditCards:Chase"),
                units=Amount(number=Decimal("-42.50")),
            ),
        ],
    )

    result = format_transactions([txn])

    assert "2025-01-15" in result
    assert "Amazon" in result
    assert '"Purchase of books"' in result
    assert "Expenses:Shopping" in result
    assert "42.50 USD" in result
    assert "Assets:CreditCards:Chase" in result
    assert "-42.50 USD" in result


def test_round_trip() -> None:
    txn = Transaction(
        date=date(2025, 1, 15),
        flag="*",
        payee="Amazon",
        narration="Purchase",
        postings=[
            Posting(
                account=AccountName.from_string("Expenses:Shopping"),
                units=Amount(number=Decimal("42.50")),
            ),
            Posting(
                account=AccountName.from_string("Assets:CreditCards:Chase"),
                units=Amount(number=Decimal("-42.50")),
            ),
        ],
        metadata={"plaid_id": "txn_001"},
    )

    beancount_txn = transaction_to_beancount(txn)

    assert beancount_txn.date == date(2025, 1, 15)
    assert beancount_txn.payee == "Amazon"
    assert beancount_txn.narration == "Purchase"
    assert len(beancount_txn.postings) == 2
    assert beancount_txn.postings[0].account == "Expenses:Shopping"
    assert beancount_txn.postings[0].units is not None
    assert beancount_txn.postings[0].units.number == Decimal("42.50")
    assert beancount_txn.postings[1].units is not None
    assert beancount_txn.postings[1].units.number == Decimal("-42.50")


def test_format_then_reparse() -> None:
    txn = Transaction(
        date=date(2025, 1, 15),
        flag="*",
        payee="Amazon",
        narration="Purchase",
        postings=[
            Posting(
                account=AccountName.from_string("Expenses:Shopping"),
                units=Amount(number=Decimal("42.50"), currency="USD"),
            ),
            Posting(
                account=AccountName.from_string("Assets:CreditCards:Chase"),
                units=Amount(number=Decimal("-42.50"), currency="USD"),
            ),
        ],
        metadata={"plaid_id": "txn_001"},
    )

    journal = format_transactions([txn])

    header = (
        'option "title" "Test"\n'
        'option "operating_currency" "USD"\n'
        '1941-01-01 open Expenses:Shopping USD\n'
        '1941-01-01 open Assets:CreditCards:Chase USD\n'
    )
    entries, errors, _options_map = load_string(header + journal)
    assert not errors, f"Parse errors: {errors}"

    transactions = list(filter_txns(entries))
    assert len(transactions) == 1
    parsed = transactions[0]
    assert isinstance(parsed, beancount_data.Transaction)
    assert parsed.date == date(2025, 1, 15)
    assert parsed.payee == "Amazon"
    assert parsed.narration == "Purchase"
    assert len(parsed.postings) == 2
    assert parsed.postings[0].account == "Expenses:Shopping"
    assert parsed.postings[0].units is not None
    assert parsed.postings[0].units.number == Decimal("42.50")


def test_multiple_transactions() -> None:
    txns = [
        Transaction(
            date=date(2025, 1, 15),
            payee="Amazon",
            narration="Books",
            postings=[
                Posting(account=AccountName.from_string("Expenses:Shopping"), units=Amount(number=Decimal("20"))),
                Posting(account=AccountName.from_string("Assets:Bank:Checking"), units=Amount(number=Decimal("-20"))),
            ],
        ),
        Transaction(
            date=date(2025, 1, 16),
            payee="Uber",
            narration="Ride",
            flag="!",
            postings=[
                Posting(account=AccountName.from_string("Expenses:Transport:Gas"), units=Amount(number=Decimal("15"))),
                Posting(account=AccountName.from_string("Assets:Bank:Checking"), units=Amount(number=Decimal("-15"))),
            ],
        ),
    ]

    journal = format_transactions(txns)

    header = (
        'option "title" "Test"\n'
        'option "operating_currency" "USD"\n'
        '1941-01-01 open Expenses:Shopping USD\n'
        '1941-01-01 open Assets:Bank:Checking USD\n'
        '1941-01-01 open Expenses:Transport:Gas USD\n'
    )
    entries, errors, _ = load_string(header + journal)
    assert not errors, f"Parse errors: {errors}"
    assert len(list(filter_txns(entries))) == 2


def test_beancount_to_transaction() -> None:
    journal = (
        'option "title" "Test"\n'
        'option "operating_currency" "USD"\n'
        '1941-01-01 open Assets:Bank:Checking USD\n'
        '1941-01-01 open Income:Consulting:Client USD\n'
        '2026-10-29 * "Client Corp" "Payment for Services"\n'
        '  invoice_id: "1062"\n'
        '  Assets:Bank:Checking  500.00 USD\n'
        '  Income:Consulting:Client  -500.00 USD\n'
    )
    entries, errors, _ = load_string(journal)
    assert not errors
    txns = list(filter_txns(entries))
    assert len(txns) == 1

    converted = beancount_to_transaction(txns[0])
    assert converted.date == date(2026, 10, 29)
    assert converted.payee == "Client Corp"
    assert converted.narration == "Payment for Services"
    assert converted.metadata.get("invoice_id") == "1062"
    assert len(converted.postings) == 2
    assert converted.postings[0].account.to_string() == "Assets:Bank:Checking"
    assert converted.postings[0].units == Amount(number=Decimal("500.00"), currency="USD")
    assert converted.postings[1].account.to_string() == "Income:Consulting:Client"
    assert converted.postings[1].units == Amount(number=Decimal("-500.00"), currency="USD")

