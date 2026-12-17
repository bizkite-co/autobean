"""Read one Office 365 mailbox over IMAP with an XOAUTH2 access token.

The token is supplied by the caller. This module does not store it and does
not log it. The mailbox is opened read-only, so a review does not mark mail
as read.
"""

from __future__ import annotations

import imaplib
import os
import re
import shlex
import subprocess
import sys
from datetime import date
from email.message import Message
from pathlib import Path
from email import message_from_bytes
from email.header import decode_header, make_header
from email.policy import default
from email.utils import parsedate_to_datetime

from html.parser import HTMLParser

from src.mail.review import BILLING_SUBJECT_PHRASES, INVOICE_SUBJECT_WORDS, MailDocument, MailHeader

IMAP_HOST = "outlook.office365.com"
_TOKEN_LINE = re.compile(r"^[A-Za-z0-9_\-\.=]+$")


class ImapMailbox:
    """INBOX search and fetch for one address."""

    def __init__(self, address: str, token: str, *, host: str = IMAP_HOST, limit: int = 200) -> None:
        self.address = address
        self._token = token
        self.host = host
        self.limit = limit
        self._imap: imaplib.IMAP4_SSL | None = None

    def list_since(self, since: date) -> list[MailHeader]:
        imap = self._connection()
        day = since.strftime("%d-%b-%Y")
        found: list[bytes] = []
        seen: set[bytes] = set()
        for word in (*INVOICE_SUBJECT_WORDS, *BILLING_SUBJECT_PHRASES):
            word = _imap_quoted(word)
            status, data = imap.uid("SEARCH", "SINCE", day, "SUBJECT", word)
            if status != "OK" or not data or not data[0]:
                continue
            for uid in data[0].split():
                if uid not in seen:
                    seen.add(uid)
                    found.append(uid)
        found.sort(key=lambda uid: int(uid))
        chosen = found[-self.limit :]
        headers: list[MailHeader] = []
        for uid in chosen:
            header = self._header(imap, uid.decode("ascii"))
            if header is not None:
                headers.append(header)
        return headers

    def fetch(self, uid: str) -> MailDocument:
        imap = self._connection()
        status, data = imap.uid("FETCH", uid, "(BODY.PEEK[])")
        if status != "OK" or not data:
            raise RuntimeError(f"Could not read message {uid}.")
        raw = _first_bytes(data)
        message = message_from_bytes(raw, policy=default)
        header = _header_from_message(uid, message)
        text = _plain_text(message)
        attachments = tuple(_pdf_parts(message))
        return MailDocument(header=header, text=text, attachments=attachments)

    def close(self) -> None:
        if self._imap is not None:
            try:
                self._imap.logout()
            except imaplib.IMAP4.error:
                pass
            self._imap = None

    def _connection(self) -> imaplib.IMAP4_SSL:
        if self._imap is not None:
            return self._imap
        imap = imaplib.IMAP4_SSL(self.host)
        token = self._token

        def auth(_challenge: bytes) -> bytes:
            return f"user={self.address}\x01auth=Bearer {token}\x01\x01".encode()

        imap.authenticate("XOAUTH2", auth)
        status, _ = imap.select("INBOX", readonly=True)
        if status != "OK":
            raise RuntimeError("Could not open the inbox.")
        self._imap = imap
        return imap

    def _header(self, imap: imaplib.IMAP4_SSL, uid: str) -> MailHeader | None:
        status, data = imap.uid(
            "FETCH",
            uid,
            "(BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID)])",
        )
        if status != "OK" or not data:
            return None
        raw = _first_bytes(data)
        if not raw:
            return None
        return _header_from_message(uid, message_from_bytes(raw, policy=default))


def mailbox_address() -> str:
    """The mailbox to review. Defaults to the invoice From address."""
    raw = os.environ.get("ABEAN_MAILBOX", "").strip()
    if raw:
        return raw
    from src.invoice.settings import INVOICE_FROM_EMAIL

    return INVOICE_FROM_EMAIL


