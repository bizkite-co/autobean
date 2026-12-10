import json
import smtplib
import urllib.request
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


class _Resp:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def test_office365_sends_with_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOICE_MAIL_TRANSPORT", raising=False)
    monkeypatch.setenv("INVOICE_GRAPH_CLIENT_SECRET", "graph-secret")
    requests: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: int = 30) -> _Resp:
        del timeout
        requests.append(request)
        if request.full_url.endswith("/token"):
            return _Resp(b'{"access_token":"token-1"}')
        return _Resp(b"")

    monkeypatch.setattr("src.invoice.graph_mail.urllib.request.urlopen", urlopen)

    message_id = send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    assert message_id == "<abc@bizkite.net>"
    assert requests[0].full_url == (
        "https://login.microsoftonline.com/c88be553-b873-43c6-9680-e8bfc14fe0c8/oauth2/v2.0/token"
    )
    token_body = requests[0].data
    assert isinstance(token_body, bytes)
    assert b"client_secret=graph-secret" in token_body
    assert requests[1].full_url == "https://graph.microsoft.com/v1.0/users/mark%40bizkite.net/sendMail"
    assert requests[1].get_header("Authorization") == "Bearer token-1"
    sent = requests[1].data
    assert isinstance(sent, bytes)
    body = json.loads(sent.decode())
    assert body["message"]["subject"] == "Invoice TEST"
    assert body["message"]["body"]["contentType"] == "Text"
    assert body["message"]["toRecipients"][0]["emailAddress"]["address"] == "test@bizkite.net"
    assert body["message"]["isDeliveryReceiptRequested"] is True
    assert body["saveToSentItems"] is True


def test_office365_can_skip_the_delivery_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOICE_MAIL_TRANSPORT", raising=False)
    monkeypatch.setenv("INVOICE_GRAPH_CLIENT_SECRET", "graph-secret")
    monkeypatch.setenv("INVOICE_DELIVERY_RECEIPT", "false")
    requests: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: int = 30) -> _Resp:
        del timeout
        requests.append(request)
        if request.full_url.endswith("/token"):
            return _Resp(b'{"access_token":"token-1"}')
        return _Resp(b"")

    monkeypatch.setattr("src.invoice.graph_mail.urllib.request.urlopen", urlopen)
    send_message("mark@bizkite.net", "test@bizkite.net", RAW)
    sent = requests[1].data
    assert isinstance(sent, bytes)
    body = json.loads(sent.decode())
    assert body["message"]["isDeliveryReceiptRequested"] is False


def test_office365_sends_html_body_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOICE_MAIL_TRANSPORT", raising=False)
    monkeypatch.setenv("INVOICE_GRAPH_CLIENT_SECRET", "graph-secret")
    requests: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: int = 30) -> _Resp:
        del timeout
        requests.append(request)
        if request.full_url.endswith("/token"):
            return _Resp(b'{"access_token":"token-1"}')
        return _Resp(b"")

    monkeypatch.setattr("src.invoice.graph_mail.urllib.request.urlopen", urlopen)

    raw_html = (
        "Message-ID: <abc@bizkite.net>\n"
        "Subject: Invoice TEST\n"
        "MIME-Version: 1.0\n"
        "Content-Type: multipart/alternative; boundary=\"boundary42\"\n\n"
        "--boundary42\n"
        "Content-Type: text/plain; charset=\"utf-8\"\n\n"
        "plain text\n"
        "--boundary42\n"
        "Content-Type: text/html; charset=\"utf-8\"\n\n"
        "<h1>Hello HTML</h1>\n"
        "--boundary42--\n"
    )
    send_message("mark@bizkite.net", "test@bizkite.net", raw_html)

    sent = requests[1].data
    assert isinstance(sent, bytes)
    body = json.loads(sent.decode())
    assert body["message"]["body"]["contentType"] == "HTML"
    assert "<h1>Hello HTML</h1>" in body["message"]["body"]["content"]


def test_office365_sends_inline_attachments_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOICE_MAIL_TRANSPORT", raising=False)
    monkeypatch.setenv("INVOICE_GRAPH_CLIENT_SECRET", "graph-secret")
    requests: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: int = 30) -> _Resp:
        del timeout
        requests.append(request)
        if request.full_url.endswith("/token"):
            return _Resp(b'{"access_token":"token-1"}')
        return _Resp(b"")

    monkeypatch.setattr("src.invoice.graph_mail.urllib.request.urlopen", urlopen)

    raw_multipart = (
        "Message-ID: <abc@bizkite.net>\n"
        "Subject: Invoice TEST\n"
        "MIME-Version: 1.0\n"
        "Content-Type: multipart/related; boundary=\"bnd_rel\"\n\n"
        "--bnd_rel\n"
        "Content-Type: text/html; charset=\"utf-8\"\n\n"
        "<img src=\"cid:bizkite-logo\">\n"
        "--bnd_rel\n"
        "Content-Type: image/png; name=\"sky-kite.png\"\n"
        "Content-Disposition: inline; filename=\"sky-kite.png\"\n"
        "Content-ID: <bizkite-logo>\n"
        "Content-Transfer-Encoding: base64\n\n"
        "aGVsbG8=\n"
        "--bnd_rel--\n"
    )
    send_message("mark@bizkite.net", "test@bizkite.net", raw_multipart)

    sent = requests[1].data
    assert isinstance(sent, bytes)
    body = json.loads(sent.decode())
    attachments = body["message"]["attachments"]
    assert len(attachments) == 1
    assert attachments[0]["name"] == "sky-kite.png"
    assert attachments[0]["contentType"] == "image/png"
    assert attachments[0]["contentId"] == "bizkite-logo"
    assert attachments[0]["isInline"] is True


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
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "google")
    monkeypatch.delenv("INVOICE_SMTP_PASSWORD", raising=False)
    with pytest.raises(KeyError, match="INVOICE_SMTP_PASSWORD"):
        send_message("mark@bizkite.net", "test@bizkite.net", RAW)


def test_office365_reads_the_graph_secret_from_1password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOICE_MAIL_TRANSPORT", raising=False)
    monkeypatch.delenv("INVOICE_GRAPH_CLIENT_SECRET", raising=False)
    seen: list[str] = []

    def resolve(value: str) -> str:
        seen.append(value)
        return "from-1password"

    def urlopen(request: urllib.request.Request, timeout: int = 30) -> _Resp:
        del timeout
        if request.full_url.endswith("/token"):
            assert isinstance(request.data, bytes)
            assert b"client_secret=from-1password" in request.data
            return _Resp(b'{"access_token":"token-1"}')
        return _Resp(b"")

    monkeypatch.setattr("src.invoice.graph_mail.resolve_secret", resolve)
    monkeypatch.setattr("src.invoice.graph_mail.urllib.request.urlopen", urlopen)

    send_message("mark@bizkite.net", "test@bizkite.net", RAW)

    assert seen == ["op://Private/n5dbgzhawgmzc7b4422edlot7e/credential"]


def test_custom_smtp_requires_a_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "smtp")
    monkeypatch.delenv("INVOICE_SMTP_HOST", raising=False)
    with pytest.raises(ValueError, match="INVOICE_SMTP_HOST"):
        send_message("mark@bizkite.net", "test@bizkite.net", RAW)


def test_unknown_transport_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICE_MAIL_TRANSPORT", "postmark")
    with pytest.raises(ValueError, match="INVOICE_MAIL_TRANSPORT"):
        send_message("mark@bizkite.net", "test@bizkite.net", RAW)
