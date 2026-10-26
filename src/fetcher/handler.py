import json
import os
from datetime import UTC, datetime

import boto3

from src.adapters.beancount_target import format_transactions
from src.adapters.cursor_store import S3CursorStore
from src.adapters.dedup_store import S3DedupStore
from src.adapters.plaid_source import PlaidClientFactory
from src.logger import get_logger
from src.orchestrator.sync import PlaidSyncOrchestrator

logger = get_logger("autobean.fetcher")

LEDGER_BUCKET = os.environ.get("LEDGER_BUCKET", "autobean-ledger-dev")
PLAID_SECRET_ARN = os.environ.get(
    "PLAID_SECRET_ARN",
    "arn:aws:secretsmanager:us-east-1:000000000000:secret:autobean/plaid",
)


def handler(_event: dict, _context: object) -> dict[str, str]:
    logger.info("Starting Plaid sync execution", extra={"event": _event})
    try:
        secrets = boto3.client("secretsmanager").get_secret_value(SecretId=PLAID_SECRET_ARN)
        plaid_creds = json.loads(secrets["SecretString"])

        client = PlaidClientFactory.create_client(
            client_id=plaid_creds["PLAID_CLIENT_ID"],
            secret=plaid_creds["PLAID_SECRET"],
            environment=plaid_creds.get("PLAID_ENVIRONMENT", "sandbox"),
        )

        s3 = boto3.client("s3")
        orchestrator = PlaidSyncOrchestrator(
            plaid_client=client,
            cursor_store=S3CursorStore(bucket=LEDGER_BUCKET, prefix="plaid_cursors/", s3_client=s3),
            dedup_store=S3DedupStore(bucket=LEDGER_BUCKET, prefix="dedup/", s3_client=s3),
        )

        results = orchestrator.sync_all(plaid_creds.get("accounts", []))

        total_added = 0
        for result in results:
            entries = result.new_transactions + result.modified_transactions
            if entries:
                journal = format_transactions(entries)
                key = f"ledger/{datetime.now(UTC).strftime('%Y/%m/%d')}/{result.access_token}.beancount"
                s3.put_object(
                    Bucket=LEDGER_BUCKET,
                    Key=key,
                    Body=journal.encode(),
                    ContentType="text/plain",
                )
            total_added += len(result.new_transactions)

        logger.info(
            "Plaid sync completed successfully",
            extra={"accounts_processed": len(results), "transactions_added": total_added},
        )
        return {
            "status": "ok",
            "accounts_processed": str(len(results)),
            "transactions_added": str(total_added),
            "timestamp": datetime.now(UTC).isoformat(),
        }
    except Exception as exc:
        logger.error(
            "Plaid sync execution failed",
            exc_info=True,
            extra={"error_type": type(exc).__name__, "error_message": str(exc)},
        )
        raise