def token_command() -> list[str]:
    """Program that prints one XOAUTH2 access token.

    ``ABEAN_MAIL_TOKEN_COMMAND`` wins. On this machine the mutt Office 365
    login is used when that script is installed.
    """
    raw = os.environ.get("ABEAN_MAIL_TOKEN_COMMAND", "").strip()
    if raw:
        return shlex.split(raw)
    profile = os.environ.get("ABEAN_MAIL_PROFILE", "mark-at-bizkite-co").strip()
    root = os.environ.get("MUTT_SETUP_ROOT", "").strip()
    base = Path(root) if root else Path.home() / "repos" / "mutt-setup"
    script = base / "scripts" / "mutt_oauth2.py"
    venv_python = base / ".venv" / "bin" / "python"
    if script.is_file():
        python = str(venv_python) if venv_python.is_file() else sys.executable
        return [python, str(script), profile]
    raise RuntimeError(
        "Set ABEAN_MAIL_TOKEN_COMMAND to a program that prints an Office 365 "
        "XOAUTH2 access token for this mailbox."
    )


def read_access_token(command: list[str], *, timeout: float = 120) -> str:
    """Run ``command`` and return the token. The token is not included in errors."""
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "Mailbox login timed out. Unlock 1Password and approve Windows Hello, "
            "then run ab mail fetch again."
        ) from exc
    token = _token_from_output(completed.stdout.decode("utf-8", errors="replace"))
    if completed.returncode == 0 and token:
        return token
    detail = _public_error(completed.stderr.decode("utf-8", errors="replace"))
    raise RuntimeError(f"Mailbox login failed. {detail}")


def _token_from_output(stdout: str) -> str:
    for line in reversed(stdout.splitlines()):
        candidate = line.strip()
        if candidate and _TOKEN_LINE.match(candidate) and len(candidate) > 20:
            return candidate
    return ""


def _public_error(stderr: str) -> str:
    kept: list[str] = []
    for line in stderr.splitlines():
        folded = line.casefold()
        if "token" in folded or "eyj" in folded or "bearer" in folded:
            continue
        kept.append(line.strip())
    text = kept[-1] if kept else "The mailbox login did not return a token."
    return text[:240]


def _first_bytes(data: list[object]) -> bytes:
    for item in data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes | bytearray):
            return bytes(item[1])
        if isinstance(item, bytes | bytearray) and item.startswith(b"From "):
            return bytes(item)
    return b""


def _header_from_message(uid: str, message: Message) -> MailHeader:
    sent: date | None = None
    raw_date = str(message.get("Date", ""))
    if raw_date:
        try:
            sent = parsedate_to_datetime(raw_date).date()
        except (TypeError, ValueError, OverflowError):
            sent = None
    return MailHeader(
        uid=uid,
        message_id=str(message.get("Message-ID", "")).strip(),
        sender=_decoded(str(message.get("From", ""))),
        subject=_decoded(str(message.get("Subject", ""))),
        sent_on=sent,
        to=_decoded(str(message.get("To", ""))),
        cc=_decoded(str(message.get("Cc", ""))),
    )


def _decoded(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, IndexError):
        return value


def _imap_quoted(term: str) -> str:
    """Quote a search phrase. A bare multi-word subject is split by the server."""
    if any(character.isspace() for character in term):
        escaped = term.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return term


def _plain_text(message: Message) -> str:
    plain = _part_text(message, "text/plain")
    if plain:
        return plain
    html = _part_text(message, "text/html")
    if html:
        return _html_text(html)
    return ""


def _part_text(message: Message, content_type: str) -> str:
    if message.get_content_type() == content_type:
        try:
            return str(message.get_content())
        except (KeyError, ValueError, LookupError):
            return ""
    for part in message.walk():
        if part.get_content_type() == content_type and not part.get_filename():
            try:
                return str(part.get_content())
            except (KeyError, ValueError, LookupError):
                continue
    return ""


class _VisibleHtml(HTMLParser):
    """Visible text of a vendor bill. Tables keep a cell separator."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip += 1
        if tag in {"p", "div", "tr", "br", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")
        if tag == "td":
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1
        if tag == "tr":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _html_text(html: str) -> str:
    parser = _VisibleHtml()
    parser.feed(html)
    return "".join(parser.parts)


def _pdf_parts(message: Message) -> list[tuple[str, bytes]]:
    found: list[tuple[str, bytes]] = []
    for part in message.walk():
        name = part.get_filename()
        if not name or not str(name).lower().endswith(".pdf"):
            continue
        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes) and payload:
            found.append((str(name), payload))
    return found
