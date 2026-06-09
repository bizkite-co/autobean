import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from src.adapters.dedup_store import S3DedupStore


def test_get_processed_ids_empty() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.side_effect = ClientError(
        error_response={"Error": {"Code": "NoSuchKey"}},
        operation_name="GetObject",
    )

    store = S3DedupStore(bucket="test-bucket", s3_client=s3_mock)
    result = store.get_processed_ids("token_abc")

    assert result == set()


def test_get_processed_ids_existing() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.return_value = {
        "Body": MagicMock(read=lambda: json.dumps({
            "processed_ids": ["txn_1", "txn_2"],
            "updated_at": "2025-01-01T00:00:00",
        }).encode()),
    }

    store = S3DedupStore(bucket="test-bucket", s3_client=s3_mock)
    result = store.get_processed_ids("token_abc")

    assert result == {"txn_1", "txn_2"}
    s3_mock.get_object.assert_called_once_with(Bucket="test-bucket", Key="dedup/token_abc")


def test_mark_processed_new() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.side_effect = ClientError(
        error_response={"Error": {"Code": "NoSuchKey"}},
        operation_name="GetObject",
    )

    store = S3DedupStore(bucket="test-bucket", s3_client=s3_mock)
    store.mark_processed("token_abc", {"txn_1", "txn_2"})

    s3_mock.put_object.assert_called_once()
    call_kwargs = s3_mock.put_object.call_args[1]
    assert call_kwargs["Bucket"] == "test-bucket"
    assert call_kwargs["Key"] == "dedup/token_abc"

    body = json.loads(call_kwargs["Body"].decode())
    assert set(body["processed_ids"]) == {"txn_1", "txn_2"}


def test_mark_processed_merge() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.return_value = {
        "Body": MagicMock(read=lambda: json.dumps({
            "processed_ids": ["txn_1"],
            "updated_at": "2025-01-01T00:00:00",
        }).encode()),
    }

    store = S3DedupStore(bucket="test-bucket", s3_client=s3_mock)
    store.mark_processed("token_abc", {"txn_2"})

    body = json.loads(s3_mock.put_object.call_args[1]["Body"].decode())
    assert set(body["processed_ids"]) == {"txn_1", "txn_2"}


def test_remove_ids() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.return_value = {
        "Body": MagicMock(read=lambda: json.dumps({
            "processed_ids": ["txn_1", "txn_2", "txn_3"],
            "updated_at": "2025-01-01T00:00:00",
        }).encode()),
    }

    store = S3DedupStore(bucket="test-bucket", s3_client=s3_mock)
    store.remove_ids("token_abc", {"txn_2"})

    body = json.loads(s3_mock.put_object.call_args[1]["Body"].decode())
    assert set(body["processed_ids"]) == {"txn_1", "txn_3"}
