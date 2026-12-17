"""Review queue for invoices that arrive by email.

A match is a document to look at. It is not a vendor bill, a customer
invoice, or a ledger posting. Filing it under ``vendors/`` comes later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from email.utils import parseaddr
from hashlib import sha256
from pathlib import Path
from typing import Protocol

INVOICE_SUBJECT_WORDS = ("invoice", "receipt", "statement", "bill", "billing", "renewal")
# Subjects a registrar uses for a charge. The order receipt does not say
# "receipt", and an expiration reminder says "renew now" rather than "renewal".
BILLING_SUBJECT_PHRASES = (
    "Important auto-renewal information",
    "auto-renewal",
    "Namecheap Order Summary",
    "Namecheap Renewals",
    "domains will expire",
)
_INVOICE_WORDS = re.compile(
    r"\b(" + "|".join(INVOICE_SUBJECT_WORDS) + r")s?\b",
    re.IGNORECASE,
)
_SLUG = re.compile(r"[^a-z0-9]+")
_ACCOUNT = re.compile(r"\[Account:\s*([0-9A-Za-z-]+)\]", re.IGNORECASE)
_INVOICE_ID = re.compile(r"\[Invoice ID:\s*([0-9A-Za-z-]+)\]", re.IGNORECASE)


@dataclass(frozen=True)
class MailHeader:
    """Envelope fields. The body stays on the server until this matches."""

    uid: str
    message_id: str
    sender: str
    subject: str
    sent_on: date | None
    to: str = ""
    cc: str = ""


@dataclass(frozen=True)
class MailDocument:
    """One message plus the PDF attachments worth keeping."""

    header: MailHeader
    text: str
    attachments: tuple[tuple[str, bytes], ...]


@dataclass(frozen=True)
class FetchResult:
    saved: tuple[str, ...]
    already_saved: int
    skipped: int


def looks_like_incoming_invoice(header: MailHeader) -> bool:
    """True when the subject is a vendor bill, a receipt, or a renewal notice."""
    subject = header.subject.casefold()
    if any(phrase.casefold() in subject for phrase in BILLING_SUBJECT_PHRASES):
        return True
    return _INVOICE_WORDS.search(header.subject) is not None


def invoice_notice(header: MailHeader) -> tuple[str, str, str]:
    """Vendor name, account id, and invoice id taken from the envelope.

    Amazon Web Services puts the account and the invoice id in the subject:
    ``Invoice Available [Account: 123] [Invoice ID: 456]``.
    """
    name, _address = parseaddr(header.sender)
    vendor = name.strip() or _vendor_slug(header.sender)
    account = _first(_ACCOUNT, header.subject)
    invoice_id = _first(_INVOICE_ID, header.subject)
    return vendor, account, invoice_id


def review_slug(header: MailHeader) -> str:
    """Stable directory name. The same message id always maps to one folder."""
    day = header.sent_on.isoformat() if header.sent_on else "undated"
    domain = _vendor_slug(header.sender)
    key = header.message_id or header.uid
    digest = sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"{day}-{domain}-{digest}"


def save_review(root: Path, document: MailDocument) -> Path:
    """Write one review folder. An existing folder is left as it is."""
    dest = root / review_slug(document.header)
    if dest.exists():
        return dest
    dest.mkdir(parents=True)
    header = document.header
    lines = [
        "[message]",
        'status = "review"',
        f"uid = {_toml(header.uid)}",
        f"message_id = {_toml(header.message_id)}",
        f"from = {_toml(header.sender)}",
        f"to = {_toml(header.to)}",
        f"cc = {_toml(header.cc)}",
        f"subject = {_toml(header.subject)}",
        f"date = {_toml(header.sent_on.isoformat() if header.sent_on else '')}",
    ]
    vendor, account, invoice_id = invoice_notice(header)
    if vendor:
        lines.append(f"vendor = {_toml(vendor)}")
    if account:
        lines.append(f"account = {_toml(account)}")
    if invoice_id:
        lines.append(f"invoice_id = {_toml(invoice_id)}")
    lines.append("")
    names = _attachment_names(document.attachments)
    for name in names:
        if not name:
            continue
        lines.append("[[attachment]]")
        lines.append(f"name = {_toml(name)}")
        lines.append("")
    (dest / "message.toml").write_text("\n".join(lines), encoding="utf-8")
    text = document.text.strip()
    if text:
        (dest / "body.txt").write_text(text[:8000], encoding="utf-8")
    used: set[str] = set()
    for name, payload in zip(names, document.attachments, strict=True):
        if not name or name in used:
            continue
        used.add(name)
        (dest / name).write_bytes(payload[1])
    return dest


class Mailbox(Protocol):
    def list_since(self, since: date) -> list[MailHeader]:
        """Headers of messages on or after ``since``, oldest first."""

    def fetch(self, uid: str) -> MailDocument:
        """Full message for ``uid``."""


def fetch_incoming(mailbox: Mailbox, root: Path, *, since: date) -> FetchResult:
    """Save new invoice-like messages from ``mailbox`` under ``root``."""
    saved: list[str] = []
    already = 0
    skipped = 0
    for header in mailbox.list_since(since):
        if not looks_like_incoming_invoice(header):
            skipped += 1
            continue
        dest = root / review_slug(header)
        if dest.exists():
            already += 1
            continue
        save_review(root, mailbox.fetch(header.uid))
        saved.append(review_slug(header))
    return FetchResult(saved=tuple(saved), already_saved=already, skipped=skipped)


def list_reviews(root: Path) -> list[tuple[str, str, str, str]]:
    """``(date, vendor or from, invoice id, subject)`` for each saved review."""
    if not root.is_dir():
        return []
    rows: list[tuple[str, str, str, str]] = []
    for path in sorted(root.iterdir(), reverse=True):
        meta = path / "message.toml"
        if not meta.is_file():
            continue
        text = meta.read_text(encoding="utf-8")
        who = _field(text, "vendor") or _field(text, "from")
        rows.append(
            (
                _field(text, "date"),
                who,
                _field(text, "invoice_id"),
                _field(text, "subject"),
            )
        )
    return rows


def _vendor_slug(sender: str) -> str:
    """Organization label. ``aws@email.amazon.com`` is ``amazon``, not ``email``."""
    _name, address = parseaddr(sender)
    host = address.split("@")[-1].lower() if "@" in address else ""
    labels = [part for part in host.split(".") if part]
    label = labels[-2] if len(labels) >= 2 else (labels[0] if labels else "mail")
    return _SLUG.sub("-", label).strip("-") or "mail"


def _first(pattern: re.Pattern[str], text: str) -> str:
    found = pattern.search(text)
    return found.group(1) if found else ""


def _field(text: str, name: str) -> str:
    prefix = f"{name} = "
    for line in text.splitlines():
        if line.startswith(prefix):
            raw = line[len(prefix) :].strip()
            if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
                return raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            return raw
    return ""


def _toml(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _attachment_names(attachments: tuple[tuple[str, bytes], ...]) -> tuple[str, ...]:
    used: set[str] = set()
    names: list[str] = []
    for original, _payload in attachments:
        base = Path(original).name
        cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
        if not cleaned.lower().endswith(".pdf"):
            names.append("")
            continue
        cleaned = cleaned[:80]
        candidate = cleaned
        number = 2
        while candidate in used:
            stem = cleaned[:-4]
            candidate = f"{stem}-{number}.pdf"
            number += 1
        used.add(candidate)
        names.append(candidate)
    return tuple(names)
