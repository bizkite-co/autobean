import json
import subprocess
from email import message_from_string
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from src.invoice.handler import handler
from src.invoice.models import Invoice

PDF = b"%PDF-1.4 test"


def _event(**overrides: object) -> dict:
    payload: dict[str, object] = {
        "invoice_id": "1061",
        "client_name": "Higginbotham",
        "client_email": "ap@higginbotham.com",
        "issue_date": "2026-09-30",
        "due_date": "2026-10-29",
        "line_items": [{"description": "Retainer fee", "unit_price": "2000.00"}],
        "pay_url": "https://bizkite.net/pay/1061",
    }
    payload.update(overrides)
    return payload


def _clients() -> tuple[MagicMock, MagicMock, MagicMock]:
    s3 = MagicMock()
    mail = MagicMock(return_value="msg-1")

    def client(service: str) -> MagicMock:
        assert service == "s3"
        return s3

    return s3, mail, MagicMock(side_effect=client)


def test_handler_stores_pdf_and_sends_raw_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    s3, mail, boto = _clients()

    with (
        patch("src.invoice.handler.boto3.client", boto),
        patch("src.invoice.handler.send_message", mail),
        patch("src.invoice.handler.generate_invoice_pdf", return_value=PDF) as generate,
    ):
        result = handler(_event(), None)

    invoice = generate.call_args.args[0]
    assert isinstance(invoice, Invoice)
    assert invoice.invoice_id == "1061"
    assert generate.call_args.args[1] == "templates"
    s3.put_object.assert_called_once_with(
        Bucket="invoices-test",
        Key="invoices/2026-09-30/1061.pdf",
        Body=PDF,
        ContentType="application/pdf",
    )
    assert mail.call_args.args[:2] == ("billing@bizkite.net", "ap@higginbotham.com")
    parsed = message_from_string(mail.call_args.args[2])
    assert parsed["Subject"] == "Invoice 1061"
    assert parsed["To"] == "ap@higginbotham.com"
    attachment = next(part for part in parsed.walk() if part.get_content_type() == "application/pdf")
    assert attachment.get_payload(decode=True) == PDF
    assert attachment.get_filename() == "invoice-1061.pdf"
    alt_part = parsed.get_payload(0)
    assert not isinstance(alt_part, str)
    assert alt_part.get_content_type() in ("multipart/related", "multipart/alternative")
    logo_part = next((part for part in parsed.walk() if part.get_content_type() == "image/png"), None)
    assert logo_part is not None
    assert logo_part["Content-ID"] == "<bizkite-logo>"
    plain_part = next(part for part in parsed.walk() if part.get_content_type() == "text/plain")
    html_part = next(part for part in parsed.walk() if part.get_content_type() == "text/html")
    plain_payload = plain_part.get_payload(decode=True)
    assert isinstance(plain_payload, bytes)
    plain_text = plain_payload.decode("utf-8")

    html_payload = html_part.get_payload(decode=True)
    assert isinstance(html_payload, bytes)
    html_text = html_payload.decode("utf-8")
    assert "https://bizkite.net/pay/1061" in plain_text
    assert "2,000.00" in plain_text
    assert "https://bizkite.net/pay/1061" in html_text
    assert "$2,000.00" in html_text
    assert "Invoice Breakdown" in html_text
    assert "Amount Due" in html_text
    assert result == {
        "status": "ok",
        "invoice_id": "1061",
        "key": "invoices/2026-09-30/1061.pdf",
        "message_id": "msg-1",
    }


def test_handler_accepts_api_gateway_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    s3, mail, boto = _clients()
    event = {"body": json.dumps({"invoice": _event()})}

    with (
        patch("src.invoice.handler.boto3.client", boto),
        patch("src.invoice.handler.send_message", mail),
        patch("src.invoice.handler.generate_invoice_pdf", return_value=PDF),
    ):
        result = handler(event, None)

    assert result["key"] == "invoices/2026-09-30/1061.pdf"
    assert mail.call_args.args[1] == "ap@higginbotham.com"
    s3.put_object.assert_called_once()


