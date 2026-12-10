from datetime import date
from decimal import Decimal

from src.invoice.generator import generate_invoice_pdf
from src.invoice.handler import _raw_message
from src.invoice.models import Invoice, LineItem, Party
from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_PHONE, INVOICE_TEST_TO_EMAIL
from src.invoice.transport import send_message


def send_invoice_email(
    invoice: Invoice,
    *,
    to_email: str,
    from_email: str,
    template_dir: str = "templates",
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
) -> str:
    """Render the invoice and send it with the configured transport. Returns the message id."""
    pdf = generate_invoice_pdf(invoice, template_dir)
    return send_message(
        from_email,
        to_email,
        _raw_message(
            invoice,
            from_email,
            to_email,
            pdf,
            template_dir=template_dir,
            cc_emails=cc_emails,
            bcc_emails=bcc_emails,
        ),
    )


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
            phone=INVOICE_PHONE,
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
        pay_url="https://checkout.stripe.com/c/pay/cs_test_sample",
    )


def send_test_invoice() -> str:
    """Send the sample invoice from INVOICE_FROM_EMAIL to INVOICE_TEST_TO_EMAIL."""
    return send_invoice_email(test_invoice(), to_email=INVOICE_TEST_TO_EMAIL, from_email=INVOICE_FROM_EMAIL)


def client_test_invoice(
    client_id: str,
    *,
    to_email: str = INVOICE_TEST_TO_EMAIL,
    invoice_id: str | None = None,
    pay_url: str = "",
) -> Invoice:
    """Build a test invoice for a registered client, addressed safely to to_email."""
    from src.invoice.client_store import TomlClientDirectory
    from src.invoice.clients import WorkDisposition, draft_retainer_invoice

    record = TomlClientDirectory().load(client_id)
    # In test mode, treat unclassified added work as retainer disposition so layout renders
    added = [
        item.model_copy(update={"disposition": WorkDisposition.retainer}) if item.disposition is None else item
        for item in record.added
    ]
    today = date.today()
    from datetime import timedelta
    meta = record.invoice
    inv_id = invoice_id or (meta and meta.id) or "TEST-1062"
    issue_d = (meta and meta.date) or today
    due_d = (meta and meta.due_date) or (issue_d + timedelta(days=record.agreement.net_days))
    terms = (meta.payment_terms if meta else None) or record.agreement.payment_terms
    svc_period = (meta.service_period if meta else "") or ""
    svc_start = meta.service_start if meta else None
    svc_end = meta.service_end if meta else None

    return draft_retainer_invoice(
        record.company,
        record.agreement,
        added,
        reimbursements=record.reimbursements,
        invoice_id=inv_id,
        issue_date=issue_d,
        due_date=due_d,
        issuer=Party(
            name="BizKite LLC",
            address_lines=["2108 N ST #7694", "Sacramento, CA 95816"],
            email=INVOICE_FROM_EMAIL,
            phone=INVOICE_PHONE,
            website="https://bizkite.net",
        ),
        payment_terms=terms,
        service_period=svc_period,
        service_start=svc_start,
        service_end=svc_end,
        notes=(meta.notes if meta else "") or "",
    ).model_copy(update={"client_email": to_email, "pay_url": pay_url})


def send_client_test_invoice(
    client_id: str,
    *,
    to_email: str = INVOICE_TEST_TO_EMAIL,
    from_email: str = INVOICE_FROM_EMAIL,
    invoice_id: str = "TEST-1062",
) -> tuple[Invoice, str]:
    """Render and send a test invoice for a client to the test recipient. Returns (invoice, message_id)."""
    invoice = client_test_invoice(client_id, to_email=to_email, invoice_id=invoice_id)
    msg_id = send_invoice_email(invoice, to_email=to_email, from_email=from_email)
    return invoice, msg_id


def client_live_invoice(
    client_id: str,
    *,
    invoice_id: str | None = None,
) -> tuple[Invoice, list[str], list[str], list[str]]:
    """Build a live production invoice for a registered client.

    Returns (invoice, to_emails, cc_emails, bcc_emails).
    """
    from datetime import timedelta
    from src.invoice.client_store import TomlClientDirectory
    from src.invoice.clients import draft_retainer_invoice, mail_recipients

    record = TomlClientDirectory().load(client_id)
    recipients = mail_recipients(record.company)
    to_emails = recipients.to
    cc_emails = recipients.cc
    # Automatically BCC the sender (Mark) so an exact copy arrives in the sender's inbox
    bcc_emails = list(dict.fromkeys([INVOICE_FROM_EMAIL, *recipients.bcc]))

    meta = record.invoice
    today = date.today()

    inv_id = invoice_id or (meta and meta.id) or "1062"
    issue_d = (meta and meta.date) or today
    due_d = (meta and meta.due_date) or (issue_d + timedelta(days=record.agreement.net_days))
    terms = (meta.payment_terms if meta else None) or record.agreement.payment_terms
    svc_period = (meta.service_period if meta else "") or ""
    svc_start = meta.service_start if meta else None
    svc_end = meta.service_end if meta else None

    invoice = draft_retainer_invoice(
        record.company,
        record.agreement,
        record.added,
        reimbursements=record.reimbursements,
        invoice_id=inv_id,
        issue_date=issue_d,
        due_date=due_d,
        issuer=Party(
            name="BizKite LLC",
            address_lines=["2108 N ST #7694", "Sacramento, CA 95816"],
            email=INVOICE_FROM_EMAIL,
            phone=INVOICE_PHONE,
            website="https://bizkite.net",
        ),
        payment_terms=terms,
        service_period=svc_period,
        service_start=svc_start,
        service_end=svc_end,
        payment_methods=record.agreement.payment_methods,
        notes=(meta.notes if meta else "") or "",
    )
    return invoice, to_emails, cc_emails, bcc_emails
