from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, Static

from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_MAIL_TRANSPORT, INVOICE_TEST_TO_EMAIL

COMMANDS = (
    ("plaid", "Sync transactions from Plaid"),
    ("import", "Import a Chase or Amex CSV"),
    ("run", "Sync Plaid and import inbox CSVs"),
    ("check", "Validate the ledger with bean-check"),
    ("send-test", "Email a sample invoice to the test recipient"),
    ("mail-audit", "Trace a sent invoice in Exchange Online"),
    ("client", "Create and classify client descriptors"),
    ("tui", "Open this terminal UI"),
)


def command_table() -> Table:
    table = Table(title="ab", box=None, pad_edge=False)
    table.add_column("Command", style="bold cyan")
    table.add_column("Does")
    for name, summary in COMMANDS:
        table.add_row(f"ab {name}", summary)
    return table


class AutobeanApp(App[None]):
    """Textual UI for Autobean. The `ab` commands stay on Rich."""

    TITLE = "autobean"
    BINDINGS = [("q", "quit", "Quit")]
    CSS = """
    #commands, #invoice { padding: 1 2 0 2; }
    """

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(command_table(), id="commands")
        yield Static(
            Panel(
                Text.assemble(
                    ("Invoices are sent from ", ""),
                    (INVOICE_FROM_EMAIL, "bold"),
                    ("\nTest recipient: ", ""),
                    (INVOICE_TEST_TO_EMAIL, "bold"),
                    ("\nMail transport: ", ""),
                    (INVOICE_MAIL_TRANSPORT, "bold"),
                ),
                title="Invoice",
                border_style="cyan",
            ),
            id="invoice",
        )
        yield Footer()
