import asyncio
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from click.testing import CliRunner
from rich.console import Console
from textual.widgets import Static

from src.cli.main import cli
from src.cli.tui import AutobeanApp


def _plain(widget: Static) -> str:
    buffer = StringIO()
    console = Console(width=100, file=buffer)
    console.print(widget.content)
    return buffer.getvalue()


def test_ab_help_lists_tui() -> None:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "tui" in result.output
    assert "plaid" in result.output


def test_tui_command_runs_the_app() -> None:
    app = MagicMock()
    with patch("src.cli.tui.AutobeanApp", return_value=app):
        result = CliRunner().invoke(cli, ["tui"])
    assert result.exit_code == 0
    app.run.assert_called_once_with()


def test_tui_shows_commands_and_from_address() -> None:
    async def run() -> None:
        app = AutobeanApp()
        async with app.run_test() as pilot:
            commands = _plain(app.query_one("#commands", Static))
            invoice = _plain(app.query_one("#invoice", Static))
            assert "ab plaid" in commands
            assert "ab import" in commands
            assert "ab tui" in commands
            assert "mark@bizkite.net" in invoice
            assert "test@bizkite.net" in invoice
            assert "office365" in invoice
            assert "ab send-test" in commands
            assert "ab mail-audit" in commands
            await pilot.press("q")

    asyncio.run(run())


def test_tui_command_palette_ctrl_p() -> None:
    from textual.command import CommandPalette

    async def run() -> None:
        app = AutobeanApp()
        async with app.run_test() as pilot:
            await pilot.press("ctrl+p")
            await pilot.pause()
            assert isinstance(app.screen, CommandPalette)
            await pilot.press("escape")
            await pilot.press("q")

    asyncio.run(run())


def test_tui_is_text_based_and_keyboard_driven() -> None:
    from textual.widgets import Button

    from src.browse.station import CURRENT_FILE
    from src.cli.tui import VimDataTable
    from src.invoice.client_store import default_clients_dir

    repo = default_clients_dir().parent
    current = repo / CURRENT_FILE
    before = current.read_text(encoding="utf-8") if current.is_file() else None

    async def run() -> None:
        app = AutobeanApp()
        async with app.run_test() as pilot:
            assert len(app.query(Button)) == 0

            await pilot.press("space", "c")
            assert "clients" in str(app.query_one("#path-label", Static).render())
            await pilot.press("space", "l")
            assert app.query_one("#focus-column").has_class("ledger")

            leg_table = app.query_one("#ledger-table", VimDataTable)
            assert leg_table.has_focus
            if leg_table.row_count > 1:
                initial_row = leg_table.cursor_row
                await pilot.press("j")
                assert leg_table.cursor_row == initial_row + 1
                await pilot.press("k")
                assert leg_table.cursor_row == initial_row
                await pilot.press("G")
                assert leg_table.cursor_row == leg_table.row_count - 1
                await pilot.press("g")
                assert leg_table.cursor_row == 0

            preview = str(app.query_one("#preview-text", Static).render())
            assert preview.strip()
            await pilot.press("enter")
            assert str(app.query_one("#preview-text", Static).render()).strip()

            await pilot.press("/")
            filter_input = app.query_one("#ledger-filter")
            assert filter_input.has_focus

            await pilot.press("q")

    try:
        asyncio.run(run())
    finally:
        if before is None:
            current.unlink(missing_ok=True)
        else:
            current.write_text(before, encoding="utf-8")


def test_send_test_with_stripe_option() -> None:
    runner = CliRunner()
    with (
        patch("src.invoice.stripe_checkout.create_checkout_session", return_value="https://checkout.stripe.com/test"),
        patch("src.invoice.mail.send_message", return_value="msg-test"),
        patch("src.invoice.mail.generate_invoice_pdf", return_value=b"%PDF-test"),
    ):
        result = runner.invoke(cli, ["send-test", "--stripe", "--to", "test@bizkite.net"])
    assert result.exit_code == 0
    assert "https://checkout.stripe.com/test" in result.output


def test_cli_add_work_commands(tmp_path: Path) -> None:
    from pathlib import Path
    from src.invoice.client_store import TomlClientDirectory
    from src.invoice.service import DefaultInvoiceManager

    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    (client_dir / "config.toml").write_text(
        TomlClientDirectory().path_for("acme").read_text(encoding="utf-8").replace("acme", "acme"),
        encoding="utf-8",
    )

    runner = CliRunner()
    with patch("src.cli.invoices.DefaultInvoiceManager", return_value=DefaultInvoiceManager(clients_root=tmp_path)), \
         patch("src.cli.invoices.get_client_invoices_dir", return_value=tmp_path / "acme" / "invoices"):
        # 1. Test add-work auto-creates pending invoice and adds work item
        res1 = runner.invoke(
            cli,
            ["invoice", "add-work", "acme", "Resolved minor botnet incident", "--disposition", "retainer"],
        )
        assert res1.exit_code == 0
        assert "Added work product" in res1.output
        assert "resolved-minor-botnet-incident" in res1.output

        # 2. Test client workproduct alias
        res2 = runner.invoke(
            cli,
            ["client", "workproduct", "acme", "Custom migration support", "--disposition", "additional", "--hours", "2.0"],
        )
        assert res2.exit_code == 0
        assert "Added work product" in res2.output
        assert "custom-migration-support" in res2.output
        assert "(2.0 hrs)" in res2.output


def test_cli_ledger_commands() -> None:
    runner = CliRunner()
    res1 = runner.invoke(cli, ["ledger", "list"])
    assert res1.exit_code == 0
    assert "General Ledger" in res1.output

    res2 = runner.invoke(cli, ["ledger", "balances"])
    assert res2.exit_code == 0
    assert "Account Balances" in res2.output


def test_cli_plaid_commands() -> None:
    runner = CliRunner()

    # 1. Accounts list
    res_acc = runner.invoke(cli, ["plaid", "accounts"])
    assert res_acc.exit_code == 0
    assert "Connected Bank Accounts" in res_acc.output or "No bank accounts connected" in res_acc.output

    # 2. Connect sandbox with mock
    mock_service = MagicMock()
    mock_service.create_sandbox_item.return_value = (
        "access-sandbox-mock",
        "item-sandbox-mock",
        [
            MagicMock(
                name="Mock Checking",
                type="depository",
                subtype="checking",
                mask="0001",
                suggested_beancount_account="Assets:Bank:Checking",
            )
        ],
    )
    # Configure mock name attribute
    mock_service.create_sandbox_item.return_value[2][0].name = "Mock Checking"
    mock_service.register_connected_account.return_value = {"mock-id": "Assets:Bank:Checking"}

    with patch("src.cli.plaid.DefaultBankConnectionService", return_value=mock_service):
        res_conn = runner.invoke(cli, ["plaid", "connect", "--sandbox"])
        assert res_conn.exit_code == 0
        assert "Connected Sandbox Bank successfully" in res_conn.output



