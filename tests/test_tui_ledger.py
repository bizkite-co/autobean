import asyncio
from datetime import date
from decimal import Decimal

import pytest
from textual.color import Color

from src.cli.ledger import _format_transaction_amount, format_amount
from src.cli.tui import AutobeanApp
from src.ledger.service import LedgerFilter
from src.models.account import AccountName
from src.models.amount import Amount
from src.browse.station import BrowseEntry
from src.models.transaction import Posting, Transaction


class _Ledger:
    def __init__(self, transactions: list[Transaction]) -> None:
        self.transactions = transactions

    def get_transactions(self, filter_spec: LedgerFilter | None = None) -> list[Transaction]:
        if filter_spec and filter_spec.query:
            query = filter_spec.query.lower()
            return [txn for txn in self.transactions if query in txn.payee.lower()]
        return list(self.transactions)


def _txn(payee: str, amount: str, account_id: str = "") -> Transaction:
    metadata = {"plaid_account_id": account_id, "plaid_id": "x"} if account_id else {"source": "intuit"}
    return Transaction(
        date=date(2026, 9, 30),
        payee=payee,
        narration="A" * 180,
        postings=[
            Posting(
                account=AccountName.from_string("Assets:Bank:Checking"),
                units=Amount(number=Decimal(amount)),
            )
        ],
        metadata=metadata,
    )


def test_directory_rows_end_with_a_slash() -> None:
    from pathlib import Path

    from src.cli.tui import _entry_label

    folder = _entry_label(BrowseEntry("acme", Path("acme"), "dir"))
    ledger = _entry_label(BrowseEntry("ledger", Path("ledger"), "ledger"))
    note = _entry_label(BrowseEntry("notes.txt", Path("notes.txt"), "file"))
    assert folder.plain == "acme/"
    assert ledger.plain == "ledger/"
    assert note.plain == "notes.txt"
    assert "bold" in str(folder.style)


def test_amount_column_uses_the_bank_deposit() -> None:
    txn = Transaction(
        date=date(2026, 12, 4),
        payee="ACME",
        postings=[
            Posting(
                account=AccountName.from_string("Assets:AccountsReceivable:Acme"),
                units=Amount(number=Decimal("-5300.00")),
            ),
            Posting(
                account=AccountName.from_string("Assets:Bank:Checking"),
                units=Amount(number=Decimal("5300.00")),
            ),
        ],
    )
    assert _format_transaction_amount(txn).plain == "  5,300.00"


def test_account_label_shows_the_number_and_the_ids() -> None:
    from src.cli.ledger import account_masks, posting_label, transaction_facts

    txn = _txn("Grammarly", "-144.00", "acct-checking")
    txn.metadata["plaid_id"] = "posted-1"
    masks = account_masks(
        [
            {
                "account_details": [
                    {"account_id": "acct-checking", "mask": "9999", "name": "Checking"},
                ]
            }
        ]
    )
    assert posting_label(txn, txn.postings[0], masks) == "Assets:Bank:Checking 9999"
    named = _txn("Acme", "-1.00")
    named.metadata = {"account-mask": "4369"}
    named.postings[0].account = AccountName.from_string("Assets:Bank:Chase:Checking:X4369")
    assert posting_label(named, named.postings[0], {}) == "Assets:Bank:Chase:Checking:X4369"
    facts = dict(transaction_facts(txn))
    assert facts["plaid_id"] == "posted-1"
    assert facts["plaid_account_id"] == "acct-checking"
    billed = _txn("Namecheap", "-250.14", "acct-checking")
    billed.metadata["vendor-bill"] = "acme-host/221343965"
    billed.metadata["bill-mail"] = "2026-12-04-acme-host-aaaaaaaa"
    billed.metadata["bill-lines"] = "example.test 2 years 229.96\nexample.org 1 year 19.98"
    from src.cli.ledger import transaction_preview_text

    shown = transaction_preview_text(billed, masks)
    assert " | " not in shown
    assert "Plaid transaction" in shown
    assert "Bill Email" in shown
    assert shown.index("Plaid transaction") < shown.index("Bill Email")
    assert shown.index("Bill Email") < shown.index("example.test") < shown.index("example.org")
    assert "acme-host/221343965" in shown
    assert "Postings" not in shown


