import json
from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.exceptions import ClientError


class S3DedupStore:
    def __init__(self, bucket: str, prefix: str = "dedup/", s3_client: Any = None) -> None:
        self._bucket = bucket
        self._prefix = prefix
        self._s3 = s3_client or boto3.client("s3")

    def _key(self, access_token: str) -> str:
        return f"{self._prefix}{access_token}"

    def get_processed_ids(self, access_token: str) -> set[str]:
        try:
            response = self._s3.get_object(Bucket=self._bucket, Key=self._key(access_token))
            data: dict[str, Any] = json.loads(response["Body"].read().decode())
            return set(data.get("processed_ids", []))
        except ClientError as e:
            if e.response["Error"]["Code"] == "NoSuchKey":
                return set()
            raise

    def mark_processed(self, access_token: str, ids: set[str]) -> None:
        existing = self.get_processed_ids(access_token)
        merged = existing | ids
        self._write_ids(access_token, merged)

    def remove_ids(self, access_token: str, ids: set[str]) -> None:
        existing = self.get_processed_ids(access_token)
        remaining = existing - ids
        self._write_ids(access_token, remaining)

    def _write_ids(self, access_token: str, ids: set[str]) -> None:
        data = json.dumps({
            "processed_ids": sorted(ids),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        self._s3.put_object(
            Bucket=self._bucket,
            Key=self._key(access_token),
            Body=data.encode(),
            ContentType="application/json",
        )
