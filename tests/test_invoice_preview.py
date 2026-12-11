"""Invoice preview in the terminal and the TUI."""

import asyncio
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path

from rich.console import Console

from src.browse.highlight import preview_plain
from src.cli.tui import PREVIEW_SEEK_LINES, AutobeanApp, nvim_argv
from src.invoice.client_store import TomlClientDirectory
from src.invoice.preview import invoice_preview_text
from src.invoice.registry import InvoiceRegistryEntry, write_registry
from src.invoice.service import DefaultInvoiceManager
from src.models.transaction import Transaction


class _EmptyLedger:
    def get_transactions(self, filter_spec: object | None = None) -> list[Transaction]:
        return []


def _client(tmp_path: Path, invoice_toml: str, invoice_id: str, filename: str) -> Path:
    client_dir = tmp_path / "acme"
    pending = client_dir / "invoices" / "pending"
    pending.mkdir(parents=True)
    config = TomlClientDirectory().path_for("acme").read_text(encoding="utf-8")
    (client_dir / "config.toml").write_text(config.replace("acme", "acme"), encoding="utf-8")
    (pending / filename).write_text(invoice_toml, encoding="utf-8")
    write_registry(
        client_dir / "invoices" / "invoices.usv",
        [
            InvoiceRegistryEntry(
                invoice_id=invoice_id,
                period="2026-12",
                issue_date=date(2026, 12, 15),
                due_date=date(2027, 1, 1),
                amount=Decimal("2000.00"),
                status="pending",
                file_path=f"pending/{filename}",
            )
        ],
    )
    return pending / filename


def test_billable_invoice_previews_as_plain_text(tmp_path: Path) -> None:
    document = _client(
        tmp_path,
        "\n".join(
            [
                "[invoice]",
                'id = "1064"',
                "date = 2026-12-15",
                "due_date = 2027-01-01",
                'period = "2026-12"',
                "",
                "[[added]]",
                'id = "extra"',
                'title = "Extra work"',
                'disposition = "additional"',
                'hours = "2"',
                "",
            ]
        ),
        "1064",
        "2026-12.toml",
    )
    text = invoice_preview_text("acme", document, tmp_path)
    assert "INVOICE 1064" in text
    assert "$2,300.00" in text
    assert "Extra work" in text


def test_unclassified_invoice_preview_lists_the_work(tmp_path: Path) -> None:
    document = _client(
        tmp_path,
        "\n".join(
            [
                "[invoice]",
                'id = "1064"',
                "date = 2026-12-15",
                "due_date = 2027-01-01",
                "",
                "[[added]]",
                'id = "bcrypt"',
                'title = "Password security upgrade"',
                'hours = "8"',
                "",
            ]
        ),
        "1064",
        "2026-12.toml",
    )
    text = invoice_preview_text("acme", document, tmp_path)
    assert "Not sendable yet" in text
    assert "Password security upgrade" in text
    assert "unclassified" in text


def test_enter_on_the_invoice_row_shows_the_preview(tmp_path: Path) -> None:
    _client(
        tmp_path,
        "\n".join(
            [
                "[invoice]",
                'id = "1064"',
                "date = 2026-12-15",
                "due_date = 2027-01-01",
                'period = "2026-12"',
                "",
                "[[added]]",
                'id = "extra"',
                'title = "Extra work"',
                'disposition = "additional"',
                'hours = "2"',
                "",
            ]
        ),
        "1064",
        "2026-12.toml",
    )
    app = AutobeanApp(
        invoice_manager=DefaultInvoiceManager(tmp_path),
        ledger_service=_EmptyLedger(),
    )

    async def run() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("space", "i")
            await pilot.press("l")
            pane = app.query_one("#preview-pane")
            table = app.query_one("#focus-table")
            assert pane.region.x >= table.region.x + table.region.width - 1
            content = app.query_one("#preview-text").content
            shown = preview_plain(content)
            assert "INVOICE 1064" in shown
            assert "Extra work" in shown
            assert 'id = "1064"' in shown
            assert any("$text" in span.style for span in content.spans)
            await pilot.press("enter")
            assert "INVOICE 1064" in preview_plain(app.query_one("#preview-text").content)

    asyncio.run(run())