def test_bill_email_aligns_the_email_total_with_the_charge() -> None:
    from rich.table import Table
    from rich.text import Text

    from src.cli.ledger import transaction_preview, transaction_preview_text

    body = "\n".join(
        [
            "Renewal Date",
            "Dec 4, 2026",
            "Order Number",
            "221343965",
            "Transaction ID",
            "100000001",
            "User Name",
            "Example User",
            "Address",
            "Example Person",
            "1 Main St",
            "Payment source",
            "Credit Card **** 9999",
            "Initial Charge",
            "$12.00",
            "Final Cost",
            "$12.00",
            "Total Refund",
            "N/A",
            "Refund Transaction ID",
            "N/A",
            "Refunded to",
            "N/A",
        ]
    )
    billed = _txn("Namecheap", "-12.00", "acct-checking")
    billed.metadata["vendor-bill"] = "acme-host/221343965"
    billed.metadata["bill-mail"] = "2026-12-04-acme-host-aaaaaaaa"
    billed.metadata["bill-lines"] = "example.test 2 years 10.00\nexample.org 1 year 2.00"
    shown = transaction_preview_text(billed, bill_text=body)
    assert "Bill Email" in shown
    assert "Plaid transaction" in shown
    assert shown.index("Plaid transaction") < shown.index("Bill Email") < shown.index("example.test")
    assert "Example User" in shown
    assert "Credit Card **** 9999" in shown
    assert "Total Refund" in shown
    assert "N/A" in shown
    assert "1 Main St" not in shown
    assert "Example Person" not in shown
    assert "Postings" not in shown

    def row(label: str) -> str:
        return next(line for line in shown.splitlines() if line.split("  ", 1)[0].rstrip() == label)

    money = [row(label) for label in ("Account", "Initial Charge", "Final Cost", "example.test", "example.org")]
    assert len({line.rfind(".") for line in money}) == 1
    assert row("Total Refund").rfind("N/A") + 3 == row("Final Cost").rfind(".") + 3
    preview = transaction_preview(billed, bill_text=body)
    assert isinstance(preview, Table)
    assert preview.box is None
    labels = [cell.plain if isinstance(cell, Text) else str(cell) for cell in preview.columns[0]._cells]
    assert labels[0] == "Plaid transaction"
    assert "Bill Email" in labels
    headings = [
        cell
        for cell in preview.columns[0]._cells
        if isinstance(cell, Text) and cell.plain in {"Plaid transaction", "Bill Email"}
    ]
    assert len(headings) == 2
    assert all("cyan" in str(cell.style) for cell in headings)
    assert "Postings" not in labels
    final = next(cell for cell in preview.columns[0]._cells if isinstance(cell, Text) and cell.plain == "Final Cost")
    product = next(cell for cell in preview.columns[0]._cells if isinstance(cell, Text) and cell.plain == "example.test")
    assert "grey70" in str(final.style)
    assert "grey70" not in str(product.style)
    amounts = [cell for cell in preview.columns[2]._cells if isinstance(cell, Text) and cell.plain.strip()]
    assert any("red" in str(cell.style) for cell in amounts)
    assert any("green" in str(cell.style) for cell in amounts)


