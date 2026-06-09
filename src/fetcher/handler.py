import json
import os
from datetime import datetime, timezone

import boto3

from .convert import csv_to_beancount

RAW_BUCKET = os.environ["RAW_BUCKET"]
LEDGER_BUCKET = os.environ["LEDGER_BUCKET"]
PLAID_SECRET_ARN = os.environ.get("PLAID_SECRET_ARN", "arn:aws:secretsmanager:us-east-1:000000000000:secret:autobean/plaid")


def handler(event: dict, context: object) -> dict[str, str]:
    secrets = boto3.client("secretsmanager").get_secret_value(SecretId=PLAID_SECRET_ARN)
    plaid_creds = json.loads(secrets["SecretString"])

    # TODO: Initialize Plaid client with plaid_creds
    # TODO: Call Plaid /transactions/sync for each account
    # TODO: Write raw CSV to RAW_BUCKET
    # TODO: Call csv_to_beancount() and write result to LEDGER_BUCKET

    timestamp = datetime.now(timezone.utc).isoformat()
    return {"status": "ok", "timestamp": timestamp, "message": "Stub — Phase 2 implementation pending"}
