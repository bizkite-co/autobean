"""boto3 store used by the books sync."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path


class S3ObjectStore:
    """Upload and delete keys in one bucket. Credentials come from the AWS session."""

    def __init__(self, bucket: str, client: Any) -> None:
        self.bucket = bucket
        self._client = client

    def upload(self, key: str, path: Path) -> None:
        self._client.upload_file(str(path), self.bucket, key)

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)
