import asyncio
from io import StringIO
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
