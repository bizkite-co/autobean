import json
import os
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from uuid import uuid4

import boto3

from src.invoice.email_renderer import render_invoice_email, render_plain_text
from src.invoice.generator import generate_invoice_pdf
from src.invoice.models import Invoice
from src.invoice.transport import send_message
from src.logger import get_logger

logger = get_logger("autobean.invoicing")


def handler(event: dict, _context: object) -> dict[str, object]:
    """Generate an invoice PDF, store it in S3, and send it with the configured mail transport.

    If triggered by EventBridge schedule or action='process_due', processes all due pending invoices.
    """
    logger.info("Starting invoice handler execution", extra={"event_keys": list(event.keys())})
    try:
        if event.get("source") == "aws.events" or event.get("action") == "process_due":
            from src.invoice.service import DefaultInvoiceManager

            service = DefaultInvoiceManager()
            processed = service.process_due_invoices()
            logger.info(
                "Processed due invoices",
                extra={
                    "processed_count": len(processed),
                    "invoices": [p[0].invoice_id for p in processed],
                },
            )
            return {
                "status": "ok",
                "action": "process_due",
                "processed_count": str(len(processed)),
                "invoices": ",".join(p[0].invoice_id for p in processed),
            }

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
        message_id = send_message(
            from_email,
            to_email,
            _raw_message(invoice, from_email, to_email, pdf, template_dir=template_dir),
        )
        logger.info(
            "Invoice successfully generated and sent",
            extra={
                "invoice_id": invoice.invoice_id,
                "s3_key": key,
                "message_id": message_id,
                "recipient": to_email,
            },
        )
        return {
            "status": "ok",
            "invoice_id": invoice.invoice_id,
            "key": key,
            "message_id": message_id,
        }
    except Exception as exc:
        logger.error(
            "Invoice handler execution failed",
            exc_info=True,
            extra={
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )
        raise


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


def _raw_message(
    invoice: Invoice,
    from_email: str,
    to_email: str,
    pdf: bytes,
    *,
    template_dir: str = "templates",
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
) -> str:
    message = MIMEMultipart("mixed")
    message["Subject"] = f"Invoice {invoice.invoice_id}"
    message["From"] = from_email
    message["To"] = to_email
    if cc_emails:
        message["Cc"] = ", ".join(cc_emails)
    if bcc_emails:
        message["Bcc"] = ", ".join(bcc_emails)
    message["Message-ID"] = f"<{uuid4()}@bizkite.net>"

    # Render alternative parts: plain text and responsive HTML
    plain, rich_html = render_invoice_email(invoice)
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain, "plain", "utf-8"))
    alt.attach(MIMEText(rich_html, "html", "utf-8"))

    # Bundle inline logo in multipart/related if template asset is available
    logo_file = Path(template_dir) / "sky-kite.png"
    if logo_file.exists():
        related = MIMEMultipart("related")
        related.attach(alt)
        img = MIMEImage(logo_file.read_bytes(), _subtype="png")
        img.add_header("Content-ID", "<bizkite-logo>")
        img.add_header("Content-Disposition", "inline", filename="sky-kite.png")
        related.attach(img)
        message.attach(related)
    else:
        message.attach(alt)

    attachment = MIMEApplication(pdf, _subtype="pdf")
    attachment.add_header(
        "Content-Disposition",
        "attachment",
        filename=f"invoice-{invoice.invoice_id}.pdf",
    )
    message.attach(attachment)
    return message.as_string()


def _body(invoice: Invoice) -> str:
    return render_plain_text(invoice)
