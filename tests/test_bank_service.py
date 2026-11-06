import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.bank.service import (
    BankAccountInfo,
    DefaultBankConnectionService,
    suggest_beancount_account,
)
from src.bank.store import AccountsStore


def test_suggest_beancount_account() -> None:
    assert suggest_beancount_account("depository", "checking") == "Assets:Bank:Checking"
    assert suggest_beancount_account("depository", "savings") == "Assets:Bank:Savings"
    assert suggest_beancount_account("credit", "credit card", institution="Chase") == "Assets:CreditCards:Chase"
    assert suggest_beancount_account("credit", "credit card", institution="American Express") == "Assets:CreditCards:AmericanExpress"
    assert suggest_beancount_account("loan", "mortgage") == "Liabilities:Loans"
    assert suggest_beancount_account("investment", None) == "Assets:Investments"


def test_accounts_store(tmp_path: Path) -> None:
    config_file = tmp_path / "accounts.json"
    store = AccountsStore(config_path=config_file)

    assert store.load_accounts() == []

    # Add account
    store.add_or_update_account(
        access_token="tok_123",
        account_ids={"acc_1": "Assets:Bank:Checking"},
        item_id="item_abc",
        institution_name="Chase",
    )
    loaded = store.load_accounts()
    assert len(loaded) == 1
    assert loaded[0]["access_token"] == "tok_123"
    assert loaded[0]["account_ids"] == {"acc_1": "Assets:Bank:Checking"}
    assert loaded[0]["institution_name"] == "Chase"

    # Update existing account
    store.add_or_update_account(
        access_token="tok_123",
        account_ids={"acc_2": "Assets:Bank:Savings"},
    )
    loaded = store.load_accounts()
    assert len(loaded) == 1
    assert loaded[0]["account_ids"] == {
        "acc_1": "Assets:Bank:Checking",
        "acc_2": "Assets:Bank:Savings",
    }

    # Remove account
    assert store.remove_account("tok_123") is True
    assert store.load_accounts() == []
    assert store.remove_account("tok_123") is False


def test_create_link_token() -> None:
    mock_client = MagicMock()
    mock_client.link_token_create.return_value = MagicMock(link_token="link-test-123")

    service = DefaultBankConnectionService(client=mock_client, store=AccountsStore())
    token = service.create_link_token()
    assert token == "link-test-123"
    mock_client.link_token_create.assert_called_once()


def test_create_link_token_update_mode() -> None:
    mock_client = MagicMock()
    mock_client.link_token_create.return_value = MagicMock(link_token="link-update-456")

    service = DefaultBankConnectionService(client=mock_client, store=AccountsStore())
    token = service.create_link_token(update_access_token="access-old-token")
    assert token == "link-update-456"

    call_args = mock_client.link_token_create.call_args[0][0]
    assert call_args.access_token == "access-old-token"


def test_exchange_public_token() -> None:
    mock_client = MagicMock()
    mock_client.item_public_token_exchange.return_value = MagicMock(
        access_token="access-new-789",
        item_id="item-xyz",
    )

    service = DefaultBankConnectionService(client=mock_client, store=AccountsStore())
    access_token, item_id = service.exchange_public_token("public-test-token")
    assert access_token == "access-new-789"
    assert item_id == "item-xyz"


def test_create_sandbox_item(tmp_path: Path) -> None:
    mock_client = MagicMock()
    mock_client.sandbox_public_token_create.return_value = MagicMock(public_token="public-sandbox-123")
    mock_client.item_public_token_exchange.return_value = MagicMock(
        access_token="access-sandbox-999",
        item_id="item-sandbox-888",
    )

    mock_account = MagicMock()
    mock_account.account_id = "acc-chk"
    mock_account.mask = "1111"
    mock_account.name = "Plaid Checking"
    mock_account.type = "depository"
    mock_account.subtype = "checking"
    mock_client.accounts_get.return_value = MagicMock(accounts=[mock_account])

    store = AccountsStore(config_path=tmp_path / "accounts.json")
    service = DefaultBankConnectionService(client=mock_client, store=store)

    access_token, item_id, accounts = service.create_sandbox_item()
    assert access_token == "access-sandbox-999"
    assert item_id == "item-sandbox-888"
    assert len(accounts) == 1
    assert accounts[0].account_id == "acc-chk"
    assert accounts[0].suggested_beancount_account == "Assets:Bank:Checking"

    service.register_connected_account(
        access_token=access_token,
        item_id=item_id,
        accounts=accounts,
        institution="First Platypus Bank (Sandbox)",
    )

    saved = store.load_accounts()
    assert len(saved) == 1
    assert saved[0]["access_token"] == "access-sandbox-999"
    assert saved[0]["account_ids"] == {"acc-chk": "Assets:Bank:Checking"}
