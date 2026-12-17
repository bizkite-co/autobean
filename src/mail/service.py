"""Mailbox review for the book.

The CLI and the TUI both call this. Neither one signs in or saves messages
on its own.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from src.books import inbox_dir, prepare_account_dirs
from src.mail.imapbox import ImapMailbox, mailbox_address, read_access_token, token_command
from src.mail.review import FetchResult, Mailbox, fetch_incoming

DEFAULT_SINCE = date(2022, 1, 1)
DEFAULT_LIMIT = 200


def fetch_mailbox(
    *,
    since: date | None = None,
    limit: int = DEFAULT_LIMIT,
    mailbox: Mailbox | None = None,
    root: Path | None = None,
) -> tuple[str, FetchResult]:
    """Save new invoice mail into this book's review inbox.

    ``mailbox`` is for a caller that already has a mailbox. The normal call
    signs in, reads the book inbox, and closes the connection.
    """
    start = since or DEFAULT_SINCE
    connection: ImapMailbox | None = None
    if mailbox is None:
        prepare_account_dirs()
        address = mailbox_address()
        connection = ImapMailbox(address, read_access_token(token_command()), limit=limit)
        mailbox = connection
    else:
        address = str(getattr(mailbox, "address", "") or "")
    destination = root if root is not None else inbox_dir() / "mail"
    try:
        return address, fetch_incoming(mailbox, destination, since=start)
    finally:
        if connection is not None:
            connection.close()