def test_ledger_preview_reads_the_saved_bill_email(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    folder = tmp_path / "inbox" / "mail" / "2026-12-04-acme-host-aaaaaaaa"
    folder.mkdir(parents=True)
    (folder / "body.txt").write_text(
        "\n".join(
            [
                "Order Number",
                "221343965",
                "Address",
                "1 Main St",
                "Final Cost",
                "$12.00",
                "Total Refund",
                "N/A",
            ]
        ),
        encoding="utf-8",
    )
    billed = _txn("Namecheap", "-12.00", "acct-checking")
    billed.metadata["bill-mail"] = "2026-12-04-acme-host-aaaaaaaa"
    monkeypatch.setattr("src.cli.tui.write_system_clipboard", lambda text: True)
    app = AutobeanApp(ledger_service=_Ledger([billed]))

    async def run() -> None:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("space", "l")
            from rich.console import Console

            console = Console(width=120, force_terminal=False)
            with console.capture() as captured:
                console.print(app.query_one("#preview-text").content)
            preview = captured.get()
            assert "Bill Email" in preview
            assert "221343965" in preview
            assert "Final Cost" in preview
            assert "Total Refund" in preview
            assert "1 Main St" not in preview
            await pilot.press("y")
            assert "Bill Email" in app.clipboard
            assert "221343965" in app.clipboard
            assert "1 Main St" not in app.clipboard

    asyncio.run(run())


def test_ledger_preview_shows_the_account_number(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "accounts.json").write_text(
        '{"accounts":[{"account_details":[{"account_id":"acct-checking","mask":"9999"}]}]}\n',
        encoding="utf-8",
    )
    app = AutobeanApp(ledger_service=_Ledger([_txn("Grammarly", "-144.00", "acct-checking")]))

    async def run() -> None:
        async with app.run_test(size=(120, 30)):
            app.action_jump_ledger()
            from rich.console import Console

            console = Console(width=120, force_terminal=False)
            with console.capture() as captured:
                console.print(app.query_one("#preview-text").content)
            preview = captured.get()
            assert "Assets:Bank:Checking 9999" in preview
            assert "plaid_id" in preview
            assert "acct-checking" in preview
            assert "Plaid transaction" in preview

    asyncio.run(run())


def test_usd_amounts_align_through_ten_thousand() -> None:
    small = format_amount(Decimal("-42.50"))
    mid = format_amount(Decimal("5300"))
    edge = format_amount(Decimal("-10000"))
    big = format_amount(Decimal("-100000"))
    assert "USD" not in small
    assert small.index(".") == mid.index(".") == edge.index(".")
    assert edge == "-10,000.00"
    assert len(edge) == 10
    assert big == "-100,000.00"
    assert big.index(".") == small.index(".") + 1
    assert format_amount(Decimal("1.00"), "EUR").endswith(" EUR")


def test_directory_columns_have_no_name_header_and_use_the_black_screen(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    app = AutobeanApp(ledger_service=_Ledger([]))

    async def run() -> None:
        async with app.run_test(size=(100, 20)):
            assert app.query_one("#parent-table").show_header is False
            assert app.query_one("#focus-table").show_header is False
            assert app.query_one("#ledger-table").show_header is True
            assert app.screen.styles.background == Color.parse("#000")
            focus = app.query_one("#focus-column").styles.background
            assert focus.r == 0
            assert focus.g == 0
            assert focus.b > 0
            assert focus.a == pytest.approx(0.1, abs=0.02)

    asyncio.run(run())


def test_y_copies_the_ledger_row_not_its_key(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    monkeypatch.setattr("src.cli.tui.write_system_clipboard", lambda text: True)
    app = AutobeanApp(ledger_service=_Ledger([_txn("Namecheap", "-250.14", "acct-checking")]))

    async def run() -> None:
        async with app.run_test(size=(120, 24)) as pilot:
            await pilot.press("space", "l", "y")
            assert "Namecheap" in app.clipboard
            assert "250.14" in app.clipboard
            assert app.clipboard != "0"
            plaid = next(line for line in app.clipboard.splitlines() if line.startswith("plaid_id"))
            assert plaid.split()[-1] == "x"

    asyncio.run(run())


def test_tui_fetch_mail_uses_the_mail_api(tmp_path, monkeypatch) -> None:
    from src.mail.review import FetchResult

    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    calls: list[dict[str, object]] = []

    def fake_fetch(**kwargs: object) -> tuple[str, FetchResult]:
        calls.append(kwargs)
        return "billing@example.test", FetchResult(("2026-01-02-example-aaaaaaaa",), 4, 1)

    monkeypatch.setattr("src.mail.service.fetch_mailbox", fake_fetch)
    app = AutobeanApp(ledger_service=_Ledger([]))

    async def run() -> None:
        from contextlib import contextmanager

        suspended = []

        @contextmanager
        def fake_suspend():
            suspended.append(True)
            yield

        async with app.run_test(size=(120, 24)):
            app.suspend = fake_suspend  # type: ignore[method-assign]
            app.action_fetch_mail()
            status = str(app.query_one("#status-label").render())
            assert suspended == [True]
            assert calls == [{}]
            assert "1 new, 4 already saved, 1 skipped." in status
            assert "billing@example.test" in status
            assert "2026-01-02-example-aaaaaaaa" in status

    asyncio.run(run())


def test_book_banner_names_the_context(monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    app = AutobeanApp(ledger_service=_Ledger([]))

    async def run() -> None:
        async with app.run_test(size=(100, 16)):
            banner = str(app.query_one("#book-banner").render())
            status = str(app.query_one("#ledger-status").render())
            assert "PRODUCTION" in banner
            assert "abean-uat" not in banner
            assert "PRODUCTION" in status
            assert "Sandbox rows" not in status
            banner_widget = app.query_one("#book-banner")
            assert banner_widget.has_class("production")
            assert banner_widget.styles.color == Color.parse("green")
            assert banner_widget.styles.background.a == 0

    asyncio.run(run())


def test_sandbox_book_banner_is_yellow(monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "sandbox")
    app = AutobeanApp(ledger_service=_Ledger([]))

    async def run() -> None:
        async with app.run_test(size=(100, 16)):
            banner = app.query_one("#book-banner")
            assert "SANDBOX" in str(banner.render())
            assert banner.has_class("sandbox")
            assert banner.styles.color == Color.parse("yellow")
            assert banner.styles.background.a == 0

    asyncio.run(run())


def test_production_ledger_omits_sandbox_rows(monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    monkeypatch.setattr("src.cli.tui.sandbox_plaid_account_ids", lambda: {"sandbox-acct"})
    books = _txn("West Monroe", "-42.50")
    sandbox = _txn("Uber", "-5.40", account_id="sandbox-acct")
    app = AutobeanApp(ledger_service=_Ledger([sandbox, books]))

    async def run() -> None:
        async with app.run_test(size=(100, 20)):
            table = app.query_one("#ledger-table")
            labels = [column.label.plain for column in table.columns.values()]
            assert labels[:2] == ["Date", "Amount"]
            assert table.row_count == 1
            assert app._ledger_transactions[0].payee == "West Monroe"
            row_key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
            amount_key = list(table.columns.keys())[1]
            shown = table.get_cell(row_key, amount_key)
            assert getattr(shown, "plain", str(shown)).endswith("-42.50")
            keys = [binding.key if hasattr(binding, "key") else binding[0] for binding in app.BINDINGS]
            assert "b" not in keys

    asyncio.run(run())
