import json
from datetime import date
from unittest.mock import ANY, MagicMock, patch

from src.orchestrator.sync import PlaidSyncOrchestrator


def _make_plaid_txn(**overrides: object) -> MagicMock:
    txn = MagicMock()
    txn.transaction_id = overrides.get("transaction_id", "txn_1")
    txn.amount = overrides.get("amount", 42.50)
    txn.iso_currency_code = overrides.get("iso_currency_code", "USD")
    txn.unofficial_currency_code = overrides.get("unofficial_currency_code", None)
    txn.date = overrides.get("date", date(2025, 1, 15))
    txn.name = overrides.get("name", "AMAZON MKTP US")
    txn.merchant_name = overrides.get("merchant_name", "Amazon")
    txn.pending = overrides.get("pending", False)
    txn.account_id = overrides.get("account_id", "plaid_acc_1")
    txn.payment_channel = overrides.get("payment_channel", "online")
    return txn


def test_orchestrator_sync_one_account() -> None:
    plaid_mock = MagicMock()
    plaid_mock.transactions_sync.return_value = MagicMock(
        added=[_make_plaid_txn()],
        modified=[],
        removed=[],
        next_cursor="cursor_next",
        has_more=False,
    )

    cursor_store = MagicMock()
    cursor_store.get_cursor.return_value = None

    dedup_store = MagicMock()
    dedup_store.get_processed_ids.return_value = set()

    s3_mock = MagicMock()

    orch = PlaidSyncOrchestrator(
        plaid_client=plaid_mock,
        cursor_store=cursor_store,
        dedup_store=dedup_store,
        s3_client=s3_mock,
        ledger_bucket="test-bucket",
    )

    results = orch.sync_all([
        {"access_token": "token_abc", "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"}},
    ])

    assert len(results) == 1
    assert results[0].access_token == "token_abc"
    assert results[0].new_transactions == 1
    assert results[0].cursor == "cursor_next"

    cursor_store.get_cursor.assert_called_once_with("token_abc")
    cursor_store.save_cursor.assert_called_once_with("token_abc", "cursor_next")
    dedup_store.mark_processed.assert_called_once_with("token_abc", {"txn_1"})
    s3_mock.put_object.assert_called_once()


def test_orchestrator_dedup_filters_known() -> None:
    plaid_mock = MagicMock()
    plaid_mock.transactions_sync.return_value = MagicMock(
        added=[_make_plaid_txn()],
        modified=[],
        removed=[],
        next_cursor="cursor_next",
        has_more=False,
    )

    cursor_store = MagicMock()
    cursor_store.get_cursor.return_value = None

    dedup_store = MagicMock()
    dedup_store.get_processed_ids.return_value = {"txn_1"}

    s3_mock = MagicMock()

    orch = PlaidSyncOrchestrator(
        plaid_client=plaid_mock,
        cursor_store=cursor_store,
        dedup_store=dedup_store,
        s3_client=s3_mock,
        ledger_bucket="test-bucket",
    )

    results = orch.sync_all([
        {"access_token": "token_abc", "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"}},
    ])

    assert results[0].new_transactions == 0
    s3_mock.put_object.assert_not_called()


def test_orchestrator_handles_removed() -> None:
    plaid_mock = MagicMock()
    plaid_mock.transactions_sync.return_value = MagicMock(
        added=[],
        modified=[],
        removed=[MagicMock(transaction_id="txn_1")],
        next_cursor="cursor_next",
        has_more=False,
    )

    cursor_store = MagicMock()
    cursor_store.get_cursor.return_value = None

    dedup_store = MagicMock()
    dedup_store.get_processed_ids.return_value = {"txn_1", "txn_2"}

    s3_mock = MagicMock()

    orch = PlaidSyncOrchestrator(
        plaid_client=plaid_mock,
        cursor_store=cursor_store,
        dedup_store=dedup_store,
        s3_client=s3_mock,
        ledger_bucket="test-bucket",
    )

    results = orch.sync_all([
        {"access_token": "token_abc", "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"}},
    ])

    assert results[0].new_transactions == 0
    assert results[0].removed_transactions == 1
    dedup_store.remove_ids.assert_called_once_with("token_abc", {"txn_1"})


def test_orchestrator_multiple_accounts() -> None:
    plaid_mock = MagicMock()

    def sync_side_effect(request: object) -> MagicMock:
        token = getattr(request, "access_token", "")
        if token == "token_a":
            return MagicMock(
                added=[_make_plaid_txn(transaction_id="txn_a")],
                modified=[],
                removed=[],
                next_cursor="cursor_a",
                has_more=False,
            )
        return MagicMock(
            added=[_make_plaid_txn(transaction_id="txn_b")],
            modified=[],
            removed=[],
            next_cursor="cursor_b",
            has_more=False,
        )

    plaid_mock.transactions_sync.side_effect = sync_side_effect

    cursor_store = MagicMock()
    cursor_store.get_cursor.return_value = None

    dedup_store = MagicMock()
    dedup_store.get_processed_ids.return_value = set()

    s3_mock = MagicMock()

    orch = PlaidSyncOrchestrator(
        plaid_client=plaid_mock,
        cursor_store=cursor_store,
        dedup_store=dedup_store,
        s3_client=s3_mock,
        ledger_bucket="test-bucket",
    )

    results = orch.sync_all([
        {"access_token": "token_a", "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"}},
        {"access_token": "token_b", "account_ids": {"plaid_acc_2": "Assets:Bank:Savings"}},
    ])

    assert len(results) == 2
    assert results[0].access_token == "token_a"
    assert results[0].new_transactions == 1
    assert results[1].access_token == "token_b"
    assert results[1].new_transactions == 1
    assert cursor_store.get_cursor.call_count == 2
    assert cursor_store.save_cursor.call_count == 2
    assert dedup_store.mark_processed.call_count == 2
