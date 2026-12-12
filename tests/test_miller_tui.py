"""Miller columns: path jumps, invoice preview, and the ledger table."""

import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.browse.highlight import preview_plain
from src.cli.tui import AutobeanApp
from src.invoice.client_store import TomlClientDirectory
from src.invoice.registry import InvoiceRegistryEntry, write_registry
from src.invoice.service import DefaultInvoiceManager
from src.models.transaction import Transaction


class _EmptyLedger:
    def get_transactions(self, filter_spec: object | None = None) -> list[Transaction]:
        return []


def _company(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    pending = client_dir / "invoices" / "pending"
    pending.mkdir(parents=True)
    config = TomlClientDirectory().path_for("acme").read_text(encoding="utf-8")
    (client_dir / "config.toml").write_text(config.replace("acme", "acme"), encoding="utf-8")
    (pending / "a-bill.toml").write_text(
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
        encoding="utf-8",
    )
    (pending / "b-open.toml").write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "1065"',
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
        encoding="utf-8",
    )
    write_registry(
        client_dir / "invoices" / "invoices.usv",
        [
            InvoiceRegistryEntry(
                invoice_id="1064",
                period="2026-12",
                issue_date=date(2026, 12, 15),
                due_date=date(2027, 1, 1),
                amount=Decimal("2000.00"),
                status="pending",
                file_path="pending/a-bill.toml",
            ),
            InvoiceRegistryEntry(
                invoice_id="1065",
                period="2026-12",
                issue_date=date(2026, 12, 15),
                due_date=date(2027, 1, 1),
                amount=Decimal("2000.00"),
                status="pending",
                file_path="pending/b-open.toml",
            ),
        ],
    )


def test_preview_follows_the_highlighted_invoice_and_stays_open(tmp_path: Path) -> None:
    _company(tmp_path)
    app = AutobeanApp(invoice_manager=DefaultInvoiceManager(tmp_path), ledger_service=_EmptyLedger())

    async def run() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("space", "i", "l")
            shown = preview_plain(app.query_one("#preview-text").content)
            assert "INVOICE 1064" in shown
            assert "Extra work" in shown
            assert 'id = "1064"' in shown
            await pilot.press("j")
            shown = preview_plain(app.query_one("#preview-text").content)
            assert "Not sendable yet" in shown
            assert "Password security upgrade" in shown
            assert "unclassified" in shown
            await pilot.press("g")
            assert app.query_one("#focus-table").cursor_row == 0
            await pilot.press("h")
            assert app._path.name == "invoices"
            remembered = (tmp_path / ".autobean" / "current").read_text(encoding="utf-8").strip()
            assert remembered.endswith("acme/invoices")

    asyncio.run(run())


def test_pdf_in_the_paid_station_previews_without_crashing(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    paid = client_dir / "invoices" / "paid" / "2026"
    paid.mkdir(parents=True)
    config = TomlClientDirectory().path_for("acme").read_text(encoding="utf-8")
    (client_dir / "config.toml").write_text(config.replace("acme", "acme"), encoding="utf-8")
    (paid / "1061.toml").write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "1061"',
                "date = 2026-11-15",
                "due_date = 2026-12-01",
                'period = "2026-11"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    (paid / "1061.pdf").write_bytes(b"%PDF-1.4\n%\xd3\xeb\xe9\xe1\n1 0 obj\n")
    write_registry(
        client_dir / "invoices" / "invoices.usv",
        [
            InvoiceRegistryEntry(
                invoice_id="1061",
                period="2026-11",
                issue_date=date(2026, 11, 15),
                due_date=date(2026, 12, 1),
                amount=Decimal("2000.00"),
                status="paid",
                file_path="paid/2026/1061.toml",
            )
        ],
    )
    app = AutobeanApp(invoice_manager=DefaultInvoiceManager(tmp_path), ledger_service=_EmptyLedger())

    async def run() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("space", "i", "l", "l")
            shown = preview_plain(app.query_one("#preview-text").content)
            assert "PDF," in shown
            assert "INVOICE 1061" in shown
            assert 'id = "1061"' in shown
            assert app._path.name == "2026"

    asyncio.run(run())


def test_preview_failure_is_written_to_the_tui_log(tmp_path: Path, monkeypatch) -> None:
    _company(tmp_path)
    app = AutobeanApp(invoice_manager=DefaultInvoiceManager(tmp_path), ledger_service=_EmptyLedger())

    def explode(self: AutobeanApp, entry: object) -> str:
        raise UnicodeDecodeError("utf-8", b"\xd3", 0, 1, "invalid continuation byte")

    monkeypatch.setattr(AutobeanApp, "_preview_entry", explode)

    async def run() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("space", "i")
            shown = str(app.query_one("#preview-text").render())
            assert "Preview failed" in shown
            assert ".logs/tui.log" in shown

    asyncio.run(run())
    log = (tmp_path / ".logs" / "tui.log").read_text(encoding="utf-8")
    assert "UnicodeDecodeError" in log
    assert "invalid continuation byte" in log


def test_ledger_path_is_the_transaction_table(tmp_path: Path) -> None:
    _company(tmp_path)
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "foo.beancount").write_text(";\n", encoding="utf-8")
    app = AutobeanApp(invoice_manager=DefaultInvoiceManager(tmp_path), ledger_service=_EmptyLedger())

    async def run() -> None:
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.press("space", "l")
            assert app.query_one("#focus-column").has_class("ledger")
            assert app.query_one("#ledger-table").display is True
            labels = [column.label.plain for column in app.query_one("#ledger-table").columns.values()]
            assert labels[:2] == ["Date", "Amount"]
            assert app.query_one("#ledger-filter").styles.height.value == 1
            assert app.query_one("#ledger-filter").styles.margin.bottom == 0
            assert "foo.beancount" not in str(app.query_one("#preview-text").render())
            assert (tmp_path / ".autobean" / "current").read_text(encoding="utf-8").strip() == "ledger"

    asyncio.run(run())


def test_miller_headers_and_focus_width(tmp_path: Path) -> None:
    app = AutobeanApp(invoice_manager=DefaultInvoiceManager(tmp_path), ledger_service=_EmptyLedger())

    async def run() -> None:
        async with app.run_test(size=(100, 24)):
            titles = [
                str(app.query_one("#context-title").render()),
                str(app.query_one("#focus-title").render()),
                str(app.query_one("#content-title").render()),
            ]
            assert titles == ["Context", "Focus", "Content"]
            assert app.query_one("#focus-column").styles.width.value == 1.2

    asyncio.run(run())
