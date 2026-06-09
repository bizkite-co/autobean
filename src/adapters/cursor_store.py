import json
from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.exceptions import ClientError


class S3CursorStore:
    def __init__(self, bucket: str, prefix: str = "plaid_cursors/", s3_client: Any = None) -> None:
        self._bucket = bucket
        self._prefix = prefix
        self._s3 = s3_client or boto3.client("s3")

    def _key(self, access_token: str) -> str:
        return f"{self._prefix}{access_token}"

    def get_cursor(self, access_token: str) -> str | None:
        try:
            response = self._s3.get_object(Bucket=self._bucket, Key=self._key(access_token))
            data: dict[str, Any] = json.loads(response["Body"].read().decode())
            return data.get("cursor")
        except ClientError as e:
            if e.response["Error"]["Code"] == "NoSuchKey":
                return None
            raise

    def save_cursor(self, access_token: str, cursor: str) -> None:
        data = json.dumps({
            "cursor": cursor,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        self._s3.put_object(
            Bucket=self._bucket,
            Key=self._key(access_token),
            Body=data.encode(),
            ContentType="application/json",
        )
