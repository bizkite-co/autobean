import json
import os

import boto3

from .generator import generate_invoice_pdf

INVOICE_BUCKET = os.environ["INVOICE_BUCKET"]


def handler(event, context):
    # TODO: Parse invoice data from event
    # TODO: Call generate_invoice_pdf() → save to S3
    # TODO: Send email via SES with PDF attachment

    ses = boto3.client("ses")
    s3 = boto3.client("s3")

    return {"status": "ok", "message": "Stub — Phase 4 implementation pending"}
