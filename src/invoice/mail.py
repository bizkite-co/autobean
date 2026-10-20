from datetime import date
from decimal import Decimal

import boto3

from src.invoice.generator import generate_invoice_pdf
from src.invoice.handler import _raw_message
from src.invoice.models import Invoice, LineItem, Party
from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_TEST_TO_EMAIL


def send_invoice_email(invoice: Invoice, *, to_email: str, from_email: str, template_dir: str = "templates") -> str:
    """Render the invoice and send it through SES. Returns the SES message id."""
    pdf = generate_invoice_pdf(invoice, template_dir)
    sent = boto3.client("ses").send_raw_email(
        Source=from_email,
        Destinations=[to_email],
        RawMessage={"Data": _raw_message(invoice, from_email, to_email, pdf)},
    )
    return str(sent["MessageId"])


def test_invoice() -> Invoice:
    """A one-dollar invoice addressed to the configured test recipient."""
    today = date.today()
    return Invoice(
        invoice_id="TEST",
        client_name="BizKite Test",
        client_email=INVOICE_TEST_TO_EMAIL,
        issue_date=today,
        due_date=today,
        issuer=Party(
            name="BizKite LLC",
            address_lines=["2108 N ST #7694", "Sacramento, CA 95816"],
            email=INVOICE_FROM_EMAIL,
            phone="+1 (714) 900-3710",
            website="https://bizkite.net",
        ),
        line_items=[
            LineItem(
                product="Test invoice",
                description="Autobean test invoice.\n\n# Work to be performed\n\n* Confirm the BizKite logo renders.",
                unit_price=Decimal("1.00"),
            )
        ],
        notes="This is a test invoice.",
    )


def send_test_invoice() -> str:
    """Send the sample invoice from INVOICE_FROM_EMAIL to INVOICE_TEST_TO_EMAIL."""
    return send_invoice_email(test_invoice(), to_email=INVOICE_TEST_TO_EMAIL, from_email=INVOICE_FROM_EMAIL)
