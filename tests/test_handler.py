import json
from datetime import date
from unittest.mock import ANY, MagicMock, patch

from botocore.exceptions import ClientError

from src.fetcher.handler import handler


def _plaid_txn(**overrides: object) -> MagicMock:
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


@patch("src.fetcher.handler.boto3.client")
@patch("src.fetcher.handler.PlaidClientFactory.create_client")
def test_handler_processes_accounts(
    mock_create_client: MagicMock,
    mock_boto_client: MagicMock,
) -> None:
    secrets_mock = MagicMock()
    s3_mock = MagicMock()
    s3_mock.get_object.return_value = {
        "Body": MagicMock(read=lambda: json.dumps({"cursor": "cursor_start", "updated_at": "2025-01-01T00:00:00"}).encode()),
    }
    mock_boto_client.side_effect = lambda service, **kwargs: {
        "secretsmanager": secrets_mock,
        "s3": s3_mock,
    }.get(service)

    secrets_mock.get_secret_value.return_value = {
        "SecretString": json.dumps({
            "PLAID_CLIENT_ID": "client_123",
            "PLAID_SECRET": "secret_456",
            "PLAID_ENVIRONMENT": "sandbox",
            "accounts": [
                {
                    "access_token": "token_abc",
                    "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"},
                },
            ],
        }),
    }

    plaid_api_mock = MagicMock()
    mock_create_client.return_value = plaid_api_mock

    plaid_api_mock.transactions_sync.return_value = MagicMock(
        added=[_plaid_txn()],
        modified=[],
        removed=[],
        next_cursor="cursor_next",
        has_more=False,
    )

    result = handler({}, MagicMock())

    assert result["status"] == "ok"
    assert result["accounts_processed"] == "1"
    assert result["transactions_added"] == "1"
    s3_mock.put_object.assert_any_call(
        Bucket=ANY,
        Key=ANY,
        Body=ANY,
        ContentType="text/plain",
    )


@patch("src.fetcher.handler.boto3.client")
@patch("src.fetcher.handler.PlaidClientFactory.create_client")
def test_handler_no_transactions(
    mock_create_client: MagicMock,
    mock_boto_client: MagicMock,
) -> None:
    secrets_mock = MagicMock()
    s3_mock = MagicMock()
    s3_mock.get_object.side_effect = ClientError(
        error_response={"Error": {"Code": "NoSuchKey"}},
        operation_name="GetObject",
    )
    mock_boto_client.side_effect = lambda service, **kwargs: {
        "secretsmanager": secrets_mock,
        "s3": s3_mock,
    }.get(service)

    secrets_mock.get_secret_value.return_value = {
        "SecretString": json.dumps({
            "PLAID_CLIENT_ID": "client_123",
            "PLAID_SECRET": "secret_456",
            "PLAID_ENVIRONMENT": "sandbox",
            "accounts": [
                {
                    "access_token": "token_abc",
                    "account_ids": {},
                },
            ],
        }),
    }

    plaid_api_mock = MagicMock()
    mock_create_client.return_value = plaid_api_mock
    plaid_api_mock.transactions_sync.return_value = MagicMock(
        added=[],
        modified=[],
        removed=[],
        next_cursor="cursor_same",
        has_more=False,
    )

    result = handler({}, MagicMock())

    assert result["status"] == "ok"
    assert result["transactions_added"] == "0"
    for call_args in s3_mock.put_object.call_args_list:
        assert call_args[1]["ContentType"] == "application/json", "expected no journal write"


@patch("src.fetcher.handler.boto3.client")
@patch("src.fetcher.handler.PlaidClientFactory.create_client")
def test_handler_removed_transactions_cleared_from_dedup(
    mock_create_client: MagicMock,
    mock_boto_client: MagicMock,
) -> None:
    secrets_mock = MagicMock()
    s3_mock = MagicMock()

    def get_object_side_effect(Bucket: str = "", Key: str = "") -> dict:
        if "dedup/" in Key:
            return {
                "Body": MagicMock(read=lambda: json.dumps({"processed_ids": ["txn_1", "txn_2"]}).encode()),
            }
        return {
            "Body": MagicMock(read=lambda: json.dumps({"cursor": "cursor_start"}).encode()),
        }

    s3_mock.get_object.side_effect = get_object_side_effect
    mock_boto_client.side_effect = lambda service, **kwargs: {
        "secretsmanager": secrets_mock,
        "s3": s3_mock,
    }.get(service)

    secrets_mock.get_secret_value.return_value = {
        "SecretString": json.dumps({
            "PLAID_CLIENT_ID": "client_123",
            "PLAID_SECRET": "secret_456",
            "PLAID_ENVIRONMENT": "sandbox",
            "accounts": [
                {
                    "access_token": "token_abc",
                    "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"},
                },
            ],
        }),
    }

    plaid_api_mock = MagicMock()
    mock_create_client.return_value = plaid_api_mock
    plaid_api_mock.transactions_sync.return_value = MagicMock(
        added=[],
        modified=[],
        removed=[MagicMock(transaction_id="txn_1")],
        next_cursor="cursor_next",
        has_more=False,
    )

    result = handler({}, MagicMock())

    assert result["status"] == "ok"
    dedup_calls = [
        c for c in s3_mock.put_object.call_args_list
        if "dedup/" in c[1]["Key"]
    ]
    assert len(dedup_calls) == 1
    body = dedup_calls[0][1]["Body"].decode()
    dedup_data = json.loads(body)
    assert "txn_1" not in dedup_data["processed_ids"]
    assert "txn_2" in dedup_data["processed_ids"]


@patch("src.fetcher.handler.boto3.client")
@patch("src.fetcher.handler.PlaidClientFactory.create_client")
def test_handler_dedup_skips_processed_transactions(
    mock_create_client: MagicMock,
    mock_boto_client: MagicMock,
) -> None:
    secrets_mock = MagicMock()
    s3_mock = MagicMock()

    def get_object_side_effect(Bucket: str = "", Key: str = "") -> dict:
        if "dedup/" in Key:
            return {
                "Body": MagicMock(read=lambda: json.dumps({"processed_ids": ["txn_1"]}).encode()),
            }
        return {
            "Body": MagicMock(read=lambda: json.dumps({"cursor": "cursor_start"}).encode()),
        }

    s3_mock.get_object.side_effect = get_object_side_effect
    mock_boto_client.side_effect = lambda service, **kwargs: {
        "secretsmanager": secrets_mock,
        "s3": s3_mock,
    }.get(service)

    secrets_mock.get_secret_value.return_value = {
        "SecretString": json.dumps({
            "PLAID_CLIENT_ID": "client_123",
            "PLAID_SECRET": "secret_456",
            "PLAID_ENVIRONMENT": "sandbox",
            "accounts": [
                {
                    "access_token": "token_abc",
                    "account_ids": {"plaid_acc_1": "Assets:Bank:Checking"},
                },
            ],
        }),
    }

    plaid_api_mock = MagicMock()
    mock_create_client.return_value = plaid_api_mock
    plaid_api_mock.transactions_sync.return_value = MagicMock(
        added=[_plaid_txn()],
        modified=[],
        removed=[],
        next_cursor="cursor_next",
        has_more=False,
    )

    result = handler({}, MagicMock())

    assert result["status"] == "ok"
    assert result["transactions_added"] == "0"
    for call_args in s3_mock.put_object.call_args_list:
        assert call_args[1]["ContentType"] == "application/json", "expected no journal write"
