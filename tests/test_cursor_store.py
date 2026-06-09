import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from src.adapters.cursor_store import S3CursorStore


def test_get_cursor_exists() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.return_value = {
        "Body": MagicMock(read=lambda: json.dumps({"cursor": "cursor_abc", "updated_at": "2025-01-01T00:00:00"}).encode()),
    }

    store = S3CursorStore(bucket="test-bucket", s3_client=s3_mock)
    result = store.get_cursor("token_abc")

    assert result == "cursor_abc"
    s3_mock.get_object.assert_called_once_with(Bucket="test-bucket", Key="plaid_cursors/token_abc")


def test_get_cursor_not_found() -> None:
    s3_mock = MagicMock()
    s3_mock.get_object.side_effect = ClientError(
        error_response={"Error": {"Code": "NoSuchKey"}},
        operation_name="GetObject",
    )

    store = S3CursorStore(bucket="test-bucket", s3_client=s3_mock)
    result = store.get_cursor("token_abc")

    assert result is None


def test_save_cursor() -> None:
    s3_mock = MagicMock()

    store = S3CursorStore(bucket="test-bucket", s3_client=s3_mock)
    store.save_cursor("token_abc", "cursor_xyz")

    s3_mock.put_object.assert_called_once()
    call_kwargs = s3_mock.put_object.call_args[1]
    assert call_kwargs["Bucket"] == "test-bucket"
    assert call_kwargs["Key"] == "plaid_cursors/token_abc"
    assert call_kwargs["ContentType"] == "application/json"

    body = json.loads(call_kwargs["Body"].decode())
    assert body["cursor"] == "cursor_xyz"
    assert "updated_at" in body
