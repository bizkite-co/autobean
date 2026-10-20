import json
import os
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from uuid import uuid4

import boto3

from src.invoice.generator import generate_invoice_pdf
from src.invoice.models import Invoice
from src.invoice.transport import send_message


def handler(event: dict, _context: object) -> dict[str, str]:
    """Generate an invoice PDF, store it in S3, and send it with the configured mail transport."""
    invoice = invoice_from_event(event)
    to_email = _recipient(invoice)
    from_email = os.environ["INVOICE_FROM_EMAIL"]
    if not from_email.strip():
        raise ValueError("INVOICE_FROM_EMAIL is empty")
    bucket = os.environ["INVOICE_BUCKET"]
    template_dir = os.environ.get("INVOICE_TEMPLATE_DIR", "templates")

    pdf = generate_invoice_pdf(invoice, template_dir)
    key = f"invoices/{invoice.issue_date.isoformat()}/{invoice.invoice_id}.pdf"
    boto3.client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=pdf,
        ContentType="application/pdf",
    )
    message_id = send_message(from_email, to_email, _raw_message(invoice, from_email, to_email, pdf))
    return {
        "status": "ok",
        "invoice_id": invoice.invoice_id,
        "key": key,
        "message_id": message_id,
    }


def invoice_from_event(event: dict) -> Invoice:
    """Accept a direct payload, an EventBridge detail, or an API Gateway body."""
    payload: object = event
    if isinstance(event.get("body"), str):
        payload = json.loads(event["body"])
    elif isinstance(event.get("detail"), dict):
        payload = event["detail"]
    if isinstance(payload, dict) and isinstance(payload.get("invoice"), dict):
        payload = payload["invoice"]
    return Invoice.model_validate(payload)


def _recipient(invoice: Invoice) -> str:
    email = invoice.client_email
    if not email and invoice.bill_to is not None:
        email = invoice.bill_to.email
    if not email:
        raise ValueError("invoice has no client email")
    return email


def _raw_message(invoice: Invoice, from_email: str, to_email: str, pdf: bytes) -> str:
    message = MIMEMultipart()
    message["Subject"] = f"Invoice {invoice.invoice_id}"
    message["From"] = from_email
    message["To"] = to_email
    message["Message-ID"] = f"<{uuid4()}@bizkite.net>"
    message.attach(MIMEText(_body(invoice), "plain"))
    attachment = MIMEApplication(pdf, _subtype="pdf")
    attachment.add_header(
        "Content-Disposition",
        "attachment",
        filename=f"invoice-{invoice.invoice_id}.pdf",
    )
    message.attach(attachment)
    return message.as_string()


def _body(invoice: Invoice) -> str:
    lines = [
        f"Invoice {invoice.invoice_id}",
        f"Bill to: {invoice.resolved_bill_to().name}",
        f"Issue date: {invoice.issue_date.isoformat()}",
        f"Due date: {invoice.due_date.isoformat()}",
        f"Total: {invoice.subtotal}",
    ]
    if invoice.pay_url:
        lines.append(f"View and pay: {invoice.pay_url}")
    return "\n".join(lines) + "\n"
