import json
import os
from datetime import datetime, timezone

import boto3

from src.adapters.beancount_target import format_transactions
from src.adapters.cursor_store import S3CursorStore
from src.adapters.dedup_store import S3DedupStore
from src.adapters.plaid_source import PlaidClientFactory, PlaidSyncAdapter
from src.models.account import AccountName

LEDGER_BUCKET = os.environ.get("LEDGER_BUCKET", "autobean-ledger-dev")
PLAID_SECRET_ARN = os.environ.get(
    "PLAID_SECRET_ARN",
    "arn:aws:secretsmanager:us-east-1:000000000000:secret:autobean/plaid",
)


def handler(event: dict, context: object) -> dict[str, str]:
    secrets = boto3.client("secretsmanager").get_secret_value(SecretId=PLAID_SECRET_ARN)
    plaid_creds = json.loads(secrets["SecretString"])

    client = PlaidClientFactory.create_client(
        client_id=plaid_creds["PLAID_CLIENT_ID"],
        secret=plaid_creds["PLAID_SECRET"],
        environment=plaid_creds.get("PLAID_ENVIRONMENT", "sandbox"),
    )

    s3 = boto3.client("s3")
    cursor_store = S3CursorStore(bucket=LEDGER_BUCKET, prefix="plaid_cursors/", s3_client=s3)
    dedup_store = S3DedupStore(bucket=LEDGER_BUCKET, prefix="dedup/", s3_client=s3)

    total_added = 0
    accounts_processed = 0

    for account_config in plaid_creds.get("accounts", []):
        access_token = account_config["access_token"]

        account_id_to_name = {
            pid: AccountName.from_string(name)
            for pid, name in account_config.get("account_ids", {}).items()
        }

        adapter = PlaidSyncAdapter(client, account_id_to_name)
        cursor = cursor_store.get_cursor(access_token)

        added, modified, removed_ids, next_cursor = adapter.fetch_transactions(
            access_token=access_token,
            cursor=cursor,
        )

        processed_ids = dedup_store.get_processed_ids(access_token)
        new_added = [t for t in added if t.metadata.get("plaid_id", "") not in processed_ids]
        new_ids = {t.metadata.get("plaid_id", "") for t in new_added}
        modified_ids = {t.metadata.get("plaid_id", "") for t in modified}
        all_new_ids = new_ids | modified_ids
        all_new_ids.discard("")

        if removed_ids:
            dedup_store.remove_ids(access_token, set(removed_ids))

        if new_added or modified:
            journal = format_transactions(new_added + modified)
            key = f"ledger/{datetime.now(timezone.utc).strftime('%Y/%m/%d')}/{access_token}.beancount"
            s3.put_object(
                Bucket=LEDGER_BUCKET,
                Key=key,
                Body=journal.encode(),
                ContentType="text/plain",
            )

        if all_new_ids:
            dedup_store.mark_processed(access_token, all_new_ids)

        if next_cursor:
            cursor_store.save_cursor(access_token, next_cursor)

        total_added += len(new_added)
        accounts_processed += 1

    return {
        "status": "ok",
        "accounts_processed": str(accounts_processed),
        "transactions_added": str(total_added),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
