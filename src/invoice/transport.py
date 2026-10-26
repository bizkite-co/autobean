import os
import smtplib
from email import message_from_string
from typing import Protocol

import boto3

from src.invoice.graph_mail import send_via_graph
from src.invoice.secrets import resolve_secret
from src.invoice.settings import INVOICE_MAIL_TRANSPORT, INVOICE_SMTP_HOST, INVOICE_SMTP_PORT

MAIL_TRANSPORTS = ("ses", "smtp", "google", "office365")


class MailTransport(Protocol):
    """Sends one raw invoice message. Other apps can supply their own."""

    def send(self, from_email: str, to_email: str, raw_message: str) -> str:
        """Return the provider message id."""
        ...


def transport_name() -> str:
    """The selected sender. `INVOICE_MAIL_TRANSPORT` overrides the settings default."""
    name = os.environ.get("INVOICE_MAIL_TRANSPORT", INVOICE_MAIL_TRANSPORT).strip().lower()
    if name not in MAIL_TRANSPORTS:
        allowed = ", ".join(MAIL_TRANSPORTS)
        raise ValueError(f"INVOICE_MAIL_TRANSPORT must be one of {allowed}")
    return name


def mail_transport() -> MailTransport:
    name = transport_name()
    if name == "ses":
        return SesTransport()
    if name == "office365":
        return GraphTransport()
    host, port = _smtp_endpoint(name)
    return SmtpTransport(host, port)


def send_message(from_email: str, to_email: str, raw_message: str) -> str:
    """Send with the configured transport. Returns the provider message id."""
    return mail_transport().send(from_email, to_email, raw_message)


def _all_recipients(to_email: str, raw_message: str) -> list[str]:
    msg = message_from_string(raw_message)
    to_addrs = [a.strip() for a in (msg.get("To") or to_email).split(",") if a.strip()]
    cc_addrs = [a.strip() for a in (msg.get("Cc") or "").split(",") if a.strip()]
    bcc_addrs = [a.strip() for a in (msg.get("Bcc") or "").split(",") if a.strip()]
    return list(dict.fromkeys(to_addrs + cc_addrs + bcc_addrs))


class SesTransport:
    def send(self, from_email: str, to_email: str, raw_message: str) -> str:
        sent = boto3.client("ses").send_raw_email(
            Source=from_email,
            Destinations=_all_recipients(to_email, raw_message),
            RawMessage={"Data": raw_message},
        )
        return str(sent["MessageId"])


class GraphTransport:
    def send(self, from_email: str, to_email: str, raw_message: str) -> str:
        return send_via_graph(from_email, to_email, raw_message)


class SmtpTransport:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port

    def send(self, from_email: str, to_email: str, raw_message: str) -> str:
        username = os.environ.get("INVOICE_SMTP_USERNAME", from_email)
        password = _smtp_password()
        recipients = _all_recipients(to_email, raw_message)
        refused = _smtp_send(self.host, self.port, username, password, from_email, recipients, raw_message)
        if refused:
            raise RuntimeError(f"SMTP refused recipients: {sorted(refused)}")
        message_id = message_from_string(raw_message)["Message-ID"]
        return message_id or "accepted"


def _smtp_password() -> str:
    raw = os.environ.get("INVOICE_SMTP_PASSWORD", "").strip()
    if not raw:
        raise KeyError("INVOICE_SMTP_PASSWORD")
    return resolve_secret(raw)


def _smtp_endpoint(name: str) -> tuple[str, int]:
    if name == "google":
        return "smtp.gmail.com", 587
    host = os.environ.get("INVOICE_SMTP_HOST", INVOICE_SMTP_HOST).strip()
    if not host:
        raise ValueError("INVOICE_SMTP_HOST is required when INVOICE_MAIL_TRANSPORT is smtp")
    port_text = os.environ.get("INVOICE_SMTP_PORT", str(INVOICE_SMTP_PORT))
    return host, int(port_text)


def _smtp_send(
    host: str,
    port: int,
    username: str,
    password: str,
    from_email: str,
    to_emails: str | list[str],
    raw_message: str,
) -> dict[str, tuple[int, bytes]]:
    recipients = [to_emails] if isinstance(to_emails, str) else to_emails
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
            smtp.login(username, password)
            return smtp.sendmail(from_email, recipients, raw_message)
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.ehlo()
        smtp.login(username, password)
        return smtp.sendmail(from_email, recipients, raw_message)
