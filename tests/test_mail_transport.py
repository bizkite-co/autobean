import smtplib
from unittest.mock import MagicMock, patch

import pytest

from src.invoice.transport import send_message

RAW = "Message-ID: <abc@bizkite.net>\nSubject: Invoice TEST\n\nhello\n"


class _FakeSMTP:
    instances: list["_FakeSMTP"] = []

    def __init__(self, host: str, port: int, timeout: int | None = None) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.calls: list[object] = []
        self.refused: dict[str, tuple[int, bytes]] = {}
        _FakeSMTP.instances.append(self)

    def __enter__(self) -> "_FakeSMTP":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def ehlo(self) -> None:
        self.calls.append("ehlo")

    def starttls(self) -> None:
        self.calls.append("starttls")

    def login(self, username: str, password: str) -> None:
        self.calls.append(("login", username, password))

    def sendmail(self, from_email: str, to_emails: list[str], raw_message: str) -> dict[str, tuple[int, bytes]]:
        self.calls.append(("sendmail", from_email, to_emails, raw_message))
        return self.refused


def _sent(smtp: _FakeSMTP) -> tuple[object, ...]:
    return next(call for call in smtp.calls if isinstance(call, tuple) and call[0] == "sendmail")


def test_office365_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeSMTP.instances.clear()
    monkeypatch.delenv("INVOICE_MAIL_TRANSPORT", raising=False)
    monkeypatch.setenv("INVOICE_SMTP_PASSWORD", "mailbox-secret")
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    message_id = send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    smtp = _FakeSMTP.instances[0]
    assert smtp.host == "smtp.office365.com"
    assert smtp.port == 587
    assert "starttls" in smtp.calls
    assert ("login", "mark@bizkite.net", "mailbox-secret") in smtp.calls
    sent = _sent(smtp)
    assert sent[1:] == ("mark@bizkite.net", ["test@bizkite.net"], RAW)
    assert message_id == "<abc@bizkite.net>"


def test_google_uses_gmail_submission(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeSMTP.instances.clear()
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "google")
    monkeypatch.setenv("INVOICE_SMTP_PASSWORD", "app-password")
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    smtp = _FakeSMTP.instances[0]
    assert smtp.host == "smtp.gmail.com"
    assert smtp.port == 587
    assert "starttls" in smtp.calls


def test_custom_smtp_uses_the_configured_server(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeSMTP.instances.clear()
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "smtp")
    monkeypatch.setenv("INVOICE_SMTP_HOST", "mail.example.com")
    monkeypatch.setenv("INVOICE_SMTP_PORT", "2525")
    monkeypatch.setenv("INVOICE_SMTP_USERNAME", "invoice@example.com")
    monkeypatch.setenv("INVOICE_SMTP_PASSWORD", "secret")
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    smtp = _FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("mail.example.com", 2525)
    assert ("login", "invoice@example.com", "secret") in smtp.calls


def test_implicit_tls_skips_starttls(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeSMTP.instances.clear()
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "smtp")
    monkeypatch.setenv("INVOICE_SMTP_HOST", "mail.example.com")
    monkeypatch.setenv("INVOICE_SMTP_PORT", "465")
    monkeypatch.setenv("INVOICE_SMTP_PASSWORD", "secret")
    monkeypatch.setattr(smtplib, "SMTP_SSL", _FakeSMTP)

    send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    smtp = _FakeSMTP.instances[0]
    assert smtp.port == 465
    assert "starttls" not in smtp.calls
    assert any(call[0] == "login" for call in smtp.calls if isinstance(call, tuple))


def test_ses_sends_the_raw_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "ses")
    ses = MagicMock()
    ses.send_raw_email.return_value = {"MessageId": "ses-1"}
    with patch("src.invoice.transport.boto3.client", return_value=ses):
        message_id = send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    assert message_id == "ses-1"
    sent = ses.send_raw_email.call_args.kwargs
    assert sent["Source"] == "mark@bizkite.net"
    assert sent["Destinations"] == ["test@bizkite.net"]
    assert sent["RawMessage"] == {"Data": RAW}


def test_smtp_transport_requires_a_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "office365")
    monkeypatch.delenv("INVOICE_SMTP_PASSWORD", raising=False)
    with pytest.raises(KeyError, match="INVOICE_SMTP_PASSWORD"):
        send_message("mark@bizkite.net", "test@bizkite.net", RAW)


def test_custom_smtp_requires_a_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "smtp")
    monkeypatch.delenv("INVOICE_SMTP_HOST", raising=False)
    with pytest.raises(ValueError, match="INVOICE_SMTP_HOST"):
        send_message("mark@bizkite.net", "test@bizkite.net", RAW)


def test_unknown_transport_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "postmark")
    with pytest.raises(ValueError, match="INVOICE_MAIL_TRANSPORT"):
        send_message("mark@bizkite.net", "test@bizkite.net", RAW)
