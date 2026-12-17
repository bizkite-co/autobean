"""Incoming invoice review. No network and no live mailbox."""

from datetime import date
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli.main import cli
from src.mail.imapbox import _public_error, _token_from_output, token_command
from src.mail.review import (
    MailDocument,
    MailHeader,
    fetch_incoming,
    looks_like_incoming_invoice,
    review_slug,
    save_review,
)


class _Box:
    def __init__(self, headers: list[MailHeader]) -> None:
        self._headers = headers
        self.fetched: list[str] = []

    def list_since(self, since: date) -> list[MailHeader]:
        return [header for header in self._headers if header.sent_on is None or header.sent_on >= since]

    def fetch(self, uid: str) -> MailDocument:
        self.fetched.append(uid)
        header = next(item for item in self._headers if item.uid == uid)
        return MailDocument(
            header=header,
            text="Amount due 12.00",
            attachments=(("Invoice 1049.pdf", b"%PDF-1.4"), ("notes.txt", b"no")),
        )


def _header(uid: str, subject: str, *, message_id: str = "") -> MailHeader:
    return MailHeader(
        uid=uid,
        message_id=message_id or f"<{uid}@example.test>",
        sender="Billing <billing@namecheap.com>",
        subject=subject,
        sent_on=date(2025, 12, 2),
    )


def test_aws_notice_keeps_the_account_and_invoice_id(tmp_path: Path) -> None:
    header = MailHeader(
        uid="1",
        message_id="<aws@example.test>",
        sender="Amazon Web Services <aws-receivables-support@email.amazon.com>",
        subject="Amazon Web Services Invoice Available [Account: 111111111111] [Invoice ID: 1000000001]",
        sent_on=date(2025, 12, 2),
        to="admin@example.test",
        cc="owner@example.test",
    )
    assert looks_like_incoming_invoice(header)
    assert review_slug(header).startswith("2025-12-02-amazon-")
    folder = save_review(tmp_path, MailDocument(header=header, text="", attachments=()))
    text = (folder / "message.toml").read_text(encoding="utf-8")
    assert 'vendor = "Amazon Web Services"' in text
    assert 'account = "111111111111"' in text
    assert 'invoice_id = "1000000001"' in text
    assert 'cc = "owner@example.test"' in text


def test_subject_words_select_an_invoice() -> None:
    from src.mail.imapbox import _imap_quoted
    from src.mail.review import BILLING_SUBJECT_PHRASES, INVOICE_SUBJECT_WORDS

    assert "renewal" in INVOICE_SUBJECT_WORDS
    assert "Important auto-renewal information" in BILLING_SUBJECT_PHRASES
    assert _imap_quoted("Important auto-renewal information") == '"Important auto-renewal information"'
    assert looks_like_incoming_invoice(_header("1", "Your invoice is ready"))
    assert looks_like_incoming_invoice(_header("2", "December billing statement"))
    assert looks_like_incoming_invoice(_header("4", "Important auto-renewal information"))
    assert looks_like_incoming_invoice(_header("5", "Namecheap Order Summary (Order# 100);"))
    assert looks_like_incoming_invoice(_header("6", "Namecheap Renewals"))
    assert looks_like_incoming_invoice(_header("7", "your domains will expire in 30 days - renew now"))
    assert not looks_like_incoming_invoice(_header("3", "Build a house"))


def test_html_only_message_keeps_the_visible_bill() -> None:
    from email import message_from_bytes
    from email.policy import default

    from src.mail.imapbox import _plain_text

    raw = (
        b"Content-Type: text/html; charset=us-ascii\r\n\r\n"
        b"<html><body><p>Amount due: $250.14</p>"
        b"<table><tr><td>example.test</td><td>$250.14</td></tr></table>"
        b"<script>secret</script></body></html>"
    )
    text = _plain_text(message_from_bytes(raw, policy=default))
    assert "Amount due: $250.14" in text
    assert "example.test" in text
    assert "secret" not in text


def test_fetch_mailbox_saves_into_the_book_inbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.mail.review import FetchResult
    from src.mail.service import fetch_mailbox

    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    box = _Box([_header("9", "Invoice 1049", message_id="<1049@example.test>")])
    box.address = "billing@example.test"
    box.closed = False
    box.close = lambda: setattr(box, "closed", True)
    seen: dict[str, object] = {}

    def open_mailbox(address: str, token: str, *, limit: int) -> _Box:
        seen["address"] = address
        seen["token"] = token
        seen["limit"] = limit
        return box

    monkeypatch.setattr("src.mail.service.mailbox_address", lambda: "billing@example.test")
    monkeypatch.setattr("src.mail.service.read_access_token", lambda command: "test-token")
    monkeypatch.setattr("src.mail.service.token_command", lambda: ["fake-login"])
    monkeypatch.setattr("src.mail.service.ImapMailbox", open_mailbox)
    address, result = fetch_mailbox(since=date(2025, 1, 1), limit=10)
    assert address == "billing@example.test"
    assert seen == {"address": "billing@example.test", "token": "test-token", "limit": 10}
    assert box.closed is True
    assert isinstance(result, FetchResult)
    assert len(result.saved) == 1
    assert (tmp_path / "inbox" / "mail" / result.saved[0] / "body.txt").is_file()


