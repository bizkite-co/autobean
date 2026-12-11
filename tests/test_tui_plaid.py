"""Plaid commands from the TUI command palette."""

import asyncio
import inspect
from contextlib import nullcontext
from pathlib import Path

from src.bank.sync_service import SyncReport
from src.cli.plaid import connect_plaid_account
from src.cli.tui import AutobeanApp
from src.invoice.service import DefaultInvoiceManager
from src.models.transaction import Transaction


class _EmptyLedger:
    def get_transactions(self, filter_spec: object | None = None) -> list[Transaction]:
        return []


def test_connect_function_accepts_the_tui_arguments() -> None:
    params = inspect.signature(connect_plaid_account).parameters
    assert {"sandbox", "port", "replace"} <= set(params)
    assert not hasattr(connect_plaid_account, "main")


def test_palette_connect_and_sync_call_plaid(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(
        "src.cli.tui.connect_plaid_account",
        lambda sandbox, port, replace: calls.append(("connect", sandbox, port, replace)),
    )
    def _sync() -> SyncReport:
        calls.append(("sync",))
        return SyncReport(status="ok")

    monkeypatch.setattr("src.cli.tui.sync_configured_accounts", _sync)
    monkeypatch.setattr(
        "src.cli.tui.reconnect_plaid_account",
        lambda token, port: calls.append(("reconnect", token, port)),
    )
    monkeypatch.setenv("PLAID_ENVIRONMENT", "production")
    monkeypatch.setattr(AutobeanApp, "suspend", lambda self: nullcontext())
    app = AutobeanApp(
        invoice_manager=DefaultInvoiceManager(tmp_path),
        ledger_service=_EmptyLedger(),
    )

    async def run() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            app.action_connect_bank()
            assert "production" in str(app.query_one("#status-label").render())
            app.action_sync_plaid()
            app.action_reconnect_bank()
            await pilot.press("q")

    asyncio.run(run())
    assert calls == [
        ("connect", False, 4321, False),
        ("sync",),
        ("reconnect", None, 4321),
    ]
