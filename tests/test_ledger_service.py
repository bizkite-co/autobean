from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.ledger.service import DefaultLedgerService, LedgerFilter
from src.models.amount import Amount


SAMPLE_JOURNAL = """
option "title" "Test Ledger"
option "operating_currency" "USD"

1941-01-01 open Assets:Bank:Checking USD
1941-01-01 open Assets:Bank:Savings USD
1941-01-01 open Expenses:Food:Groceries USD
1941-01-01 open Income:Consulting USD

2026-10-15 * "Trader Joe's" "Weekly Groceries" #groceries
  Assets:Bank:Checking  -85.50 USD
  Expenses:Food:Groceries  85.50 USD

2026-10-20 * "Client Alpha" "Consulting Retainer"
  invoice_id: "1001"
  Assets:Bank:Checking  1500.00 USD
  Income:Consulting  -1500.00 USD

2026-10-25 * "Transfer" "Monthly Savings"
  Assets:Bank:Checking  -500.00 USD
  Assets:Bank:Savings   500.00 USD
"""


@pytest.fixture
def temp_ledger(tmp_path: Path) -> Path:
    journal_file = tmp_path / "main.beancount"
    journal_file.write_text(SAMPLE_JOURNAL)
    return tmp_path


def test_load_all_transactions_order(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    txns = svc.load_all_transactions()
    assert len(txns) == 3
    # Check reverse-chronological order
    assert txns[0].date == date(2026, 10, 25)
    assert txns[1].date == date(2026, 10, 20)
    assert txns[2].date == date(2026, 10, 15)


def test_filter_by_query_payee(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    txns = svc.get_transactions(LedgerFilter(query="Trader"))
    assert len(txns) == 1
    assert txns[0].payee == "Trader Joe's"


def test_filter_by_query_tag(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    txns = svc.get_transactions(LedgerFilter(query="groceries"))
    assert len(txns) == 1
    assert txns[0].payee == "Trader Joe's"


def test_filter_by_query_metadata(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    txns = svc.get_transactions(LedgerFilter(query="1001"))
    assert len(txns) == 1
    assert txns[0].payee == "Client Alpha"


def test_filter_by_account_prefix(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    savings_txns = svc.get_transactions(LedgerFilter(account_prefix="Assets:Bank:Savings"))
    assert len(savings_txns) == 1
    assert savings_txns[0].payee == "Transfer"


def test_filter_by_date_range(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    txns = svc.get_transactions(
        LedgerFilter(start_date=date(2026, 10, 18), end_date=date(2026, 10, 22))
    )
    assert len(txns) == 1
    assert txns[0].payee == "Client Alpha"


def test_filter_limit(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    txns = svc.get_transactions(LedgerFilter(limit=2))
    assert len(txns) == 2
    assert txns[0].date == date(2026, 10, 25)
    assert txns[1].date == date(2026, 10, 20)


def test_account_balances(temp_ledger: Path) -> None:
    svc = DefaultLedgerService(ledger_dir=temp_ledger)
    balances = svc.get_account_balances()
    # Checking: -85.50 + 1500.00 - 500.00 = 914.50
    assert balances["Assets:Bank:Checking"] == Amount(number=Decimal("914.50"), currency="USD")
    # Savings: 500.00
    assert balances["Assets:Bank:Savings"] == Amount(number=Decimal("500.00"), currency="USD")
    # Food: 85.50
    assert balances["Expenses:Food:Groceries"] == Amount(number=Decimal("85.50"), currency="USD")
    # Consulting: -1500.00
    assert balances["Income:Consulting"] == Amount(number=Decimal("-1500.00"), currency="USD")