def test_shift_j_and_k_scroll_the_preview(tmp_path: Path) -> None:
    added = [
        line
        for index in range(40)
        for line in (
            "[[added]]",
            f'id = "work-{index}"',
            f'title = "Work item {index}"',
            'hours = "1"',
            "",
        )
    ]
    _client(
        tmp_path,
        "\n".join(
            [
                "[invoice]",
                'id = "1064"',
                "date = 2026-12-15",
                "due_date = 2027-01-01",
                "",
                *added,
            ]
        ),
        "1064",
        "2026-12.toml",
    )
    app = AutobeanApp(
        invoice_manager=DefaultInvoiceManager(tmp_path),
        ledger_service=_EmptyLedger(),
    )

    async def run() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("space", "i")
            await pilot.press("l")
            pane = app.query_one("#preview-pane")
            table = app.query_one("#focus-table")
            assert pane.max_scroll_y > PREVIEW_SEEK_LINES
            row = table.cursor_row
            start = pane.scroll_y
            await pilot.press("J")
            assert pane.scroll_y == start + PREVIEW_SEEK_LINES
            assert table.cursor_row == row
            await pilot.press("K")
            assert pane.scroll_y == start
            assert table.cursor_row == row

    asyncio.run(run())


def test_e_opens_the_selected_invoice_in_nvim(tmp_path: Path, monkeypatch) -> None:
    document = _client(
        tmp_path,
        "\n".join(
            [
                "[invoice]",
                'id = "1064"',
                "date = 2026-12-15",
                "due_date = 2027-01-01",
                'period = "2026-12"',
                "",
            ]
        ),
        "1064",
        "2026-12.toml",
    )
    opened: list[list[str]] = []

    @contextmanager
    def _stay_open(self):
        yield

    monkeypatch.setattr(AutobeanApp, "suspend", _stay_open)
    monkeypatch.setattr("src.cli.tui.subprocess.run", lambda argv, check=False: opened.append(argv))
    monkeypatch.setattr("src.cli.tui.shutil.which", lambda name: "/usr/bin/nvim" if name == "nvim" else None)
    app = AutobeanApp(
        invoice_manager=DefaultInvoiceManager(tmp_path),
        ledger_service=_EmptyLedger(),
    )

    async def run() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("space", "i")
            await pilot.press("l")
            await pilot.press("e")

    asyncio.run(run())
    assert opened == [["/usr/bin/nvim", str(document.resolve())]]


class _Payments:
    def __init__(self, transactions: list[Transaction]) -> None:
        self.transactions = transactions

    def get_transactions(self, filter_spec: object | None = None) -> list[Transaction]:
        return list(self.transactions)


def test_ledger_payment_shows_the_related_invoice(tmp_path: Path) -> None:
    _client(
        tmp_path,
        "\n".join(
            [
                "[invoice]",
                'id = "1064"',
                "date = 2026-12-15",
                "due_date = 2027-01-01",
                'period = "2026-12"',
                "",
                "[[added]]",
                'id = "extra"',
                'title = "Extra work"',
                'disposition = "additional"',
                'hours = "2"',
                "",
            ]
        ),
        "1064",
        "2026-12.toml",
    )
    manager = DefaultInvoiceManager(tmp_path)
    assert manager.preview_invoice_by_id("1064")
    assert "INVOICE 1064" in (manager.preview_invoice_by_id("1064") or "")
    assert manager.preview_invoice_by_id("9999") is None
    payment = Transaction(
        date=date(2026, 12, 4),
        payee="ACME",
        narration="VENDOR PMT",
        metadata={"invoice_id": "1064"},
    )
    app = AutobeanApp(invoice_manager=manager, ledger_service=_Payments([payment]))

    async def run() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("space", "l")
            rendered = StringIO()
            Console(file=rendered, width=120, force_terminal=False).print(app.query_one("#preview-text").content)
            shown = rendered.getvalue()
            assert "INVOICE 1064" in shown
            assert "Extra work" in shown
            assert "ACME" in shown

    asyncio.run(run())


def test_nvim_argv_uses_the_editor_when_nvim_is_missing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("src.cli.tui.shutil.which", lambda name: None)
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", "vi")
    assert nvim_argv(tmp_path / "2026-12.toml") == ["vi", str(tmp_path / "2026-12.toml")]