def test_fetch_mailbox_can_take_an_open_mailbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.mail.service import fetch_mailbox

    def fail() -> list[str]:
        raise AssertionError("login")

    monkeypatch.setattr("src.mail.service.token_command", fail)
    box = _Box(
        [
            MailHeader(
                "1",
                "<1@example.test>",
                "Billing <billing@example.test>",
                "Invoice 1",
                date(2026, 1, 2),
            )
        ]
    )
    box.address = "billing@example.test"
    address, result = fetch_mailbox(mailbox=box, root=tmp_path, since=date(2025, 1, 1))
    assert address == "billing@example.test"
    assert result.saved
    assert box.fetched == ["1"]


def test_mail_fetch_command_uses_the_mail_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.mail.review import FetchResult

    calls: list[dict[str, object]] = []

    def fake_fetch(*, since: date | None = None, limit: int = 200) -> tuple[str, FetchResult]:
        calls.append({"since": since, "limit": limit})
        return "billing@example.test", FetchResult(("2026-01-02-example-aaaaaaaa",), 2, 3)

    monkeypatch.setattr("src.mail.service.fetch_mailbox", fake_fetch)
    result = CliRunner().invoke(cli, ["mail", "fetch", "--since", "2026-01-01", "--limit", "15"])
    assert result.exit_code == 0
    assert calls == [{"since": date(2026, 1, 1), "limit": 15}]
    assert "Signing in. Approve Windows Hello if it appears." in result.output
    assert "1 new, 2 already saved, 3 skipped. Mailbox billing@example.test." in result.output
    assert "2026-01-02-example-aaaaaaaa" in result.output


def test_fetch_saves_the_pdf_and_skips_a_second_copy(tmp_path: Path) -> None:
    box = _Box([
        _header("9", "Invoice 1049", message_id="<1049@example.test>"),
        _header("10", "Lunch tomorrow"),
    ])
    first = fetch_incoming(box, tmp_path, since=date(2025, 1, 1))
    second = fetch_incoming(box, tmp_path, since=date(2025, 1, 1))
    assert len(first.saved) == 1
    assert first.skipped == 1
    assert second.already_saved == 1
    assert box.fetched == ["9"]
    folder = tmp_path / review_slug(_header("9", "Invoice 1049", message_id="<1049@example.test>"))
    assert (folder / "Invoice_1049.pdf").read_bytes() == b"%PDF-1.4"
    text = (folder / "message.toml").read_text(encoding="utf-8")
    assert 'status = "review"' in text
    assert "notes.txt" not in text


def test_attachment_names_cannot_leave_the_review_folder(tmp_path: Path) -> None:
    header = _header("1", "Invoice")
    save_review(
        tmp_path,
        MailDocument(header=header, text="", attachments=(("../outside.pdf", b"%PDF"),)),
    )
    folder = tmp_path / review_slug(header)
    assert (folder / "outside.pdf").is_file()
    assert not (tmp_path.parent / "outside.pdf").exists()


def test_token_output_keeps_the_secret_out_of_errors() -> None:
    token = "a" * 40
    assert _token_from_output(f"noise\n{token}\n") == token
    assert "aaaa" not in _public_error(f"access token {token}\nlogin window closed")
    assert "login window closed" in _public_error(f"access token {token}\nlogin window closed")


def test_login_timeout_stays_a_short_message(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    def expired(*_args: object, **_kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="mail", timeout=1)

    monkeypatch.setattr("src.mail.imapbox.subprocess.run", expired)
    with pytest.raises(RuntimeError, match="Windows Hello"):
        from src.mail.imapbox import read_access_token

        read_access_token(["mail-login"])


def test_token_command_uses_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ABEAN_MAIL_TOKEN_COMMAND", "op read op://Private/example/token")
    assert token_command() == ["op", "read", "op://Private/example/token"]


def test_mail_review_lists_a_saved_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    header = _header("1", "Invoice 1049", message_id="<1049@example.test>")
    save_review(tmp_path / "inbox" / "mail", MailDocument(header=header, text="due", attachments=()))
    result = CliRunner().invoke(cli, ["mail", "review"])
    assert result.exit_code == 0
    assert "Invoice 1049" in result.output
    assert "Billing" in result.output