def test_handler_accepts_eventbridge_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    _s3, mail, boto = _clients()
    event = {"detail": _event(client_email="", bill_to={"name": "Higginbotham", "email": "ap@higginbotham.com"})}

    with (
        patch("src.invoice.handler.boto3.client", boto),
        patch("src.invoice.handler.send_message", mail),
        patch("src.invoice.handler.generate_invoice_pdf", return_value=PDF) as generate,
    ):
        handler(event, None)

    assert generate.call_args.args[0].bill_to is not None
    assert generate.call_args.args[0].bill_to.email == "ap@higginbotham.com"
    assert mail.call_args.args[1] == "ap@higginbotham.com"


def test_handler_uses_template_dir_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    monkeypatch.setenv("INVOICE_TEMPLATE_DIR", "/opt/templates")
    _s3, _mail, boto = _clients()

    with (
        patch("src.invoice.handler.boto3.client", boto),
        patch("src.invoice.handler.send_message", _mail),
        patch("src.invoice.handler.generate_invoice_pdf", return_value=PDF) as generate,
    ):
        handler(_event(), None)

    assert generate.call_args.args[1] == "/opt/templates"


def test_missing_email_does_not_store_or_send(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    s3, mail, boto = _clients()

    with (
        patch("src.invoice.handler.boto3.client", boto),
        patch("src.invoice.handler.send_message", mail),
        patch("src.invoice.handler.generate_invoice_pdf", return_value=PDF) as generate,
        pytest.raises(ValueError, match="no client email"),
    ):
        handler(_event(client_email=""), None)

    generate.assert_not_called()
    s3.put_object.assert_not_called()
    mail.assert_not_called()


def test_invalid_invoice_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    with pytest.raises(ValidationError):
        handler({"invoice_id": "1061"}, None)


def test_handler_renders_a_real_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.setenv("INVOICE_FROM_EMAIL", "billing@bizkite.net")
    monkeypatch.setenv("INVOICE_TEMPLATE_DIR", str(Path(__file__).resolve().parents[1] / "templates"))
    s3, mail, boto = _clients()

    with (
        patch("src.invoice.handler.boto3.client", boto),
        patch("src.invoice.handler.send_message", mail),
    ):
        result = handler(_event(), None)

    stored = s3.put_object.call_args.kwargs["Body"]
    assert stored.startswith(b"%PDF")
    parsed = message_from_string(mail.call_args.args[2])
    attachment = next(part for part in parsed.walk() if part.get_content_type() == "application/pdf")
    sent_pdf = attachment.get_payload(decode=True)
    assert sent_pdf == stored
    text = " ".join(_pdf_text(stored).split())
    assert "1061" in text
    assert "Higginbotham" in text
    assert "Retainer fee" in text
    assert "$2,000.00" in text
    assert result["message_id"] == "msg-1"


def _pdf_text(pdf: bytes) -> str:
    completed = subprocess.run(
        ["pdftotext", "-layout", "-", "-"],
        input=pdf,
        capture_output=True,
        check=True,
    )
    return completed.stdout.decode()


def test_send_test_uses_configured_addresses() -> None:
    from src.invoice.mail import send_test_invoice

    mail = MagicMock(return_value="msg-test")
    with (
        patch("src.invoice.mail.send_message", mail),
        patch("src.invoice.mail.generate_invoice_pdf", return_value=b"%PDF-test"),
    ):
        message_id = send_test_invoice()

    assert message_id == "msg-test"
    assert mail.call_args.args[:2] == ("mark@bizkite.net", "test@bizkite.net")
    parsed = message_from_string(mail.call_args.args[2])
    assert parsed["To"] == "test@bizkite.net"
    assert parsed["Subject"] == "Invoice TEST"


def test_missing_from_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_BUCKET", "invoices-test")
    monkeypatch.delenv("INVOICE_FROM_EMAIL", raising=False)
    with pytest.raises(KeyError, match="INVOICE_FROM_EMAIL"):
        handler(_event(), None)
