from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

from src.adapters.plaid_source import (
    PlaidSyncAdapter,
    _map_plaid_transaction,
)
from src.models.account import AccountName


def _make_plaid_txn(
    transaction_id: str = "txn_001",
    amount: float = 42.50,
    iso_currency_code: str = "USD",
    date: date = date(2025, 1, 15),
    name: str = "AMAZON MKTP US",
    merchant_name: str | None = None,
    pending: bool = False,
    account_id: str = "acc_001",
) -> MagicMock:
    txn = MagicMock()
    txn.transaction_id = transaction_id
    txn.amount = amount
    txn.iso_currency_code = iso_currency_code
    txn.unofficial_currency_code = None
    txn.date = date
    txn.name = name
    txn.merchant_name = merchant_name
    txn.pending = pending
    txn.account_id = account_id
    txn.payment_channel = "online"
    return txn


class TestMapPlaidTransaction:
    def test_expense_transaction(self) -> None:
        plaid_txn = _make_plaid_txn(amount=42.50, merchant_name="Amazon")
        account_map = {"acc_001": AccountName.from_string("Assets:Bank:Checking")}

        result = _map_plaid_transaction(plaid_txn, account_map)

        assert result.date == date(2025, 1, 15)
        assert result.payee == "Amazon"
        assert result.narration == "AMAZON MKTP US"
        assert result.flag == "*"
        assert len(result.postings) == 1
        posting = result.postings[0]
        assert posting.units.number == Decimal("-42.50")
        assert posting.units.currency == "USD"
        assert posting.account.to_string() == "Assets:Bank:Checking"
        assert result.metadata["plaid_id"] == "txn_001"
        assert result.metadata["source"] == "plaid"

    def test_income_transaction(self) -> None:
        plaid_txn = _make_plaid_txn(amount=-1500.00, name="DIRECT DEPOSIT")
        account_map = {"acc_001": AccountName.from_string("Assets:Bank:Checking")}

        result = _map_plaid_transaction(plaid_txn, account_map)

        assert len(result.postings) == 1
        posting = result.postings[0]
        assert posting.units.number == Decimal("1500.00")

    def test_pending_transaction(self) -> None:
        plaid_txn = _make_plaid_txn(amount=25.00, pending=True)
        result = _map_plaid_transaction(plaid_txn, {})

        assert result.flag == "!"
        assert result.metadata["plaid_pending"] == "True"

    def test_no_merchant_name_falls_back_to_name(self) -> None:
        plaid_txn = _make_plaid_txn(amount=10.00, merchant_name=None, name="UBER RIDE")
        result = _map_plaid_transaction(plaid_txn, {})

        assert result.payee == "UBER RIDE"

    def test_unknown_account_uses_fallback(self) -> None:
        plaid_txn = _make_plaid_txn(amount=10.00, account_id="unknown_acc")
        result = _map_plaid_transaction(plaid_txn, {})

        assert result.postings[0].account.to_string() == "Assets:Plaid:unknown_acc"

    def test_metadata_includes_plaid_fields(self) -> None:
        plaid_txn = _make_plaid_txn(amount=10.00)
        result = _map_plaid_transaction(plaid_txn, {})

        assert result.metadata["plaid_id"] == "txn_001"
        assert result.metadata["plaid_account_id"] == "acc_001"
        assert result.metadata["plaid_payment_channel"] == "online"
        assert "plaid_pending_id" not in result.metadata

    def test_posted_transaction_keeps_the_pending_id(self) -> None:
        plaid_txn = _make_plaid_txn(transaction_id="posted_1")
        plaid_txn.pending_transaction_id = "pending_1"
        result = _map_plaid_transaction(plaid_txn, {})

        assert result.metadata["plaid_id"] == "posted_1"
        assert result.metadata["plaid_pending_id"] == "pending_1"


class TestPlaidSyncAdapter:
    def test_single_page(self) -> None:
        client = MagicMock()
        client.transactions_sync.return_value = MagicMock(
            added=[_make_plaid_txn(transaction_id="1"), _make_plaid_txn(transaction_id="2")],
            modified=[],
            removed=[],
            next_cursor="cursor_2",
            has_more=False,
        )

        adapter = PlaidSyncAdapter(client, {})
        added, modified, removed_ids, cursor = adapter.fetch_transactions(
            access_token="token_abc",
            cursor=None,
        )

        assert len(added) == 2
        assert added[0].metadata["plaid_id"] == "1"
        assert added[1].metadata["plaid_id"] == "2"
        assert len(modified) == 0
        assert len(removed_ids) == 0
        assert cursor == "cursor_2"

    def test_multi_page(self) -> None:
        client = MagicMock()
        client.transactions_sync.side_effect = [
            MagicMock(
                added=[_make_plaid_txn(transaction_id="1")],
                modified=[],
                removed=[],
                next_cursor="cursor_2",
                has_more=True,
            ),
            MagicMock(
                added=[_make_plaid_txn(transaction_id="2")],
                modified=[],
                removed=[],
                next_cursor="cursor_3",
                has_more=False,
            ),
        ]

        adapter = PlaidSyncAdapter(client, {})
        added, _modified, _removed_ids, cursor = adapter.fetch_transactions(
            access_token="token_abc",
            cursor="cursor_1",
        )

        assert len(added) == 2
        assert client.transactions_sync.call_count == 2
        assert cursor == "cursor_3"

    def test_modified_and_removed(self) -> None:
        client = MagicMock()
        client.transactions_sync.return_value = MagicMock(
            added=[_make_plaid_txn(transaction_id="1")],
            modified=[_make_plaid_txn(transaction_id="2")],
            removed=[MagicMock(transaction_id="3")],
            next_cursor="cursor_2",
            has_more=False,
        )

        adapter = PlaidSyncAdapter(client, {})
        added, modified, removed_ids, cursor = adapter.fetch_transactions(
            access_token="token_abc",
        )

        assert len(added) == 1
        assert len(modified) == 1
        assert removed_ids == ["3"]

    def test_empty_response(self) -> None:
        client = MagicMock()
        client.transactions_sync.return_value = MagicMock(
            added=[],
            modified=[],
            removed=[],
            next_cursor="cursor_1",
            has_more=False,
        )

        adapter = PlaidSyncAdapter(client, {})
        added, modified, removed_ids, cursor = adapter.fetch_transactions(
            access_token="token_abc",
        )

        assert len(added) == 0
        assert len(modified) == 0
        assert len(removed_ids) == 0
