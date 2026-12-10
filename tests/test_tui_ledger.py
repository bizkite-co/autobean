import asyncio
from datetime import date
from decimal import Decimal

from src.cli.ledger import _format_transaction_amount
from src.cli.tui import AutobeanApp
from src.ledger.service import LedgerFilter
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction


class _Ledger:
    def __init__(self, transactions: list[Transaction]) -> None:
        self.transactions = transactions

    def get_transactions(self, filter_spec: LedgerFilter | None = None) -> list[Transaction]:
        if filter_spec and filter_spec.query:
            query = filter_spec.query.lower()
            return [txn for txn in self.transactions if query in txn.payee.lower()]
        return list(self.transactions)


def _txn(payee: str, amount: str, account_id: str = "") -> Transaction:
    metadata = {"plaid_account_id": account_id, "plaid_id": "x"} if account_id else {"source": "intuit"}
    return Transaction(
        date=date(2026, 9, 30),
        payee=payee,
        narration="A" * 180,
        postings=[
            Posting(
                account=AccountName.from_string("Assets:Bank:Checking"),
                units=Amount(number=Decimal(amount)),
            )
        ],
        metadata=metadata,
    )


def test_amount_column_uses_the_bank_deposit() -> None:
    txn = Transaction(
        date=date(2026, 12, 4),
        payee="ACME",
        postings=[
            Posting(
                account=AccountName.from_string("Assets:AccountsReceivable:Acme"),
                units=Amount(number=Decimal("-5300.00")),
            ),
            Posting(
                account=AccountName.from_string("Assets:Bank:Checking"),
                units=Amount(number=Decimal("5300.00")),
            ),
        ],
    )
    assert _format_transaction_amount(txn).plain == "+5,300.00 USD"


def test_book_banner_names_the_context(monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    app = AutobeanApp(ledger_service=_Ledger([]))

    async def run() -> None:
        async with app.run_test(size=(100, 16)):
            banner = str(app.query_one("#book-banner").render())
            status = str(app.query_one("#ledger-status").render())
            assert "PRODUCTION" in banner
            assert "abean-uat" not in banner
            assert "PRODUCTION" in status
            assert "Sandbox rows hidden." in status

    asyncio.run(run())


def test_ledger_shows_amounts_and_hides_sandbox_until_toggled(monkeypatch) -> None:
    monkeypatch.setattr("src.cli.tui.sandbox_plaid_account_ids", lambda: {"sandbox-acct"})
    books = _txn("West Monroe", "-42.50")
    sandbox = _txn("Uber", "-5.40", account_id="sandbox-acct")
    app = AutobeanApp(ledger_service=_Ledger([sandbox, books]))

    async def run() -> None:
        async with app.run_test(size=(100, 20)) as pilot:
            table = app.query_one("#ledger-table")
            labels = [column.label.plain for column in table.columns.values()]
            assert labels[:2] == ["Date", "Amount"]
            assert table.row_count == 1
            assert app._ledger_transactions[0].payee == "West Monroe"
            row_key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
            amount_key = list(table.columns.keys())[1]
            shown = table.get_cell(row_key, amount_key)
            assert "-42.50 USD" in getattr(shown, "plain", str(shown))
            await pilot.press("b")
            assert table.row_count == 2
            assert {txn.payee for txn in app._ledger_transactions} == {"West Monroe", "Uber"}

    asyncio.run(run())
