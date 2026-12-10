"""Send invoice mail through Microsoft Graph.

Office 365 SMTP AUTH is disabled on the BizKite tenant. Graph `sendMail` still
submits as the mailbox. The app is `autobean-invoice`.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from email import message_from_string
from typing import TYPE_CHECKING

from src.invoice.secrets import resolve_secret
from src.invoice.settings import (
    INVOICE_DELIVERY_RECEIPT,
    INVOICE_GRAPH_CLIENT_ID,
    INVOICE_GRAPH_CLIENT_SECRET,
    INVOICE_GRAPH_TENANT_ID,
)

if TYPE_CHECKING:
    from email.message import Message

_GRAPH = "https://graph.microsoft.com/v1.0"


def send_via_graph(from_email: str, to_email: str, raw_message: str) -> str:
    """POST the invoice to Graph. Returns the message id from the MIME headers."""
    token = _access_token()
    payload = _payload(raw_message, to_email)
    url = f"{_GRAPH}/users/{urllib.parse.quote(from_email)}/sendMail"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    _open(request)
    message_id = message_from_string(raw_message)["Message-ID"]
    return message_id or "accepted"


def _access_token() -> str:
    tenant = os.environ.get("INVOICE_GRAPH_TENANT_ID", INVOICE_GRAPH_TENANT_ID).strip()
    client_id = os.environ.get("INVOICE_GRAPH_CLIENT_ID", INVOICE_GRAPH_CLIENT_ID).strip()
    secret = _client_secret()
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        }
    ).encode()
    request = urllib.request.Request(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data=body,
    )
    raw = _open(request)
    token = json.loads(raw).get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Microsoft token response did not include an access token")
    return token


def _client_secret() -> str:
    raw = os.environ.get("INVOICE_GRAPH_CLIENT_SECRET", INVOICE_GRAPH_CLIENT_SECRET).strip()
    if not raw:
        raise KeyError("INVOICE_GRAPH_CLIENT_SECRET")
    return resolve_secret(raw)


def _delivery_receipt() -> bool:
    """Use the process environment when it is set, otherwise the settings default."""
    raw = os.environ.get("INVOICE_DELIVERY_RECEIPT")
    if raw is None:
        return INVOICE_DELIVERY_RECEIPT
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _payload(raw_message: str, to_email: str) -> dict[str, object]:
    message = message_from_string(raw_message)
    body_content, content_type, attachments = _parts(message)

    to_header = message.get("To") or to_email
    to_addrs = [a.strip() for a in to_header.split(",") if a.strip()]
    cc_header = message.get("Cc") or ""
    cc_addrs = [a.strip() for a in cc_header.split(",") if a.strip()]
    bcc_header = message.get("Bcc") or ""
    bcc_addrs = [a.strip() for a in bcc_header.split(",") if a.strip()]

    graph_message: dict[str, object] = {
        "subject": str(message["Subject"] or "Invoice"),
        "body": {"contentType": content_type, "content": body_content},
        "toRecipients": [{"emailAddress": {"address": a}} for a in to_addrs],
        "isDeliveryReceiptRequested": _delivery_receipt(),
    }
    if cc_addrs:
        graph_message["ccRecipients"] = [{"emailAddress": {"address": a}} for a in cc_addrs]
    if bcc_addrs:
        graph_message["bccRecipients"] = [{"emailAddress": {"address": a}} for a in bcc_addrs]
    if attachments:
        graph_message["attachments"] = attachments
    return {"message": graph_message, "saveToSentItems": True}


def _parts(message: Message) -> tuple[str, str, list[dict[str, object]]]:
    plain_body = ""
    html_body = ""
    attachments: list[dict[str, object]] = []
    for part in message.walk():
        if part.is_multipart():
            continue
        kind = part.get_content_type()
        if kind == "text/html" and not html_body:
            html_body = _text(part)
        elif kind == "text/plain" and not plain_body:
            plain_body = _text(part)
        elif kind == "application/pdf":
            data = part.get_payload(decode=True)
            pdf = data if isinstance(data, bytes) else b""
            filename = part.get_filename() or "invoice.pdf"
            attachments.append(
                {
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": filename,
                    "contentType": "application/pdf",
                    "contentBytes": base64.b64encode(pdf).decode("ascii"),
                }
            )
        elif kind.startswith("image/"):
            data = part.get_payload(decode=True)
            img_bytes = data if isinstance(data, bytes) else b""
            filename = part.get_filename() or "image.png"
            cid = (part.get("Content-ID") or "").strip("<>")
            att: dict[str, object] = {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": filename,
                "contentType": kind,
                "contentBytes": base64.b64encode(img_bytes).decode("ascii"),
            }
            if cid:
                att["contentId"] = cid
                att["isInline"] = True
            attachments.append(att)
    if html_body:
        return html_body, "HTML", attachments
    return plain_body, "Text", attachments


def _text(part: Message) -> str:
    data = part.get_payload(decode=True)
    if isinstance(data, bytes):
        charset = part.get_content_charset() or "utf-8"
        return data.decode(charset, errors="replace")
    payload = part.get_payload()
    return payload if isinstance(payload, str) else ""


def _open(request: urllib.request.Request) -> bytes:
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"Microsoft Graph request failed ({exc.code}): {detail}") from exc
    if not isinstance(body, bytes):
        raise RuntimeError("Microsoft Graph returned a non-byte body")
    return body
